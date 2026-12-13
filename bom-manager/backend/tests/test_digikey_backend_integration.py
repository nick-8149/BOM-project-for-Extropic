"""
Phase 4 Backend Integration Tests (100% Offline Mocked).

Uses isolated in-memory / session-isolated SQLite databases and httpx.MockTransport.
Zero live requests are made to DigiKey, Nexar, or Gemini.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List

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
    LifecycleInfo,
    Manufacturer,
    Part,
    PartNumberAlias,
    PartNumberMapping,
    User,
)
from app.services.identity.models import ResolvedPartIdentity
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.digikey_client import (
    DIGIKEY_KEYWORD_SEARCH_URL,
    DIGIKEY_TOKEN_URL,
    DigiKeyClient,
)
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.mock_provider import MockLifecycleProvider
from app.services.lifecycle.registry import (
    LifecycleProviderRegistry,
    ProviderNotConfiguredError,
    provider_registry,
)
from app.services.lifecycle.service import LifecycleService
from app.services.lifecycle.trust_policy import (
    HISTORICAL_TRUSTED_PROVIDERS,
    LIVE_PRODUCTION_PROVIDERS,
    TRUSTED_REAL_PROVIDERS,
    is_live_production_provider,
    is_trusted_real_provider,
    is_verified_lifecycle_record,
)
from app.services.risk_engine import calculate_bom_item_risk


async def _make_memory_session() -> tuple[Any, AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    session = session_factory()
    return engine, session


def _build_digikey_mock_provider(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    client_id: str = "test-dk-id",
    client_secret: str = "test-dk-secret",
) -> DigiKeyLifecycleProvider:
    client = DigiKeyClient(
        client_id=client_id,
        client_secret=client_secret,
        locale_site="IN",
        locale_currency="INR",
        locale_language="en",
        max_transient_retries=0,
        retry_backoff_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    return DigiKeyLifecycleProvider(client=client)


def _dk_product_payload(
    *,
    mpn: str = "LM358P",
    manufacturer: str = "Texas Instruments",
    status: str = "Active",
    eol: bool = False,
    disc: bool = False,
    variation_stock: int = 0,
    include_top_level_stock: bool = False,
    top_level_stock: int = 0,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "Manufacturer": {"Id": 296, "Name": manufacturer},
        "ManufacturerProductNumber": mpn,
        "ProductStatus": {"Id": 0, "Status": status},
        "EndOfLife": eol,
        "Discontinued": disc,
        "UnitPrice": 31.39,
        "DatasheetUrl": "https://www.ti.com/lit/ds/symlink/lm358.pdf",
        "ProductUrl": "https://www.digikey.in/en/products/detail/ti/LM358P/277042",
        "Classifications": {"RohsStatus": "ROHS3 Compliant"},
        "ProductVariations": [
            {
                "DigiKeyProductNumber": f"DK-{mpn}",
                "PackageType": {"Id": 7, "Name": "Tube"},
                "QuantityAvailableforPackageType": variation_stock,
                "StandardPricing": [{"BreakQuantity": 1, "UnitPrice": 31.39, "TotalPrice": 31.39}],
            }
        ],
    }
    if include_top_level_stock:
        item["QuantityAvailable"] = top_level_stock
    return item


def test_trusted_provider_policy_and_provider_selection(monkeypatch):
    assert "digikey" in LIVE_PRODUCTION_PROVIDERS
    assert "nexar" not in LIVE_PRODUCTION_PROVIDERS
    assert "nexar" in HISTORICAL_TRUSTED_PROVIDERS
    assert "nexar" in TRUSTED_REAL_PROVIDERS
    assert "digikey" in TRUSTED_REAL_PROVIDERS
    assert is_live_production_provider("DigiKey") is True
    assert is_live_production_provider("nexar") is False
    assert is_trusted_real_provider("nexar") is True
    assert is_trusted_real_provider("DigiKey") is True
    assert is_trusted_real_provider("MOCK") is False
    assert is_trusted_real_provider("seed/demo") is False
    assert is_trusted_real_provider("unknown_vendor") is False

    reg = LifecycleProviderRegistry()

    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "digikey")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_ID", "dk-id")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_SECRET", "dk-secret")
    selected_dk = reg.get_default_provider()
    assert isinstance(selected_dk, DigiKeyLifecycleProvider)
    assert selected_dk.source_name == "digikey"

    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "nexar")
    with pytest.raises(ProviderNotConfiguredError):
        reg.get_default_provider()


@pytest.mark.asyncio
async def test_historical_nexar_cache_preserved_when_digikey_active():
    engine, db = await _make_memory_session()
    try:
        db.add(
            PartIdentityLifecycle(
                internal_part_number="SN74LVTH162245DL",
                manufacturer="Texas Instruments",
                manufacturer_part_number="SN74LVTH162245DL",
                lookup_status="SUCCESS",
                provider="nexar",
                retrieved_at=datetime.utcnow() - timedelta(days=30),
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="ACTIVE",
                product_status="Production",
                is_obsolete=False,
                is_discontinued=False,
            )
        )
        await db.commit()

        called = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal called
            called += 1
            raise AssertionError("DigiKey HTTP must not be called on verified Nexar cache hit")

        provider = _build_digikey_mock_provider(handler)
        service = LifecycleService(provider=provider, identity_resolver=IdentityResolver())
        identity = await IdentityResolver.resolve("SN74LVTH162245DL", "Texas Instruments", db)
        result = await service.lookup_identity(identity, db)

        assert result["lookup_status"] == "SUCCESS"
        assert result["execution_type"] == "DATABASE_HIT"
        assert result["lifecycle_data"].source == "nexar"
        assert called == 0
        await provider.aclose()
    finally:
        await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_ttl_expiration_and_failed_lookup_preserves_verified_record(monkeypatch):
    engine, db = await _make_memory_session()
    try:
        bom = BOM(id="bom-ttl", name="TTL BOM", filename="ttl.csv", file_path="ttl.csv")
        db.add(bom)
        db.add(BOMItem(bom_id="bom-ttl", serial_number=1, original_part_number="LM358P", original_manufacturer="Texas Instruments"))
        db.add(
            PartIdentityLifecycle(
                internal_part_number="LM358P",
                manufacturer="Texas Instruments",
                manufacturer_part_number="LM358P",
                lookup_status="SUCCESS",
                provider="nexar",
                retrieved_at=datetime.utcnow() - timedelta(days=20),
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="ACTIVE",
            )
        )
        await db.commit()

        monkeypatch.setattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", 7)

        def handler_fail(request: httpx.Request) -> httpx.Response:
            if str(request.url) == DIGIKEY_TOKEN_URL:
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 599})
            return httpx.Response(503, json={"detail": "Service unavailable"})

        provider = _build_digikey_mock_provider(handler_fail)
        service = LifecycleService(provider=provider, identity_resolver=IdentityResolver())
        summary = await service.process_bom_lifecycle("bom-ttl", db)

        assert summary["summary"]["failed_requests"] == 1
        rec = (
            await db.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number == "LM358P"))
        ).scalars().first()
        # Previously verified Nexar record must remain intact after failed refresh attempt!
        assert rec.provider == "nexar"
        assert rec.lookup_status == "SUCCESS"
        assert rec.verification_status == "VERIFIED"
        assert rec.lifecycle_status == "ACTIVE"
        await provider.aclose()
    finally:
        await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_verified_alias_forwarding_and_batch_persistence(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)
    engine, db = await _make_memory_session()
    try:
        mfr = Manufacturer(id="mfr-ti", name="Texas Instruments")
        db.add(mfr)
        db.add(
            PartNumberMapping(
                internal_part_number="120214406",
                manufacturer_id="mfr-ti",
                manufacturer_part_number="LM358P",
                verification_status="VERIFIED",
            )
        )
        # Approved packaging alias -> MUST be forwarded
        db.add(
            PartNumberAlias(
                requested_manufacturer="Texas Instruments",
                requested_mpn="LM358P",
                returned_manufacturer="Texas Instruments",
                returned_mpn="LM358N",
                variant_type="PACKAGING_VARIANT",
                verification_status="VERIFIED",
                evidence="Datasheet approved packaging suffix",
            )
        )
        # Unapproved DRAFT and blocked QUALIFICATION_VARIANT -> must NOT be forwarded
        db.add(
            PartNumberAlias(
                requested_manufacturer="Texas Instruments",
                requested_mpn="LM358P",
                returned_manufacturer="Texas Instruments",
                returned_mpn="LM358PT",
                variant_type="PACKAGING_VARIANT",
                verification_status="DRAFT",
                evidence="Unapproved draft alias",
            )
        )
        db.add(
            PartNumberAlias(
                requested_manufacturer="Texas Instruments",
                requested_mpn="LM358P",
                returned_manufacturer="Texas Instruments",
                returned_mpn="LM358QMLV",
                variant_type="QUALIFICATION_VARIANT",
                verification_status="VERIFIED",
                evidence="Never forward qual variant",
            )
        )

        bom = BOM(id="bom-1", name="Batch BOM", filename="b.csv", file_path="b.csv")
        db.add(bom)
        # Duplicate items + unverified IPN + close MPN + mismatch MFR + verified alias IPN
        db.add_all(
            [
                BOMItem(bom_id="bom-1", serial_number=1, original_part_number="120214406", original_manufacturer="Texas Instruments"),
                BOMItem(bom_id="bom-1", serial_number=2, original_part_number="120214406", original_manufacturer="Texas Instruments"),
                BOMItem(bom_id="bom-1", serial_number=3, original_part_number="99999999", original_manufacturer="Texas Instruments"),
                BOMItem(bom_id="bom-1", serial_number=4, original_part_number="RC0603FR-0710KL", original_manufacturer="YAGEO"),
                BOMItem(bom_id="bom-1", serial_number=5, original_part_number="LM358-MFR-BAD", original_manufacturer="Texas Instruments"),
                BOMItem(bom_id="bom-1", serial_number=6, original_part_number="LM358-AMBIG", original_manufacturer="Texas Instruments"),
            ]
        )
        await db.commit()

        product_calls: List[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == DIGIKEY_TOKEN_URL:
                return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 599})
            body = json.loads(request.content.decode("utf-8"))
            kw = body["Keywords"]
            product_calls.append(kw)
            if kw == "LM358P":
                # Returns only the verified alias LM358N -> accepted via VERIFIED_ALIAS!
                return httpx.Response(
                    200,
                    headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "998"},
                    json={"ExactMatches": [_dk_product_payload(mpn="LM358N", status="Active", variation_stock=0)], "Products": []},
                )
            if kw == "RC0603FR-0710KL":
                # Similar MPN only -> CLOSE_MATCH rejected
                return httpx.Response(
                    200,
                    headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "997"},
                    json={"ExactMatches": [], "Products": [_dk_product_payload(mpn="RC0603FR-0710KL-TR", manufacturer="YAGEO")]},
                )
            if kw == "LM358-MFR-BAD":
                # Wrong manufacturer -> rejected
                return httpx.Response(
                    200,
                    headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "996"},
                    json={"ExactMatches": [_dk_product_payload(mpn="LM358-MFR-BAD", manufacturer="STMicroelectronics")], "Products": []},
                )
            if kw == "LM358-AMBIG":
                # Conflicting ambiguous candidates (differing ProductStatus & ProductUrl) -> rejected
                c1 = _dk_product_payload(mpn="LM358-AMBIG", manufacturer="Texas Instruments", status="Active")
                c1["ProductUrl"] = "https://www.digikey.in/product/1"
                c2 = _dk_product_payload(mpn="LM358-AMBIG", manufacturer="Texas Instruments", status="Obsolete", eol=True, disc=True)
                c2["ProductUrl"] = "https://www.digikey.in/product/2"
                return httpx.Response(
                    200,
                    headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "995"},
                    json={
                        "ExactMatches": [c1, c2],
                        "Products": [],
                    },
                )
            return httpx.Response(200, json={"ExactMatches": [], "Products": []})

        provider = _build_digikey_mock_provider(handler)
        service = LifecycleService(provider=provider, identity_resolver=IdentityResolver())
        summary = await service.process_bom_lifecycle("bom-1", db)

        # Duplicate 120214406 rows deduplicated into 1 call; unverified 99999999 blocked
        assert summary["summary"]["total_items"] == 6
        assert summary["summary"]["unique_parts"] == 5
        assert summary["summary"]["blocked_identities"] == 1
        assert summary["summary"]["actual_provider_requests"] == 1
        assert summary["summary"]["actual_digikey_requests"] == 1
        assert summary["summary"]["actual_nexar_requests"] == 0
        assert summary["summary"]["failed_requests"] == 3
        assert product_calls.count("LM358P") == 1
        assert summary["provider_telemetry"]["metrics"]["auth_requests"] == 1
        assert summary["provider_telemetry"]["metrics"]["product_requests"] == 4
        assert summary["provider_telemetry"]["rate_limit"]["daily_remaining"] == 995

        rec_alias = (
            await db.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number == "120214406"))
        ).scalars().first()
        assert rec_alias is not None
        assert rec_alias.provider == "digikey"
        assert rec_alias.verification_status == "VERIFIED"
        assert rec_alias.match_type == "VERIFIED_ALIAS"
        assert rec_alias.lifecycle_status == "ACTIVE"
        assert rec_alias.end_of_life_date is None

        # Verify rejected items were NOT stored as VERIFIED
        for bad_ipn in ("RC0603FR-0710KL", "LM358-MFR-BAD"):
            bad_rec = (
                await db.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number == bad_ipn))
            ).scalars().first()
            assert bad_rec.lookup_status == "FAILED"
            assert bad_rec.verification_status is None

        # Draft/unapproved alias must still remain unverified in PartNumberAlias
        draft_row = (
            await db.execute(select(PartNumberAlias).where(PartNumberAlias.returned_mpn == "LM358PT"))
        ).scalars().first()
        assert draft_row.verification_status == "DRAFT"

        # Second run hits DB cache for verified 120214406 with 0 extra LM358P API calls,
        # while failed/rejected parts are NOT treated as verified cache hits.
        summary2 = await service.process_bom_lifecycle("bom-1", db)
        assert summary2["summary"]["database_hits"] == 1
        assert summary2["summary"]["blocked_identities"] == 1
        assert product_calls.count("LM358P") == 1

        await provider.aclose()
    finally:
        await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_quota_exhaustion_auth_failure_and_no_unsafe_fallback():
    engine, db = await _make_memory_session()
    try:
        bom = BOM(id="bom-quota", name="Quota BOM", filename="q.csv", file_path="q.csv")
        db.add(bom)
        db.add_all(
            [
                BOMItem(bom_id="bom-quota", serial_number=1, original_part_number="CACHED-NEXAR", original_manufacturer="Texas Instruments"),
                BOMItem(bom_id="bom-quota", serial_number=2, original_part_number="PART-A", original_manufacturer="Texas Instruments"),
                BOMItem(bom_id="bom-quota", serial_number=3, original_part_number="PART-B", original_manufacturer="Texas Instruments"),
            ]
        )
        db.add(
            PartIdentityLifecycle(
                internal_part_number="CACHED-NEXAR",
                manufacturer="Texas Instruments",
                manufacturer_part_number="CACHED-NEXAR",
                lookup_status="SUCCESS",
                provider="nexar",
                retrieved_at=datetime.utcnow(),
                match_type="EXACT_MATCH",
                verification_status="VERIFIED",
                lifecycle_status="ACTIVE",
            )
        )
        await db.commit()

        outbound_product_calls = 0

        def handler_quota(request: httpx.Request) -> httpx.Response:
            nonlocal outbound_product_calls
            if str(request.url) == DIGIKEY_TOKEN_URL:
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 599})
            outbound_product_calls += 1
            return httpx.Response(
                429,
                headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "0", "retry-after": "3600"},
                json={"detail": "Daily quota exceeded"},
            )

        provider = _build_digikey_mock_provider(handler_quota)
        service = LifecycleService(provider=provider, identity_resolver=IdentityResolver())
        res = await service.process_bom_lifecycle("bom-quota", db)

        # Cached Nexar hits DB cleanly; PART-A hits 429 quota exhaustion; PART-B stops locally!
        assert res["summary"]["database_hits"] == 1
        assert res["summary"]["failed_requests"] == 2
        assert outbound_product_calls == 1

        # Auth failure without unsafe fallback & redacted error
        def handler_auth_fail(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": "invalid_client"})

        auth_provider = _build_digikey_mock_provider(
            handler_auth_fail,
            client_id="SECRET_ID_ABC",
            client_secret="SECRET_VAL_XYZ",
        )
        auth_service = LifecycleService(provider=auth_provider, identity_resolver=IdentityResolver())
        ident = ResolvedPartIdentity(
            original_part_number="PART-X",
            part_number_type="MPN",
            manufacturer_raw="TI",
            manufacturer_canonical="Texas Instruments",
            manufacturer_part_number="PART-X",
            resolution_status="RESOLVED",
            resolution_source="Direct",
        )
        fail_res = await auth_service.lookup_identity(ident, db=None)
        assert fail_res["lookup_status"] == "FAILED"
        assert fail_res["lifecycle_data"] is None
        assert "SECRET_ID_ABC" not in (fail_res["reason"] or "")
        assert "SECRET_VAL_XYZ" not in (fail_res["reason"] or "")

        await provider.aclose()
        await auth_provider.aclose()
    finally:
        await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_risk_parity_zero_stock_unknown_and_untrusted_rejection(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)
    engine, db = await _make_memory_session()
    try:
        # Compare equivalent verified Nexar vs DigiKey records, plus untrusted/unknown/EOL
        for idx, (prov, mpn, status_val, eol_dt, ver_status) in enumerate(
            [
                ("nexar", "PARITY-NX-ACT", "ACTIVE", None, "VERIFIED"),
                ("digikey", "PARITY-DK-ACT", "ACTIVE", None, "VERIFIED"),
                ("nexar", "PARITY-NX-OBS", "OBSOLETE", None, "VERIFIED"),
                ("digikey", "PARITY-DK-OBS", "OBSOLETE", None, "VERIFIED"),
                ("digikey", "PARITY-DK-UNK", "UNKNOWN", None, "VERIFIED"),
                ("mock", "UNTRUSTED-MOCK", "OBSOLETE", None, "VERIFIED"),
            ],
            start=1,
        ):
            db.add(
                PartIdentityLifecycle(
                    internal_part_number=mpn,
                    manufacturer="Texas Instruments",
                    manufacturer_part_number=mpn,
                    lookup_status="SUCCESS",
                    provider=prov,
                    retrieved_at=datetime.utcnow(),
                    match_type="EXACT_MATCH",
                    verification_status=ver_status,
                    lifecycle_status=status_val,
                    end_of_life_date=eol_dt,
                    availability_status="Out of Stock" if status_val == "ACTIVE" else "Unknown",
                )
            )
            db.add(
                BOMItem(
                    id=f"item-{idx}",
                    bom_id="bom-risk",
                    serial_number=idx,
                    original_part_number=mpn,
                    original_manufacturer="Texas Instruments",
                    confidence_score=100.0,
                )
            )
        db.add(BOM(id="bom-risk", name="Risk BOM", filename="r.csv", file_path="r.csv"))
        await db.commit()

        items = {
            item.original_part_number: item
            for item in (await db.execute(select(BOMItem).where(BOMItem.bom_id == "bom-risk"))).scalars().all()
        }

        nx_act = await calculate_bom_item_risk(items["PARITY-NX-ACT"], db)
        dk_act = await calculate_bom_item_risk(items["PARITY-DK-ACT"], db)
        assert nx_act.lifecycle_risk == dk_act.lifecycle_risk == 0.0
        assert nx_act.eol_risk == dk_act.eol_risk == 0.0
        assert nx_act.overall_risk_score == dk_act.overall_risk_score
        assert nx_act.risk_level == dk_act.risk_level
        assert "verified Nexar" in nx_act.notes
        assert "verified DigiKey" in dk_act.notes

        nx_obs = await calculate_bom_item_risk(items["PARITY-NX-OBS"], db)
        dk_obs = await calculate_bom_item_risk(items["PARITY-DK-OBS"], db)
        assert nx_obs.lifecycle_risk == dk_obs.lifecycle_risk == 100.0
        assert nx_obs.eol_risk == dk_obs.eol_risk == 50.0
        assert nx_obs.overall_risk_score == dk_obs.overall_risk_score
        assert nx_obs.risk_level == dk_obs.risk_level

        dk_unk = await calculate_bom_item_risk(items["PARITY-DK-UNK"], db)
        assert dk_unk.lifecycle_risk == 50.0
        assert dk_unk.eol_risk == 50.0

        # Mock/untrusted record must NOT be scored as trusted OBSOLETE (100.0)
        untrusted = await calculate_bom_item_risk(items["UNTRUSTED-MOCK"], db)
        assert untrusted.lifecycle_risk == 50.0
        assert "unavailable" in untrusted.notes.lower()
    finally:
        await db.close()
        await engine.dispose()


def test_end_to_end_routes_dashboard_compatibility_and_no_secret_leak(monkeypatch, test_db_path, tmp_path):
    """
    Full FastAPI TestClient integration against isolated test DB:
    - Auth enforcement
    - /lifecycle/provider/info & /lifecycle/{ipn} & /lifecycle/batch/{bom_id}
    - Historical Nexar vs new DigiKey rows in /dashboard/overview
    - Complete upload -> process -> batch lifecycle -> risk -> dashboard flow
    """
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    uid = uuid.uuid4().hex[:8]
    user_id = f"user-{uid}"
    bom_id = f"bom-{uid}"

    async def _override_user():
        return User(id=user_id, username=f"eng-{uid}", email=f"{uid}@test.local", is_active=True, role="admin")

    prev_user_override = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = _override_user
    client = TestClient(app)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "secret-token-never-expose", "expires_in": 599})
        body = json.loads(request.content.decode("utf-8"))
        mpn = body["Keywords"]
        if mpn == f"DK-OBS-{uid}":
            return httpx.Response(
                200,
                headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "990"},
                json={
                    "ExactMatches": [
                        _dk_product_payload(
                            mpn=mpn,
                            manufacturer="Texas Instruments",
                            status="Obsolete",
                            eol=True,
                            disc=True,
                        )
                    ],
                    "Products": [],
                },
            )
        return httpx.Response(
            200,
            headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "989"},
            json={"ExactMatches": [_dk_product_payload(mpn=mpn, status="Active")], "Products": []},
        )

    mock_dk_provider = _build_digikey_mock_provider(
        handler,
        client_id="SUPER_SECRET_ID_CHECK",
        client_secret="SUPER_SECRET_KEY_CHECK",
    )

    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "digikey")
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", True)
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_ID", "SUPER_SECRET_ID_CHECK")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_SECRET", "SUPER_SECRET_KEY_CHECK")

    # Inject our MockTransport-backed DigiKey provider cleanly without touching registry globals permanently
    prev_factory = provider_registry._factories.get("digikey")
    prev_instance = provider_registry._providers.pop("digikey", None)
    provider_registry.register_provider("digikey", mock_dk_provider)

    try:
        # 1. Check /provider/info
        info_resp = client.get("/api/v1/lifecycle/provider/info")
        assert info_resp.status_code == 200
        info = info_resp.json()
        assert info["active_provider"] == "digikey"
        assert info["provider_display_name"] == "DigiKey"
        assert info["is_live_provider_active"] is True
        assert info["provider_configured"] is True
        assert info["is_digikey_active"] is True
        assert info["is_nexar_active"] is False
        assert "SUPER_SECRET" not in json.dumps(info)
        # Remaining quota must NOT be fabricated before headers arrive
        assert info["rate_limit"]["daily_remaining"] is None

        # 2. Upload BOM CSV and process catalog + risk
        csv_content = (
            "Part Number,Manufacturer,Description,Quantity\n"
            f"DK-ACT-{uid},Texas Instruments,Active DigiKey Part,5\n"
            f"DK-OBS-{uid},Texas Instruments,Obsolete DigiKey Part,2\n"
            f"NX-HIST-{uid},Texas Instruments,Historical Nexar Part,1\n"
        ).encode("utf-8")

        up_resp = client.post(
            "/api/v1/bom/upload",
            files={"file": (f"test_{uid}.csv", csv_content, "text/csv")},
        )
        assert up_resp.status_code == 201, up_resp.text
        uploaded_bom_id = up_resp.json()["id"]

        # Seed a verified historical Nexar record directly for NX-HIST-{uid}
        import sqlite3
        conn = sqlite3.connect(test_db_path)
        conn.execute(
            """
            INSERT INTO part_identity_lifecycle
            (id, internal_part_number, manufacturer, manufacturer_part_number, lookup_status,
             provider, retrieved_at, match_type, verification_status, lifecycle_status,
             is_obsolete, is_discontinued, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'SUCCESS', 'nexar', CURRENT_TIMESTAMP, 'EXACT_MATCH',
                    'VERIFIED', 'ACTIVE', 0, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (f"pil-nx-{uid}", f"NX-HIST-{uid}", "Texas Instruments", f"NX-HIST-{uid}"),
        )
        conn.commit()
        conn.close()

        # 3. Verify BOM upload/process initial baseline risk score (50.0 lifecycle uncertainty),
        # then run /lifecycle/batch/{bom_id} and verify risk score automatically refreshes!
        proc_before_resp = client.post(f"/api/v1/bom/{uploaded_bom_id}/process")
        assert proc_before_resp.status_code == 200, proc_before_resp.text
        bom_items_before = client.get(f"/api/v1/bom/{uploaded_bom_id}/items").json()
        obs_item = next(i for i in bom_items_before if i["original_part_number"] == f"DK-OBS-{uid}")
        act_item = next(i for i in bom_items_before if i["original_part_number"] == f"DK-ACT-{uid}")
        risk_obs_before = client.get(f"/api/v1/risk/bom-item/{obs_item['id']}").json()
        risk_act_before = client.get(f"/api/v1/risk/bom-item/{act_item['id']}").json()
        assert risk_obs_before["lifecycle_risk"] == 50.0
        assert risk_act_before["lifecycle_risk"] == 50.0

        # 4. Run /lifecycle/batch/{bom_id} (must auto-refresh RiskAssessments without re-calling /bom/{id}/process)
        batch_resp = client.post(f"/api/v1/lifecycle/batch/{uploaded_bom_id}")
        assert batch_resp.status_code == 200, batch_resp.text
        batch = batch_resp.json()
        assert batch["provider"] == "digikey"
        assert batch["summary"]["database_hits"] == 1
        assert batch["summary"]["actual_provider_requests"] == 2
        assert batch["summary"]["actual_digikey_requests"] == 2
        assert batch["summary"]["actual_nexar_requests"] == 0
        assert batch["summary"]["risk_assessments_refreshed"] == 3
        assert batch["provider_telemetry"]["rate_limit"]["daily_remaining"] in (989, 990)

        risk_obs_after = client.get(f"/api/v1/risk/bom-item/{obs_item['id']}").json()
        risk_act_after = client.get(f"/api/v1/risk/bom-item/{act_item['id']}").json()
        assert risk_obs_after["lifecycle_risk"] == 100.0
        assert "verified DigiKey" in risk_obs_after["notes"]
        assert risk_act_after["lifecycle_risk"] == 0.0
        assert "verified DigiKey" in risk_act_after["notes"]

        # 5. Verify GET /lifecycle/{ipn} returns accurate source & non-fabricated null eol_date
        lc_dk = client.get(f"/api/v1/lifecycle/DK-OBS-{uid}")
        assert lc_dk.status_code == 200
        dk_json = lc_dk.json()
        assert dk_json["source"] == "digikey"
        assert dk_json["lifecycle"]["lifecycle_status"] == "OBSOLETE"
        assert dk_json["lifecycle"]["end_of_life_date"] is None

        lc_nx = client.get(f"/api/v1/lifecycle/NX-HIST-{uid}")
        assert lc_nx.status_code == 200
        assert lc_nx.json()["source"] == "nexar"

        # 6. Verify /dashboard/overview distinguishes historical Nexar vs DigiKey & live metrics
        dash_resp = client.get("/api/v1/dashboard/overview")
        assert dash_resp.status_code == 200
        dash = dash_resp.json()
        prov = dash["provenance"]
        assert prov["active_provider"] == "digikey"
        assert prov["provider_display_name"] == "DigiKey"
        assert prov["verified_nexar_records"] >= 1
        assert prov["verified_digikey_records"] >= 2
        assert prov["verified_real_records"] >= prov["verified_nexar_records"] + prov["verified_digikey_records"]
        assert prov["counter_scope"] == "process_local"
        assert prov["provider_metrics"]["product_requests"] == 2

        # Attention table shows OBSOLETE DigiKey item with provenance='digikey'
        obs_attention = [a for a in dash["components_requiring_attention"] if a["part_number"] == f"DK-OBS-{uid}"]
        assert len(obs_attention) == 1
        assert obs_attention[0]["provenance"] == "digikey"

        # 7. Unauthenticated request stays blocked
        app.dependency_overrides.pop(get_current_user, None)
        unauth_resp = client.get("/api/v1/lifecycle/provider/info")
        assert unauth_resp.status_code == 401
    finally:
        provider_registry.unregister("digikey")
        if prev_factory is not None:
            provider_registry.register_factory("digikey", prev_factory)
        if prev_instance is not None:
            provider_registry.register_provider("digikey", prev_instance)
        if prev_user_override is not None:
            app.dependency_overrides[get_current_user] = prev_user_override
        else:
            app.dependency_overrides.pop(get_current_user, None)
