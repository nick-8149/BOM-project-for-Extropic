"""
Phase 8B — DigiKey Data Retention, Cache Freshness, Quota Protection, and Risk Consistency Tests.

100% offline mocked (0 live DigiKey, Nexar, or Gemini calls).
Covers all 15 mandatory scenarios in Phase 8B Task 9 & risk safety in Task 8.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.deps import get_current_user
from app.config import settings
from app.database import Base
from app.main import app
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import (
    BOM,
    BOMItem,
    ComplianceInfo,
    Manufacturer,
    Part,
    PartNumberMapping,
    PartSupplier,
    Supplier,
    User,
)
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.digikey_client import (
    DIGIKEY_KEYWORD_SEARCH_URL,
    DIGIKEY_TOKEN_URL,
    DigiKeyClient,
)
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import FreshnessStatus
from app.services.lifecycle.retention_policy import (
    CACHE_CATEGORY_POLICIES,
    CacheCategory,
    evaluate_record_freshness,
)
from app.services.lifecycle.service import LifecycleService
from app.services.risk_engine import calculate_bom_item_risk


async def _make_memory_db() -> tuple[Any, AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory()


def _dk_payload(mpn: str, manufacturer: str, status: str = "Active") -> Dict[str, Any]:
    return {
        "Products": [
            {
                "Manufacturer": {"Id": 296, "Name": manufacturer},
                "ManufacturerProductNumber": mpn,
                "ProductStatus": {"Id": 0, "Status": status},
                "EndOfLife": status.lower() == "obsolete",
                "Discontinued": status.lower() == "obsolete",
                "QuantityAvailable": 25,
                "ProductVariations": [{"DigiKeyProductNumber": f"296-{mpn}-ND", "QuantityAvailableforPackageType": 25}],
                "RohsStatus": "ROHS3 Compliant",
            }
        ],
        "ProductsCount": 1,
    }


def _build_provider(handler: Callable[[httpx.Request], httpx.Response]) -> DigiKeyLifecycleProvider:
    client = DigiKeyClient(
        client_id="test-dk-id",
        client_secret="test-dk-secret",
        locale_site="IN",
        locale_currency="INR",
        locale_language="en",
        max_transient_retries=0,
        retry_backoff_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    return DigiKeyLifecycleProvider(client=client)


def test_1_2_3_4_and_14_freshness_classification_and_retention_caps(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_FRESH_HOURS", 12)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_MAX_AGE_HOURS", 24)
    now = datetime(2026, 12, 1, 18, 0, 0, tzinfo=timezone.utc)

    # Category separation check
    assert CACHE_CATEGORY_POLICIES[CacheCategory.COMPONENT_IDENTITY].persistent_storage_permitted is True
    assert CACHE_CATEGORY_POLICIES[CacheCategory.STOCK_AVAILABILITY].stored_in_phase8b is False
    assert CACHE_CATEGORY_POLICIES[CacheCategory.PRICING].stored_in_phase8b is False
    assert CACHE_CATEGORY_POLICIES[CacheCategory.TECHNICAL_SPECIFICATIONS].stored_in_phase8b is False

    # Phase 8C strict safeguard: while DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False,
    # even 2h-old persisted DigiKey rows must NOT be treated as local cache (server 24h != local permission)
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    dk_unconfirmed = PartIdentityLifecycle(
        internal_part_number="LM136H-5.0",
        provider="digikey",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="EXACT_MATCH",
        lifecycle_status="ACTIVE",
        retrieved_at=now - timedelta(hours=2),
    )
    ev_unconf = evaluate_record_freshness(dk_unconfirmed, ttl_days=90, now=now)
    assert ev_unconf.cache_eligible is False
    assert ev_unconf.retention_expired is True
    assert ev_unconf.risk_evidence_usable is False
    assert ev_unconf.retention_policy == "TRANSIENT_ONLY_UNCONFIRMED"

    # When persistent storage is explicitly confirmed, FRESH / STALE / EXPIRED windows govern TTL
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)

    # 1. Fresh DigiKey (2h old <= 12h)
    dk_fresh = PartIdentityLifecycle(
        internal_part_number="LM136H-5.0",
        provider="digikey",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="EXACT_MATCH",
        lifecycle_status="ACTIVE",
        retrieved_at=now - timedelta(hours=2),
    )
    ev_fresh = evaluate_record_freshness(dk_fresh, now=now)
    assert ev_fresh.freshness_status == FreshnessStatus.FRESH
    assert ev_fresh.cache_eligible is True
    assert ev_fresh.refresh_required is False
    assert ev_fresh.retention_expired is False

    # 2. Stale DigiKey (18h old: 12h < age <= 24h)
    dk_stale = PartIdentityLifecycle(
        internal_part_number="LM136H-5.0",
        provider="digikey",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="EXACT_MATCH",
        lifecycle_status="ACTIVE",
        retrieved_at=now - timedelta(hours=18),
    )
    ev_stale = evaluate_record_freshness(dk_stale, now=now)
    assert ev_stale.freshness_status == FreshnessStatus.STALE
    assert ev_stale.cache_eligible is False
    assert ev_stale.refresh_required is True
    assert ev_stale.retention_expired is False
    assert ev_stale.risk_evidence_usable is True

    # 3 & 14. Expired DigiKey (30h old > 24h ceiling when LIFECYCLE_CACHE_TTL_DAYS is None)
    dk_expired = PartIdentityLifecycle(
        internal_part_number="LM136H-5.0",
        provider="digikey",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="EXACT_MATCH",
        lifecycle_status="ACTIVE",
        retrieved_at=now - timedelta(hours=30),
    )
    ev_exp = evaluate_record_freshness(dk_expired, ttl_days=None, now=now)
    assert ev_exp.freshness_status == FreshnessStatus.EXPIRED
    assert ev_exp.cache_eligible is False
    assert ev_exp.retention_expired is True
    assert ev_exp.risk_evidence_usable is False
    assert ev_exp.retention_policy == "CONFIRMED_TTL"

    # 4. Missing retrieval timestamp on DigiKey -> UNKNOWN + ineligible + unusable for risk reduction
    dk_no_ts = PartIdentityLifecycle(
        internal_part_number="LM136H-5.0",
        provider="digikey",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="EXACT_MATCH",
        lifecycle_status="ACTIVE",
        retrieved_at=None,
    )
    ev_no_ts = evaluate_record_freshness(dk_no_ts, now=now)
    assert ev_no_ts.freshness_status == FreshnessStatus.UNKNOWN
    assert ev_no_ts.cache_eligible is False
    assert ev_no_ts.retention_expired is True
    assert ev_no_ts.risk_evidence_usable is False


@pytest.mark.asyncio
async def test_1_fresh_cache_hit_and_10_historical_nexar_require_zero_external_calls(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_FRESH_HOURS", 12)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_MAX_AGE_HOURS", 24)
    monkeypatch.setattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)

    engine, db = await _make_memory_db()
    try:
        calls = 0

        def fail_if_called(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            raise AssertionError("External API must not be called on fresh/historical DB hit")

        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        db.add_all([
            PartIdentityLifecycle(
                internal_part_number="T491A106K016AT",
                manufacturer="KEMET",
                manufacturer_part_number="T491A106K016AT",
                lookup_status="SUCCESS",
                provider="digikey",
                retrieved_at=now_naive - timedelta(hours=1),
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="ACTIVE",
            ),
            PartIdentityLifecycle(
                internal_part_number="CRCW08050000Z0EA",
                manufacturer="Vishay",
                manufacturer_part_number="CRCW08050000Z0EA",
                lookup_status="SUCCESS",
                provider="nexar",
                retrieved_at=now_naive - timedelta(days=65),
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="ACTIVE",
            ),
        ])
        await db.commit()

        provider = _build_provider(fail_if_called)
        svc = LifecycleService(provider=provider, identity_resolver=IdentityResolver())

        dk_id = await IdentityResolver.resolve("T491A106K016AT", "KEMET", db)
        dk_res = await svc.lookup_identity(dk_id, db)
        assert dk_res["execution_type"] == "DATABASE_HIT"
        assert dk_res["freshness_status"] == FreshnessStatus.FRESH.value
        assert dk_res["is_cached"] is True
        assert dk_res["is_live_data"] is False

        nx_id = await IdentityResolver.resolve("CRCW08050000Z0EA", "Vishay", db)
        nx_res = await svc.lookup_identity(nx_id, db)
        assert nx_res["execution_type"] == "DATABASE_HIT"
        assert nx_res["lifecycle_data"].source == "nexar"
        assert calls == 0
        await provider.aclose()
    finally:
        await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_5_6_7_and_11_safe_refresh_failure_mismatch_and_unverified_block(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_FRESH_HOURS", 12)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_MAX_AGE_HOURS", 24)

    engine, db = await _make_memory_db()
    try:
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        stale_ts = now_naive - timedelta(hours=18)

        db.add(BOM(id="bom-p8b", name="Phase8B Refresh BOM", filename="p8b.csv", file_path="p8b.csv"))
        db.add_all([
            BOMItem(id="bi-ok", bom_id="bom-p8b", serial_number=1, original_part_number="LM136H-5.0", original_manufacturer="Texas Instruments", confidence_score=100.0),
            BOMItem(id="bi-stale-fail", bom_id="bom-p8b", serial_number=2, original_part_number="T491A106K016AT", original_manufacturer="KEMET", confidence_score=100.0),
            BOMItem(id="bi-mismatch", bom_id="bom-p8b", serial_number=3, original_part_number="1N4531", original_manufacturer="Nexperia", confidence_score=100.0),
            BOMItem(id="bi-ipn", bom_id="bom-p8b", serial_number=4, original_part_number="120214406", original_manufacturer="Sagem", confidence_score=100.0),
        ])
        db.add_all([
            PartIdentityLifecycle(
                internal_part_number="LM136H-5.0",
                manufacturer="Texas Instruments",
                manufacturer_part_number="LM136H-5.0",
                lookup_status="SUCCESS",
                provider="digikey",
                retrieved_at=stale_ts,
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="ACTIVE",
            ),
            PartIdentityLifecycle(
                internal_part_number="T491A106K016AT",
                manufacturer="KEMET",
                manufacturer_part_number="T491A106K016AT",
                lookup_status="SUCCESS",
                provider="digikey",
                retrieved_at=stale_ts,
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="ACTIVE",
            ),
            PartIdentityLifecycle(
                internal_part_number="1N4531",
                manufacturer="Nexperia",
                manufacturer_part_number="1N4531",
                lookup_status="SUCCESS",
                provider="nexar",
                retrieved_at=now_naive - timedelta(days=5),
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="NRND",
            ),
        ])
        # Expire 1N4531 explicitly just for refresh attempt test via LIFECYCLE_CACHE_TTL_DAYS=1
        monkeypatch.setattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", 1)
        await db.commit()

        def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == DIGIKEY_TOKEN_URL:
                return httpx.Response(200, json={"access_token": "tok-p8b", "expires_in": 599})
            body = json.loads(request.content.decode())
            kw = body.get("Keywords", "")
            if kw == "LM136H-5.0":
                return httpx.Response(200, json=_dk_payload("LM136H-5.0", "Texas Instruments", "Active"))
            if kw == "T491A106K016AT":
                return httpx.Response(503, json={"detail": "Upstream temporary unavailable"})
            if kw == "1N4531":
                # Wrong manufacturer returned -> CLOSE_MATCH must be rejected
                return httpx.Response(200, json=_dk_payload("1N4531", "Microsemi Corporation", "Obsolete"))
            return httpx.Response(200, json={"Products": [], "ProductsCount": 0})

        provider = _build_provider(handler)
        svc = LifecycleService(provider=provider, identity_resolver=IdentityResolver())
        summary = await svc.process_bom_lifecycle("bom-p8b", db)

        # Unverified IPN 120214406 must stay blocked with 0 calls
        assert summary["summary"]["blocked_identities"] == 1
        assert summary["summary"]["actual_digikey_requests"] == 1
        assert summary["summary"]["failed_requests"] == 2

        by_pn = {d["part_number"]: d for d in summary["details"]}
        assert by_pn["120214406"]["execution_type"] == "BLOCKED_BY_GATEKEEPER"
        assert by_pn["LM136H-5.0"]["freshness_status"] == FreshnessStatus.FRESH.value
        assert by_pn["T491A106K016AT"]["stale_evidence_preserved"] is True
        assert by_pn["T491A106K016AT"]["freshness_status"] == FreshnessStatus.STALE.value

        # Verify DB state: LM136H-5.0 refreshed timestamp, T491A106K016AT & 1N4531 preserved intact
        lm_rec = (await db.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number == "LM136H-5.0"))).scalars().first()
        kem_rec = (await db.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number == "T491A106K016AT"))).scalars().first()
        nx_rec = (await db.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number == "1N4531"))).scalars().first()

        assert lm_rec.retrieved_at > stale_ts
        assert kem_rec.lifecycle_status == "ACTIVE"
        assert kem_rec.provider == "digikey"
        assert nx_rec.provider == "nexar"
        assert nx_rec.lifecycle_status == "NRND"  # Never overwritten by Microsemi Obsolete mismatch!
        await provider.aclose()
    finally:
        await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_8_and_9_concurrent_singleflight_and_quota_exhaustion_protection(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_FRESH_HOURS", 12)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_MAX_AGE_HOURS", 24)

    engine_a, db_a = await _make_memory_db()
    engine_b, db_b = await _make_memory_db()
    try:
        product_calls = 0

        async def slow_handler(request: httpx.Request) -> httpx.Response:
            nonlocal product_calls
            if str(request.url) == DIGIKEY_TOKEN_URL:
                return httpx.Response(200, json={"access_token": "tok-sf", "expires_in": 599})
            product_calls += 1
            await asyncio.sleep(0.05)
            return httpx.Response(
                200,
                json=_dk_payload("LM136H-5.0", "Texas Instruments", "Active"),
                headers={"X-RateLimit-Limit": "1000", "X-RateLimit-Remaining": "999"},
            )

        client = DigiKeyClient(
            client_id="test-dk-id",
            client_secret="test-dk-secret",
            locale_site="IN",
            locale_currency="INR",
            locale_language="en",
            max_transient_retries=0,
            transport=httpx.MockTransport(slow_handler),
        )
        shared_provider = DigiKeyLifecycleProvider(client=client)
        svc1 = LifecycleService(provider=shared_provider, identity_resolver=IdentityResolver())
        svc2 = LifecycleService(provider=shared_provider, identity_resolver=IdentityResolver())

        id1 = await IdentityResolver.resolve("LM136H-5.0", "Texas Instruments", db_a)
        id2 = await IdentityResolver.resolve("LM136H-5.0", "Texas Instruments", db_b)

        res1, res2 = await asyncio.gather(
            svc1.lookup_identity(id1, db_a),
            svc2.lookup_identity(id2, db_b),
        )
        assert res1["lookup_status"] == "SUCCESS"
        assert res2["lookup_status"] == "SUCCESS"
        # Concurrent requests must share 1 single-flight external product request!
        assert product_calls == 1
        assert {res1["is_cached"], res2["is_cached"]} == {False, True}

        # Now simulate daily quota exhaustion and verify batch short-circuit preserves fresh DB hits
        def quota_handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == DIGIKEY_TOKEN_URL:
                return httpx.Response(200, json={"access_token": "tok-q", "expires_in": 599})
            return httpx.Response(
                429,
                json={"detail": "Daily limit reached"},
                headers={"X-RateLimit-Limit": "1000", "X-RateLimit-Remaining": "0", "Retry-After": "3600"},
            )

        q_provider = _build_provider(quota_handler)
        q_svc = LifecycleService(provider=q_provider, identity_resolver=IdentityResolver())

        db_a.add(BOM(id="bom-q", name="Quota BOM", filename="q.csv", file_path="q.csv"))
        db_a.add(
            PartIdentityLifecycle(
                internal_part_number="LM358DR",
                manufacturer="Texas Instruments",
                manufacturer_part_number="LM358DR",
                lookup_status="SUCCESS",
                provider="digikey",
                retrieved_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1),
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="ACTIVE",
            )
        )
        db_a.add_all([
            BOMItem(bom_id="bom-q", serial_number=1, original_part_number="LM358DR", original_manufacturer="Texas Instruments"),
            BOMItem(bom_id="bom-q", serial_number=2, original_part_number="NE555P", original_manufacturer="Texas Instruments"),
            BOMItem(bom_id="bom-q", serial_number=3, original_part_number="TL072CP", original_manufacturer="Texas Instruments"),
        ])
        await db_a.commit()

        q_summary = await q_svc.process_bom_lifecycle("bom-q", db_a)
        assert q_summary["summary"]["database_hits"] == 1
        assert q_summary["summary"]["failed_requests"] == 2
        assert q_provider.client.metrics.product_requests == 1  # Halted after first 429!
        await shared_provider.aclose()
        await q_provider.aclose()
    finally:
        await db_a.close()
        await db_b.close()
        await engine_a.dispose()
        await engine_b.dispose()


@pytest.mark.asyncio
async def test_15_risk_assessment_consistency_for_fresh_stale_expired_and_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_FRESH_HOURS", 12)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_MAX_AGE_HOURS", 24)

    engine, db = await _make_memory_db()
    try:
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        sup = Supplier(id="sup-dk", name="DigiKey", is_authorized=True)
        part = Part(id="p-shared", part_number="SHARED")
        db.add_all([
            sup,
            part,
            ComplianceInfo(
                id="c-1",
                part_id="p-shared",
                rohs_status="Compliant",
                rohs_directive_ref="RoHS 3 (2015/863)",
            ),
            PartSupplier(id="ps-1", part_id="p-shared", supplier_id="sup-dk", supplier_part_number="DK-1", is_approved=True),
        ])
        db.add(BOM(id="bom-risk", name="Risk BOM", filename="r.csv", file_path="r.csv"))

        items = [
            BOMItem(id="i-fresh", bom_id="bom-risk", serial_number=1, original_part_number="PN_FRESH", matched_part_id="p-shared", confidence_score=100.0),
            BOMItem(id="i-stale", bom_id="bom-risk", serial_number=2, original_part_number="PN_STALE", matched_part_id="p-shared", confidence_score=100.0),
            BOMItem(id="i-exp", bom_id="bom-risk", serial_number=3, original_part_number="PN_EXPIRED", matched_part_id="p-shared", confidence_score=100.0),
            BOMItem(id="i-unavail", bom_id="bom-risk", serial_number=4, original_part_number="PN-UNAVAIL", original_manufacturer="Texas Instruments", matched_part_id="p-shared", confidence_score=100.0),
        ]
        db.add_all(items)
        db.add_all([
            PartIdentityLifecycle(
                internal_part_number="PN_FRESH",
                provider="digikey",
                lookup_status="SUCCESS",
                verification_status="VERIFIED",
                match_type="EXACT_MATCH",
                lifecycle_status="ACTIVE",
                retrieved_at=now_naive - timedelta(hours=2),
            ),
            PartIdentityLifecycle(
                internal_part_number="PN_STALE",
                provider="digikey",
                lookup_status="SUCCESS",
                verification_status="VERIFIED",
                match_type="EXACT_MATCH",
                lifecycle_status="ACTIVE",
                retrieved_at=now_naive - timedelta(hours=18),
            ),
            PartIdentityLifecycle(
                internal_part_number="PN_EXPIRED",
                provider="digikey",
                lookup_status="SUCCESS",
                verification_status="VERIFIED",
                match_type="EXACT_MATCH",
                lifecycle_status="ACTIVE",
                retrieved_at=now_naive - timedelta(hours=40),
            ),
        ])
        await db.commit()

        r_fresh = await calculate_bom_item_risk(items[0], db)
        r_stale = await calculate_bom_item_risk(items[1], db)
        r_exp = await calculate_bom_item_risk(items[2], db)
        r_unavail = await calculate_bom_item_risk(items[3], db)

        # Fresh ACTIVE -> 0 lifecycle & EOL risk -> 0.0 overall (authorized RoHS compliant 100% match)
        assert r_fresh.lifecycle_risk == 0.0
        assert r_fresh.eol_risk == 0.0
        assert r_fresh.overall_risk_score == 0.0

        # Stale ACTIVE within 24h cap preserves formula weight with explicit stale warning
        assert r_stale.lifecycle_risk == 0.0
        assert "stale" in r_stale.notes.lower()

        # Expired ACTIVE MUST NOT reduce uncertainty risk (50.0 uncertainty -> 22.5 overall, NEVER 0.0 or 100.0 OBSOLETE)
        assert r_exp.lifecycle_risk == 50.0
        assert r_exp.eol_risk == 50.0
        assert r_exp.overall_risk_score == pytest.approx(22.5)
        assert "expired" in r_exp.notes.lower()

        # Missing/unavailable evidence -> same baseline uncertainty (50.0)
        assert r_unavail.lifecycle_risk == 50.0
        assert r_unavail.eol_risk == 50.0
        assert r_unavail.overall_risk_score == pytest.approx(22.5)
    finally:
        await db.close()
        await engine.dispose()


def test_12_and_13_api_freshness_metadata_without_masquerading_or_startup_calls(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_FRESH_HOURS", 12)
    monkeypatch.setattr(settings, "DIGIKEY_CACHE_MAX_AGE_HOURS", 24)

    async def _admin_user():
        return User(id="test-admin-id", username="admin", email="admin@test.local", is_active=True, role="admin")

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = _admin_user
    try:
        from app.database import get_db

        async def _seed_and_check():
            # Seed temporary rows in current session DB override safely via dependency
            override_gen = app.dependency_overrides[get_db]()
            db_sess = await override_gen.__anext__()
            try:
                now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
                db_sess.add_all([
                    PartIdentityLifecycle(
                        internal_part_number="API_STALE_DK",
                        manufacturer="Texas Instruments",
                        manufacturer_part_number="API_STALE_DK",
                        lookup_status="SUCCESS",
                        provider="digikey",
                        retrieved_at=now_naive - timedelta(hours=18),
                        match_type="EXACT_MATCH",
                        verification_status="VERIFIED",
                        lifecycle_status="ACTIVE",
                    ),
                    PartIdentityLifecycle(
                        internal_part_number="API_EXPIRED_DK",
                        manufacturer="KEMET",
                        manufacturer_part_number="API_EXPIRED_DK",
                        lookup_status="SUCCESS",
                        provider="digikey",
                        retrieved_at=now_naive - timedelta(hours=40),
                        match_type="EXACT_MATCH",
                        verification_status="VERIFIED",
                        lifecycle_status="ACTIVE",
                    ),
                ])
                await db_sess.commit()
            finally:
                try:
                    await override_gen.aclose()
                except Exception:
                    pass

        asyncio.run(_seed_and_check())

        with TestClient(app) as client:
            # 13. Startup & /provider/info make zero outbound external calls and expose cache policy
            info_resp = client.get("/api/v1/lifecycle/provider/info")
            assert info_resp.status_code == 200
            info = info_resp.json()
            assert info["metrics"] is None
            assert info["rate_limit"] is None
            assert info["cache_policy"]["persistent_storage_confirmed"] is False
            assert info["cache_policy"]["indefinite_caching_enabled"] is False
            assert info["cache_policy"]["retention_compliance_status"] == "TRANSIENT_ONLY_UNCONFIRMED"

            # Verify STALE behavior under confirmed short TTL vs unconfirmed transient-only behavior
            monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)
            stale_resp = client.get("/api/v1/lifecycle/API_STALE_DK")
            assert stale_resp.status_code == 200
            stale_json = stale_resp.json()
            assert stale_json["freshness_status"] == "STALE"
            assert stale_json["is_cached"] is True
            assert stale_json["is_live_data"] is False
            assert stale_json["refresh_required"] is True
            assert stale_json["lifecycle"]["lifecycle_status"] == "ACTIVE"
            monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)

            # Under unconfirmed storage, persisted DigiKey records cannot masquerade as usable cache
            unconf_resp = client.get("/api/v1/lifecycle/API_STALE_DK")
            assert unconf_resp.status_code == 200
            assert unconf_resp.json()["retention_expired"] is True
            assert unconf_resp.json()["data_unavailable"] is True
            assert unconf_resp.json()["lifecycle"] is None

            # Expired ACTIVE DigiKey is unavailable (never OBSOLETE, never masqueraded as current)
            exp_resp = client.get("/api/v1/lifecycle/API_EXPIRED_DK")
            assert exp_resp.status_code == 200
            exp_json = exp_resp.json()
            assert exp_json["freshness_status"] == "EXPIRED"
            assert exp_json["retention_expired"] is True
            assert exp_json["data_unavailable"] is True
            assert exp_json["lifecycle"] is None
            assert exp_json["is_live_data"] is False

            # Dashboard exposes freshness_summary & cache_policy cleanly
            dash_resp = client.get("/api/v1/dashboard/overview")
            assert dash_resp.status_code == 200
            dash_prov = dash_resp.json()["provenance"]
            assert dash_prov["freshness_summary"]["expired"] >= 1
            assert "historical" in dash_prov["freshness_summary"]
            assert dash_prov["cache_policy"]["requires_portal_agreement_review"] is True
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev
        else:
            app.dependency_overrides.pop(get_current_user, None)
