"""
Phase 8D — DigiKey EOL, Obsolescence, Last Time Buy, PCN Verification & Fail-Closed Guard Tests.

100% offline mocked (0 live DigiKey, Nexar, or Gemini API calls).
Tests fail-closed network blocking, attempted/blocked/transmitted counters,
lifecycle normalization, missing vs valid EOL/LTB dates, PCN parsing/mismatches/gate,
risk engine weights, non-persistence, and auth/quota enforcement.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.deps import get_current_user
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import (
    BOM,
    BOMItem,
    Manufacturer,
    PartNumberMapping,
    User,
)
from app.services.ai.providers import AIProviderError, GeminiProvider
from app.services.lifecycle.digikey_client import (
    DIGIKEY_TOKEN_URL,
    DigiKeyClient,
    DigiKeyClientError,
    DigiKeyErrorCategory,
    _parse_digikey_datetime,
    normalize_digikey_lifecycle,
)
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import (
    MatchClassification,
    NormalizedLifecycle,
    PcnNotificationCategory,
)
from app.services.lifecycle.outbound_guard import (
    FailClosedOfflineTransport,
    OutboundNetworkBlockedError,
    get_outbound_telemetry_summary,
    guard_decommissioned_nexar,
    reset_outbound_counters,
)
from app.services.lifecycle.registry import provider_registry
from app.services.risk_engine import calculate_transient_bom_item_risk


async def _make_memory_db() -> tuple[Any, AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory()


def _dk_eol_product(
    mpn: str,
    manufacturer: str,
    *,
    status: str = "Active",
    status_id: int = 0,
    eol: bool | None = False,
    disc: bool | None = False,
    ltb_iso: str | None = None,
    stock: int | None = 0,
    ncnr: bool | None = None,
) -> Dict[str, Any]:
    product: Dict[str, Any] = {
        "Manufacturer": {"Id": 296, "Name": manufacturer},
        "ManufacturerProductNumber": mpn,
        "ProductStatus": {"Id": status_id, "Status": status},
        "ProductVariations": [
            {
                "DigiKeyProductNumber": f"296-{mpn}-ND",
                "PackageType": {"Name": "Tube"},
                "QuantityAvailableforPackageType": stock,
                "MinimumOrderQuantity": 1,
                "StandardPricing": [{"BreakQuantity": 1, "UnitPrice": 12.0, "TotalPrice": 12.0}],
            }
        ],
        "QuantityAvailable": stock,
    }
    if eol is not None:
        product["EndOfLife"] = eol
    if disc is not None:
        product["Discontinued"] = disc
    if ltb_iso is not None:
        product["DateLastBuyChance"] = ltb_iso
    if ncnr is not None:
        product["Ncnr"] = ncnr
    return product


@pytest.mark.asyncio
async def test_fail_closed_outbound_blocking_counts_attempted_blocked_zero_transmitted(monkeypatch):
    reset_outbound_counters()
    monkeypatch.setattr(settings, "BLOCK_EXTERNAL_APIS", True)
    monkeypatch.setattr(settings, "AI_API_KEY", "dummy-offline-ai-key")

    # 1. DigiKey client with no custom transport installs FailClosedOfflineTransport before httpx.AsyncClient
    client = DigiKeyClient(client_id="id-1234", client_secret="sec-5678", max_transient_retries=0)
    assert isinstance(client._http_client._transport, FailClosedOfflineTransport)

    with pytest.raises(DigiKeyClientError) as exc_dk:
        await client.search_keyword("LM358P", "Texas Instruments")
    assert exc_dk.value.category == DigiKeyErrorCategory.NETWORK
    assert client.metrics.attempted_requests == 1
    assert client.metrics.blocked_requests == 1
    assert client.metrics.transmitted_requests == 0

    # ProductDetails & PCN also fail closed when subscription flag forced on unmocked client
    monkeypatch.setattr(settings, "DIGIKEY_PCN_ENDPOINT_CONFIRMED", True)
    with pytest.raises(DigiKeyClientError):
        await client.get_product_details("296-1395-5-ND")
    with pytest.raises(DigiKeyClientError):
        await client.get_product_change_notifications("296-1395-5-ND")
    await client.aclose()

    # 2. Gemini blocked fail-closed
    with pytest.raises(AIProviderError):
        GeminiProvider()

    # 3. Decommissioned Nexar always blocked fail-closed
    with pytest.raises(OutboundNetworkBlockedError):
        guard_decommissioned_nexar("batch_lookup")

    summary = get_outbound_telemetry_summary()
    assert summary["digikey"]["attempted"] >= 3
    assert summary["digikey"]["blocked"] == summary["digikey"]["attempted"]
    assert summary["digikey"]["transmitted"] == 0
    assert summary["nexar"]["attempted"] == 1
    assert summary["nexar"]["blocked"] == 1
    assert summary["nexar"]["transmitted"] == 0


@pytest.mark.parametrize(
    "status_text,eol,disc,expected_lc,expected_conflict",
    [
        ("Active", False, False, NormalizedLifecycle.ACTIVE, False),
        ("Not For New Designs", False, False, NormalizedLifecycle.NRND, False),
        ("Not Recommended for New Designs", False, False, NormalizedLifecycle.NRND, False),
        ("End of Life", True, False, NormalizedLifecycle.EOL, False),
        ("Last Time Buy", True, False, NormalizedLifecycle.EOL, False),
        ("LTB", False, False, NormalizedLifecycle.EOL, False),
        ("Obsolete", True, True, NormalizedLifecycle.OBSOLETE, False),
        ("Obsolete", False, False, NormalizedLifecycle.UNKNOWN, True),  # Conflict -> conservative UNKNOWN
        ("Discontinued at Digi-Key", False, True, NormalizedLifecycle.UNKNOWN, False),
        ("Discontinued at Digi-Key", True, True, NormalizedLifecycle.EOL, False),
        ("Preliminary", False, False, NormalizedLifecycle.UNKNOWN, False),
        ("Active", True, False, NormalizedLifecycle.UNKNOWN, True),
        ("Active", False, True, NormalizedLifecycle.UNKNOWN, True),
    ],
)
def test_lifecycle_normalization_mapping_rules(status_text, eol, disc, expected_lc, expected_conflict):
    lc, conflict = normalize_digikey_lifecycle(status_text, eol, disc)
    assert lc == expected_lc
    assert conflict is expected_conflict


def test_eol_and_ltb_date_parsing_never_fabricates():
    # Sentinel/invalid dates rejected cleanly
    assert _parse_digikey_datetime("0001-01-01T00:00:00Z") is None
    assert _parse_digikey_datetime("1980-01-01T00:00:00") is None
    assert _parse_digikey_datetime("not-a-date") is None
    assert _parse_digikey_datetime(None) is None

    valid = _parse_digikey_datetime("2026-11-27T00:00:00Z")
    assert valid is not None
    assert valid.year == 2026 and valid.month == 11 and valid.day == 27


@pytest.mark.asyncio
async def test_digikey_eol_ltb_zero_stock_and_missing_dates(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url == httpx.URL(DIGIKEY_TOKEN_URL):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
        kw = json.loads(request.content.decode()).get("Keywords", "")
        if "LTB" in kw:
            return httpx.Response(
                200,
                json={
                    "Products": [
                        _dk_eol_product(
                            kw,
                            "Texas Instruments",
                            status="Last Time Buy",
                            status_id=3,
                            eol=True,
                            disc=False,
                            ltb_iso="2026-11-27T00:00:00Z",
                            stock=0,
                            ncnr=True,
                        )
                    ]
                },
            )
        if "ZEROACT" in kw:
            return httpx.Response(
                200,
                json={
                    "Products": [
                        _dk_eol_product(
                            kw,
                            "Texas Instruments",
                            status="Active",
                            eol=False,
                            disc=False,
                            ltb_iso="0001-01-01T00:00:00Z",
                            stock=0,
                        )
                    ]
                },
            )
        return httpx.Response(200, json={"Products": []})

    client = DigiKeyClient(
        client_id="id", client_secret="sec", max_transient_retries=0, transport=httpx.MockTransport(handler)
    )
    provider = DigiKeyLifecycleProvider(client=client)

    eol_item = await provider.lookup_detailed("Texas Instruments", "SN74LTB01")
    assert eol_item is not None
    assert eol_item.normalized_lifecycle == NormalizedLifecycle.EOL
    assert eol_item.last_time_buy_date is not None
    assert eol_item.last_time_buy_date.strftime("%Y-%m-%d") == "2026-11-27"
    assert eol_item.eol_date is None  # Never fabricated from EndOfLife=True
    assert eol_item.last_ship_date is None
    assert eol_item.ncnr is True
    assert eol_item.eol_evidence_available is True

    zero_active = await provider.lookup_detailed("Texas Instruments", "ZEROACT01")
    assert zero_active is not None
    assert zero_active.normalized_lifecycle == NormalizedLifecycle.ACTIVE  # Zero stock never implies obsolete
    assert zero_active.last_time_buy_date is None  # Sentinel 0001-01-01 discarded cleanly

    missing = await provider.lookup_detailed("Texas Instruments", "MISSING99")
    assert missing is None


@pytest.mark.asyncio
async def test_pcn_parsing_identity_guard_and_unsupported_subscription(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    monkeypatch.setattr(settings, "DIGIKEY_PCN_ENDPOINT_CONFIRMED", False)

    # 1. Unmocked client with unconfirmed PCN subscription -> returns UNSUPPORTED_SUBSCRIPTION with 0 API calls
    unmocked_client = DigiKeyClient(client_id="id", client_secret="sec", max_transient_retries=0)
    res_unsub = await unmocked_client.get_product_change_notifications("296-1395-5-ND")
    assert res_unsub.status == "UNSUPPORTED_SUBSCRIPTION"
    assert res_unsub.subscription_confirmed is False
    assert res_unsub.notifications == []
    assert unmocked_client.metrics.attempted_requests == 0
    await unmocked_client.aclose()

    # 2. Mocked PCN endpoint: tests category normalization, URL XSS rejection, and mismatch blocking
    def pcn_handler(request: httpx.Request) -> httpx.Response:
        if request.url == httpx.URL(DIGIKEY_TOKEN_URL):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
        url_s = str(request.url)
        if "WRONG-PART-ND" in url_s:
            # Payload returned unrelated DigiKeyPartNumber -> must be rejected!
            return httpx.Response(
                200,
                json={
                    "DigiKeyPartNumber": "OTHER-UNRELATED-999-ND",
                    "ProductChangeNotifications": [
                        {
                            "DigiKeyPartNumber": "OTHER-UNRELATED-999-ND",
                            "PcnChangeDate": "2026-06-01T00:00:00Z",
                            "PcnTypeId": "41",
                            "PcnType": "Product Discontinuation Notice",
                            "PcnDescription": "Unrelated EOL notice",
                            "PcnLink": "https://media.digikey.com/pdf/PCNs/test.pdf",
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "DigiKeyPartNumber": "296-1395-5-ND",
                "ProductChangeNotifications": [
                    {
                        "DigiKeyPartNumber": "296-1395-5-ND",
                        "PcnChangeDate": "2026-03-10T09:00:00Z",
                        "PcnTypeId": "40",
                        "PcnType": "PCN Packaging",
                        "PcnDescription": "Tube label update",
                        "PcnLink": "https://media.digikey.com/pdf/PCNs/TI/pkg.pdf",
                    },
                    {
                        "DigiKeyPartNumber": "296-1395-5-ND",
                        "PcnChangeDate": "2026-04-01T00:00:00Z",
                        "PcnTypeId": "99",
                        "PcnType": "Product Discontinuation",
                        "PcnDescription": "PDN with unsafe link",
                        "PcnLink": "javascript:alert(1)",
                    },
                    {
                        # Unrelated notice injected inside array -> must be filtered out
                        "DigiKeyPartNumber": "999-INTRUDER-ND",
                        "PcnChangeDate": "2026-04-01T00:00:00Z",
                        "PcnTypeId": "10",
                        "PcnType": "Material Change",
                        "PcnDescription": "Should be ignored",
                        "PcnLink": "https://media.digikey.com/pdf/PCNs/bad.pdf",
                    },
                ],
            },
        )

    mocked_client = DigiKeyClient(
        client_id="id", client_secret="sec", max_transient_retries=0, transport=httpx.MockTransport(pcn_handler)
    )
    ok_pcn = await mocked_client.get_product_change_notifications(
        "296-1395-5-ND", expected_mpn="LM358P", expected_manufacturer="Texas Instruments"
    )
    assert ok_pcn.status == "SUPPORTED_AVAILABLE"
    assert len(ok_pcn.notifications) == 2  # Unrelated intruder filtered out!
    assert ok_pcn.notifications[0].notification_type == PcnNotificationCategory.PACKAGING_CHANGE
    assert ok_pcn.notifications[0].notification_url == "https://media.digikey.com/pdf/PCNs/TI/pkg.pdf"
    assert ok_pcn.notifications[1].notification_type == PcnNotificationCategory.PRODUCT_DISCONTINUATION
    assert ok_pcn.notifications[1].notification_url is None  # javascript: rejected!

    mismatch_pcn = await mocked_client.get_product_change_notifications("WRONG-PART-ND")
    assert mismatch_pcn.status == "IDENTITY_MISMATCH"
    assert mismatch_pcn.notifications == []

    # 3. Unexpected RuntimeError from a blocking transport wraps cleanly as DigiKeyClientError (no unhandled 500)
    def raising_handler(request: httpx.Request) -> httpx.Response:
        if request.url == httpx.URL(DIGIKEY_TOKEN_URL):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
        raise RuntimeError("Offline transport blocked PCN route")

    raising_client = DigiKeyClient(
        client_id="id", client_secret="sec", max_transient_retries=0, transport=httpx.MockTransport(raising_handler)
    )
    with pytest.raises(DigiKeyClientError) as exc_pcn:
        await raising_client.get_product_change_notifications("296-1395-5-ND")
    assert exc_pcn.value.category == DigiKeyErrorCategory.NETWORK


@pytest.mark.asyncio
async def test_risk_engine_eol_nrnd_obsolete_active_zero_stock_and_endpoint_pcn_gate(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    monkeypatch.setattr(settings, "DIGIKEY_PCN_ENDPOINT_CONFIRMED", False)
    engine, db = await _make_memory_db()

    try:
        user = User(id="u-8d", username="u8d", email="u8d@example.com", password_hash="h", role="Engineer", is_active=True)
        mfr_ti = Manufacturer(id="mfr-ti-8d", name="Texas Instruments", code="TI", country_of_origin="US")
        bom = BOM(id="bom-8d", name="Phase 8D BOM", filename="p8d.csv", file_path="p8d.csv", uploaded_by="u-8d")
        db.add_all([user, mfr_ti, bom])
        db.add(
            PartNumberMapping(
                id="mp-8d-1",
                internal_part_number="LM358P",
                manufacturer_id="mfr-ti-8d",
                manufacturer_part_number="LM358P",
                verification_status="VERIFIED",
                mapping_source="manual",
            )
        )
        # Historical Nexar record preserved alongside transient DigiKey risk tests
        db.add(
            PartIdentityLifecycle(
                id="pil-nx-8d",
                internal_part_number="CRCW08050000Z0EA",
                manufacturer="Vishay",
                manufacturer_part_number="CRCW08050000Z0EA",
                lifecycle_status="ACTIVE",
                provider="nexar",
                lookup_status="SUCCESS",
                verification_status="VERIFIED",
                match_type="EXACT_MATCH",
                retrieved_at=datetime.now(timezone.utc) - timedelta(days=90),
            )
        )
        item = BOMItem(
            id="bi-8d-1",
            bom_id="bom-8d",
            serial_number=1,
            original_part_number="LM358P",
            original_manufacturer="Texas Instruments",
            quantity=10,
            validation_status="MATCHED",
            confidence_score=100.0,
        )
        db.add(item)
        await db.commit()

        # Verify transient lifecycle risk weights across ACTIVE, NRND, EOL, OBSOLETE, UNKNOWN
        for lc_str, expected_lr in [("ACTIVE", 0.0), ("NRND", 60.0), ("EOL", 80.0), ("OBSOLETE", 100.0), ("UNKNOWN", 50.0)]:
            r = await calculate_transient_bom_item_risk(
                item,
                db,
                transient_lifecycle_data=type(
                    "TL",
                    (),
                    {"lifecycle_status": lc_str, "end_of_life_date": None, "source": "digikey", "retrieved_at": datetime.now(timezone.utc)},
                )(),
            )
            assert r["lifecycle_risk"] == expected_lr
            assert r["persisted_to_database"] is False
            assert r["risk_basis"] == "TRANSIENT_DIGIKEY"
            # Verify formula weight arithmetic exactly: 0.25*L + 0.20*E + 0.15*S + 0.20*C + 0.20*M
            expected_overall = round(
                r["lifecycle_risk"] * 0.25
                + r["eol_risk"] * 0.20
                + r["supplier_risk"] * 0.15
                + r["compliance_risk"] * 0.20
                + r["match_confidence_risk"] * 0.20,
                2,
            )
            assert r["overall_risk_score"] == expected_overall

        # Verify /product-info/part/details includes LTB & PCN data without persisting to SQLite
        def dk_handler(request: httpx.Request) -> httpx.Response:
            if request.url == httpx.URL(DIGIKEY_TOKEN_URL):
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
            if "productchangenotifications" in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "DigiKeyPartNumber": "296-LM358P-ND",
                        "ProductChangeNotifications": [
                            {
                                "DigiKeyPartNumber": "296-LM358P-ND",
                                "PcnChangeDate": "2026-02-01T00:00:00Z",
                                "PcnTypeId": "1",
                                "PcnType": "EOL Notification",
                                "PcnDescription": "End of Life transition",
                                "PcnLink": "https://media.digikey.com/pdf/PCNs/TI/eol.pdf",
                            }
                        ],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "Product": _dk_eol_product(
                        "LM358P",
                        "Texas Instruments",
                        status="Last Time Buy",
                        status_id=3,
                        eol=True,
                        disc=False,
                        ltb_iso="2026-12-31T00:00:00Z",
                        stock=0,
                    )
                },
            )

        provider = DigiKeyLifecycleProvider(
            client=DigiKeyClient(
                client_id="id",
                client_secret="sec",
                max_transient_retries=0,
                transport=httpx.MockTransport(dk_handler),
            )
        )
        orig_default = provider_registry._default_provider_name
        orig_dk = provider_registry._providers.get("digikey")
        provider_registry.set_default_provider("digikey")
        provider_registry.register_provider("digikey", provider)

        async def _ov_db():
            yield db

        async def _ov_user():
            return user

        prev_overrides = dict(app.dependency_overrides)
        app.dependency_overrides[get_db] = _ov_db
        app.dependency_overrides[get_current_user] = _ov_user
        try:
            with TestClient(app) as client:
                r = client.post(
                    "/api/v1/product-info/part/details",
                    json={
                        "part_number": "LM358P",
                        "manufacturer": "Texas Instruments",
                        "product_number": "LM358P",
                        "required_quantity": 5,
                        "include_pcn": True,
                    },
                )
                assert r.status_code == 200
                body = r.json()
                assert body["lifecycle_status"] == "EOL"
                assert body["last_time_buy_date"].startswith("2026-12-31")
                assert body["eol_date"] is None
                assert body["pcn_summary"]["status"] == "SUPPORTED_AVAILABLE"
                assert body["pcn_summary"]["notifications"][0]["notification_type"] == "PRODUCT_DISCONTINUATION"
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(prev_overrides)
            provider_registry.set_default_provider(orig_default)
            if orig_dk is not None:
                provider_registry.register_provider("digikey", orig_dk)
            else:
                provider_registry._providers.pop("digikey", None)

        # Verify ZERO DigiKey rows persisted in DB and historical Nexar untouched
        pils = (await db.execute(select(PartIdentityLifecycle))).scalars().all()
        assert len(pils) == 1 and pils[0].provider == "nexar"
    finally:
        await db.close()
        await engine.dispose()
