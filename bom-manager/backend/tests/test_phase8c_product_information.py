"""
Phase 8C — DigiKey Product Information, Transient Evaluation, Stock, Pricing,
Historical Separation, and Non-Persistence Regression Tests.

100% offline mocked (0 live DigiKey, Nexar, or Gemini API calls).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Dict, List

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
    PartNumberAlias,
    PartNumberMapping,
    RiskAssessment,
    User,
)
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.digikey_client import (
    DIGIKEY_KEYWORD_SEARCH_URL,
    DIGIKEY_TOKEN_URL,
    DigiKeyClient,
    DigiKeyPricingTier,
    DigiKeyProductData,
    DigiKeyProductVariation,
    sanitize_external_url,
)
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import FreshnessStatus, MatchClassification, NormalizedLifecycle
from app.services.lifecycle.product_pricing import (
    StockAvailabilityStatus,
    aggregate_bom_cost_report,
    compute_purchase_quantity,
    evaluate_product_for_quantity,
    evaluate_stock_status,
)
from app.services.lifecycle.registry import provider_registry
from app.services.lifecycle.retention_policy import evaluate_record_freshness
from app.services.lifecycle.service import LifecycleService
from app.services.risk_engine import (
    calculate_bom_item_risk,
    calculate_transient_bom_item_risk,
)


async def _make_memory_db() -> tuple[Any, AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory()


def _dk_rich_product(
    mpn: str,
    manufacturer: str,
    *,
    status: str = "Active",
    eol: bool = False,
    disc: bool = False,
    variations: List[Dict[str, Any]] | None = None,
    top_stock: int | None = None,
    top_price: float | None = None,
    currency: str = "INR",
    datasheet_url: str | None = "https://www.ti.com/lit/ds/symlink/lm358.pdf",
    product_url: str | None = "https://www.digikey.in/en/products/detail/texas-instruments/LM358P/277042",
    rohs: str = "ROHS3 Compliant",
    params: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    product: Dict[str, Any] = {
        "Manufacturer": {"Id": 296, "Name": manufacturer},
        "ManufacturerProductNumber": mpn,
        "Description": {
            "ProductDescription": f"IC OPAMP GP 2 CIRCUIT 8DIP {mpn}",
            "DetailedDescription": f"General Purpose Amplifier 2 Circuit 8-PDIP ({mpn})",
        },
        "ProductStatus": {"Id": 0, "Status": status},
        "EndOfLife": eol,
        "Discontinued": disc,
        "Classifications": {
            "RohsStatus": rohs,
            "MoistureSensitivityLevel": "1  (Unlimited)",
            "ExportControlClassNumber": "EAR99",
            "HtsusCode": "8542.33.0001",
        },
        "DatasheetUrl": datasheet_url,
        "ProductUrl": product_url,
        "Parameters": params
        if params is not None
        else [
            {"ParameterId": 16, "ParameterText": "Package / Case", "ValueId": "1", "ValueText": "8-DIP"},
            {"ParameterId": 41, "ParameterText": "Supply Voltage", "ValueId": "2", "ValueText": "3V ~ 32V"},
        ],
        "ProductVariations": variations
        if variations is not None
        else [
            {
                "DigiKeyProductNumber": f"296-{mpn}-CT-ND",
                "PackageType": {"Id": 2, "Name": "Cut Tape (CT)"},
                "QuantityAvailableforPackageType": 120,
                "MinimumOrderQuantity": 1,
                "OrderIncrement": 1,
                "StandardPricing": [
                    {"BreakQuantity": 1, "UnitPrice": 42.5, "TotalPrice": 42.5},
                    {"BreakQuantity": 10, "UnitPrice": 35.125, "TotalPrice": 351.25},
                ],
            }
        ],
    }
    if top_stock is not None:
        product["QuantityAvailable"] = top_stock
    if top_price is not None:
        product["UnitPrice"] = top_price
    return product


def _build_provider(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    currency: str = "INR",
) -> DigiKeyLifecycleProvider:
    client = DigiKeyClient(
        client_id="test-dk-id",
        client_secret="test-dk-secret",
        locale_site="IN",
        locale_currency=currency,
        locale_language="en",
        max_transient_retries=0,
        retry_backoff_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    return DigiKeyLifecycleProvider(client=client)


def test_stock_availability_status_distinguishes_zero_missing_insufficient():
    assert evaluate_stock_status(100, 10) == (StockAvailabilityStatus.IN_STOCK, 0)
    assert evaluate_stock_status(0, 10) == (StockAvailabilityStatus.OUT_OF_STOCK, 10)
    assert evaluate_stock_status(4, 10) == (StockAvailabilityStatus.INSUFFICIENT_STOCK, 6)
    assert evaluate_stock_status(None, 10) == (StockAvailabilityStatus.UNKNOWN, 0)


def test_moq_and_order_increment_calculation():
    # Req 3, MOQ 10, Increment 5 -> Buy 10 (excess 7)
    assert compute_purchase_quantity(3, moq=10, order_increment=5) == (10, 7, True)
    # Req 12, MOQ 5, Increment 5 -> Buy 15 (excess 3)
    assert compute_purchase_quantity(12, moq=5, order_increment=5) == (15, 3, True)
    # Req 10, MOQ 5, Increment 5 -> Buy 10 (no adjustment)
    assert compute_purchase_quantity(10, moq=5, order_increment=5) == (10, 0, False)
    # Req 0 -> Buy 0
    assert compute_purchase_quantity(0, moq=10, order_increment=5) == (0, 0, False)


def test_external_url_validation_blocks_xss_and_allows_https():
    assert sanitize_external_url("https://www.digikey.com/part/123") == "https://www.digikey.com/part/123"
    assert sanitize_external_url("http://example.com/ds.pdf") == "http://example.com/ds.pdf"
    assert sanitize_external_url("javascript:alert(1)") is None
    assert sanitize_external_url("data:text/html,<script>1</script>") is None
    assert sanitize_external_url("ftp://files.example.com/a.pdf") is None
    assert sanitize_external_url("") is None
    assert sanitize_external_url(None) is None


@pytest.mark.asyncio
async def test_packaging_variation_non_overlapping_and_decimal_pricing(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    raw = _dk_rich_product(
        "LM358P",
        "Texas Instruments",
        variations=[
            {
                "DigiKeyProductNumber": "296-LM358P-DR-ND",
                "PackageType": {"Id": 3, "Name": "Digi-Reel®"},
                "QuantityAvailableforPackageType": 5000,
                "MinimumOrderQuantity": 1,
                "DigiReelFee": 7.0,
                "StandardPricing": [{"BreakQuantity": 1, "UnitPrice": 0.50, "TotalPrice": 0.50}],
            },
            {
                "DigiKeyProductNumber": "296-LM358P-CT-ND",
                "PackageType": {"Id": 2, "Name": "Cut Tape (CT)"},
                "QuantityAvailableforPackageType": 250,
                "MinimumOrderQuantity": 5,
                "OrderIncrement": 5,
                "StandardPricing": [
                    {"BreakQuantity": 1, "UnitPrice": 0.4567, "TotalPrice": 0.46},
                    {"BreakQuantity": 10, "UnitPrice": 0.3456, "TotalPrice": 3.46},
                ],
            },
            {
                "DigiKeyProductNumber": "296-LM358P-TR-ND",
                "PackageType": {"Id": 1, "Name": "Tape & Reel (TR)"},
                "QuantityAvailableforPackageType": 2500,
                "MinimumOrderQuantity": 2500,
                "OrderIncrement": 2500,
                "StandardPricing": [{"BreakQuantity": 2500, "UnitPrice": 0.21, "TotalPrice": 525.00}],
            },
        ],
        datasheet_url="javascript:alert(1)",
        product_url="https://www.digikey.in/en/products/detail/texas-instruments/LM358P/277042",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url == httpx.URL(DIGIKEY_TOKEN_URL):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
        return httpx.Response(
            200,
            json={"Products": [raw], "ProductsCount": 1},
            headers={"X-RateLimit-Remaining": "990", "X-RateLimit-Limit": "1000"},
        )

    provider = _build_provider(handler, currency="USD")
    product = await provider.lookup_detailed("Texas Instruments", "LM358P")
    assert product is not None
    assert product.match_classification == MatchClassification.EXACT_MATCH
    # Zero stock never needed here; ensure Cut Tape (no DigiReel fee, lowest MOQ capable) is chosen, NOT 250 + 2500 summed!
    ev = evaluate_product_for_quantity(
        product,
        group_key="TEST::LM358P",
        part_number="LM358P",
        required_quantity=7,
    )
    assert ev.selected_package_type == "Cut Tape (CT)"
    assert ev.available_stock == 250  # Not 2750 or 7750!
    assert ev.purchase_quantity == 10  # Req 7 -> MOQ 5, Inc 5 -> 10
    assert ev.excess_quantity == 3
    assert ev.minimum_order_adjusted is True
    assert ev.applied_break_quantity == 10
    assert Decimal(ev.unit_price or "0") == Decimal("0.3456")
    # Exact Decimal: 10 * 0.3456 = 3.456 -> ROUND_HALF_UP => 3.46
    assert ev.extended_line_cost == "3.46"
    assert ev.stock_status == StockAvailabilityStatus.IN_STOCK
    assert ev.datasheet_url is None  # javascript: sanitized out!
    assert ev.product_url == "https://www.digikey.in/en/products/detail/texas-instruments/LM358P/277042"
    assert ev.rohs_status == "ROHS3 Compliant"
    assert ev.moisture_sensitivity_level == "1  (Unlimited)"
    assert ev.export_control_class_number == "EAR99"
    assert ev.htsus_code == "8542.33.0001"
    assert len(ev.parameters) == 2
    assert ev.is_guaranteed_realtime_inventory is False
    assert ev.response_source_endpoint == "keyword_search"


def test_aggregate_bom_cost_complete_partial_and_mixed_currency():
    complete_prod = DigiKeyProductData(
        matched_mpn="LM358P",
        manufacturer="Texas Instruments",
        canonical_manufacturer="Texas Instruments",
        digikey_product_number="296-LM358P-CT-ND",
        normalized_lifecycle=NormalizedLifecycle.ACTIVE,
        currency="INR",
        match_classification=MatchClassification.EXACT_MATCH,
        variations=[
            DigiKeyProductVariation(
                digikey_product_number="296-LM358P-CT-ND",
                package_type="Cut Tape (CT)",
                quantity_available_for_package_type=120,
                minimum_order_quantity=1,
                order_increment=1,
                standard_pricing=[
                    DigiKeyPricingTier(break_quantity=1, unit_price=42.5, total_price=42.5),
                    DigiKeyPricingTier(break_quantity=10, unit_price=35.125, total_price=351.25),
                ],
            )
        ],
    )
    noprice_prod = DigiKeyProductData(
        matched_mpn="NOPRICE-1",
        manufacturer="Texas Instruments",
        canonical_manufacturer="Texas Instruments",
        digikey_product_number="296-NOPRICE-ND",
        normalized_lifecycle=NormalizedLifecycle.ACTIVE,
        currency="INR",
        match_classification=MatchClassification.EXACT_MATCH,
        variations=[
            DigiKeyProductVariation(
                digikey_product_number="296-NOPRICE-ND",
                package_type="Tube",
                quantity_available_for_package_type=0,
                standard_pricing=[],
            )
        ],
    )

    complete = aggregate_bom_cost_report(
        bom_id="b1",
        bom_name="Complete BOM",
        provider="digikey",
        total_line_items=1,
        evaluations=[
            evaluate_product_for_quantity(
                complete_prod,
                group_key="g1",
                part_number="LM358P",
                required_quantity=10,
            )
        ],
    )
    assert complete.estimate_completeness == "COMPLETE"
    assert complete.total_estimated_cost == "351.25"
    assert complete.currency == "INR"

    partial = aggregate_bom_cost_report(
        bom_id="b2",
        bom_name="Partial BOM",
        provider="digikey",
        total_line_items=2,
        evaluations=[
            complete.items[0],
            evaluate_product_for_quantity(
                noprice_prod,
                group_key="g2",
                part_number="NOPRICE-1",
                required_quantity=5,
            ),
        ],
    )
    assert partial.estimate_completeness == "PARTIAL"
    assert partial.out_of_stock_components == 1
    assert partial.total_estimated_cost == "351.25"

    # Mixed currencies must not be blindly summed
    usd_item = complete.items[0].model_copy(update={"currency": "USD"})
    mixed = aggregate_bom_cost_report(
        bom_id="b3",
        bom_name="Mixed",
        provider="digikey",
        total_line_items=2,
        evaluations=[complete.items[0], usd_item],
    )
    assert mixed.mixed_currency_conflict is True
    assert mixed.estimate_completeness == "UNAVAILABLE"
    assert mixed.total_estimated_cost is None


@pytest.mark.asyncio
async def test_phase8c_blocks_persistent_digikey_writes_and_separates_historical_nexar(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    engine, db = await _make_memory_db()
    try:
        user = User(id="u-8c", username="u8c", email="u8c@example.com", password_hash="h", role="Engineer", is_active=True)
        mfr_ti = Manufacturer(id="mfr-ti-8c", name="Texas Instruments", code="TI", country_of_origin="US")
        bom = BOM(id="bom-8c", name="Phase 8C BOM", filename="p8c.csv", file_path="p8c.csv", uploaded_by="u-8c")
        db.add_all([user, mfr_ti, bom])

        # Historical Nexar item (100 days old -> must be HISTORICAL, preserved untouched)
        old_ts = datetime.now(timezone.utc) - timedelta(days=100)
        db.add(
            PartNumberMapping(
                id="map-hist",
                internal_part_number="HIST-IPN-1",
                manufacturer_id="mfr-ti-8c",
                manufacturer_part_number="SN74HC00N",
                verification_status="VERIFIED",
                mapping_source="manual",
            )
        )
        db.add(
            PartIdentityLifecycle(
                id="pil-hist",
                internal_part_number="HIST-IPN-1",
                manufacturer="Texas Instruments",
                manufacturer_part_number="SN74HC00N",
                lifecycle_status="ACTIVE",
                provider="nexar",
                lookup_status="SUCCESS",
                verification_status="VERIFIED",
                match_type="EXACT_MATCH",
                retrieved_at=old_ts,
            )
        )
        # Verified uncached DigiKey candidate
        db.add(
            PartNumberMapping(
                id="map-dk",
                internal_part_number="DK-IPN-1",
                manufacturer_id="mfr-ti-8c",
                manufacturer_part_number="LM358P",
                verification_status="VERIFIED",
                mapping_source="manual",
            )
        )
        item_hist = BOMItem(
            id="bi-hist",
            bom_id="bom-8c",
            serial_number=1,
            original_part_number="HIST-IPN-1",
            original_manufacturer="Texas Instruments",
            quantity=5,
            validation_status="MATCHED",
            confidence_score=95.0,
        )
        item_dk = BOMItem(
            id="bi-dk",
            bom_id="bom-8c",
            serial_number=2,
            original_part_number="DK-IPN-1",
            original_manufacturer="Texas Instruments",
            quantity=4,
            validation_status="MATCHED",
            confidence_score=95.0,
        )
        db.add_all([item_hist, item_dk])
        await db.commit()

        # Check FreshnessStatus.HISTORICAL on Nexar record
        pil_hist = (await db.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.id == "pil-hist"))).scalar_one()
        ev_hist = evaluate_record_freshness(pil_hist)
        assert ev_hist.freshness_status == FreshnessStatus.HISTORICAL
        assert ev_hist.refresh_required is True
        assert ev_hist.cache_eligible is True  # Preserved historical baseline when force_refresh=False
        assert ev_hist.risk_evidence_usable is True

        # Historical risk calculation preserves baseline formula & labels HISTORICAL_NEXAR_BASELINE
        ra_hist = await calculate_bom_item_risk(item_hist, db)
        assert ra_hist is not None
        assert "historical baseline" in (ra_hist.notes or "").lower()

        api_calls = {"keyword": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url == httpx.URL(DIGIKEY_TOKEN_URL):
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
            api_calls["keyword"] += 1
            body = json.loads(request.content.decode())
            kw = body.get("Keywords", "")
            mpn = "SN74HC00N" if "SN74HC00N" in kw else "LM358P"
            return httpx.Response(
                200,
                json={"Products": [_dk_rich_product(mpn, "Texas Instruments", status="Active")], "ProductsCount": 1},
            )

        provider = _build_provider(handler)
        svc = LifecycleService(identity_resolver=IdentityResolver(), provider=provider)
        batch_res = await svc.process_bom_lifecycle("bom-8c", db, force_refresh=False)

        assert batch_res["storage_mode"] == "TRANSIENT_ONLY_UNCONFIRMED"
        assert batch_res["persisted_to_database"] is False
        assert api_calls["keyword"] == 1  # HIST-IPN-1 reused historical baseline; DK-IPN-1 called DigiKey transiently

        # CRITICAL SAFETY ASSERTION:
        # 1. Zero DigiKey rows written to part_identity_lifecycle!
        all_pils = (await db.execute(select(PartIdentityLifecycle))).scalars().all()
        assert len(all_pils) == 1
        assert all_pils[0].provider == "nexar"
        assert all_pils[0].internal_part_number == "HIST-IPN-1"

        # 2. Explicit force_refresh bypasses historical Nexar cache WITHOUT overwriting Nexar DB row
        await svc.process_bom_lifecycle("bom-8c", db, force_refresh=True)
        assert api_calls["keyword"] == 3  # +2: both HIST-IPN-1 and DK-IPN-1 refreshed via DigiKey
        all_pils_after = (await db.execute(select(PartIdentityLifecycle))).scalars().all()
        assert len(all_pils_after) == 1
        assert all_pils_after[0].provider == "nexar"
        assert all_pils_after[0].internal_part_number == "HIST-IPN-1"

        # 3. Zero DigiKey-derived risk reductions written to RiskAssessment!
        dk_ra = (await db.execute(select(RiskAssessment).where(RiskAssessment.bom_item_id == "bi-dk"))).scalar_one_or_none()
        assert dk_ra is None or "digikey" not in (dk_ra.notes or "").lower()

        # 4. Transient risk in memory computes TRANSIENT_DIGIKEY accurately
        t_risk = await calculate_transient_bom_item_risk(
            item_dk,
            db,
            transient_lifecycle_data=type(
                "TL",
                (),
                {
                    "lifecycle_status": "ACTIVE",
                    "eol_date": None,
                    "source": "digikey",
                    "retrieved_at": datetime.now(timezone.utc),
                },
            )(),
        )
        assert t_risk["risk_basis"] == "TRANSIENT_DIGIKEY"
        assert t_risk["persisted_to_database"] is False
        assert t_risk["lifecycle_risk"] == 0.0  # Weight formula preserved (ACTIVE = 0 lifecycle risk)
    finally:
        await db.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_mismatch_alias_coalescing_and_quota_exhaustion(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    calls = {"search": 0}

    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.01)
        if request.url == httpx.URL(DIGIKEY_TOKEN_URL):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
        calls["search"] += 1
        kw = json.loads(request.content.decode()).get("Keywords", "")
        if kw == "BADMFR":
            # Wrong manufacturer -> rejected
            return httpx.Response(
                200,
                json={"Products": [_dk_rich_product("BADMFR", "STMicroelectronics")], "ProductsCount": 1},
            )
        if kw == "ALIASMPN":
            return httpx.Response(
                200,
                json={"Products": [_dk_rich_product("ALIASMPN-REV2", "Texas Instruments")], "ProductsCount": 1},
            )
        return httpx.Response(
            200,
            json={"Products": [_dk_rich_product("COALESCE1", "Texas Instruments")], "ProductsCount": 1},
        )

    provider = _build_provider(handler)

    # Mismatch rejected
    assert await provider.lookup_detailed("Texas Instruments", "BADMFR") is None

    # Verified alias accepted
    alias_hit = await provider.lookup_detailed("Texas Instruments", "ALIASMPN", verified_aliases=["ALIASMPN-REV2"])
    assert alias_hit is not None
    assert alias_hit.match_classification == MatchClassification.VERIFIED_ALIAS

    # Also verify single-flight coalescing across 5 concurrent callers + quota exhaustion halt
    from app.api.v1.endpoints.product_info import _singleflight_product_lookup

    before_calls = calls["search"]
    results = await asyncio.gather(
        *[
            _singleflight_product_lookup(
                provider,
                mode="keyword_search",
                manufacturer="Texas Instruments",
                target_mpn="COALESCE1",
            )
            for _ in range(5)
        ]
    )
    assert calls["search"] == before_calls + 1
    assert sum(1 for _, coalesced in results if not coalesced) == 1
    assert sum(1 for _, coalesced in results if coalesced) == 4

    provider.client._rate_limit_state.daily_quota_exhausted = True
    provider.client._rate_limit_state.daily_remaining = 0
    with pytest.raises(Exception) as exc_info:
        await provider.lookup_detailed("Texas Instruments", "COALESCE1")
    assert "quota" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_product_info_endpoints_auth_pooling_coalescing_product_details(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    engine, db = await _make_memory_db()
    http_calls = {"keyword": 0, "details": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url == httpx.URL(DIGIKEY_TOKEN_URL):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
        url_str = str(request.url)
        if "productdetails" in url_str:
            http_calls["details"] += 1
            return httpx.Response(
                200,
                json={"Product": _dk_rich_product("LM358P", "Texas Instruments", status="Not For New Designs")},
            )
        http_calls["keyword"] += 1
        return httpx.Response(
            200,
            json={"Products": [_dk_rich_product("LM358P", "Texas Instruments", status="Active")], "ProductsCount": 1},
        )

    provider = _build_provider(handler)
    orig_default = provider_registry._default_provider_name
    orig_instance = provider_registry._providers.get("digikey")
    provider_registry.set_default_provider("digikey")
    provider_registry.register_provider("digikey", provider)

    owner = User(id="owner-1", username="owner1", email="o1@example.com", password_hash="h", role="Engineer", is_active=True)
    other = User(id="other-1", username="other1", email="o2@example.com", password_hash="h", role="Engineer", is_active=True)
    mfr_ti = Manufacturer(id="mfr-ti-pool", name="Texas Instruments", code="TI", country_of_origin="US")
    bom = BOM(id="bom-pool", name="Pooling BOM", filename="pool.csv", file_path="pool.csv", uploaded_by="owner-1")
    db.add_all([owner, other, mfr_ti, bom])
    db.add(
        PartNumberMapping(
            id="mp-lm",
            internal_part_number="RES-LM358",
            manufacturer_id="mfr-ti-pool",
            manufacturer_part_number="LM358P",
            verification_status="VERIFIED",
            mapping_source="manual",
        )
    )
    db.add(
        PartNumberAlias(
            id="al-lm",
            requested_manufacturer="Texas Instruments",
            requested_mpn="LM358P",
            returned_manufacturer="Texas Instruments",
            returned_mpn="LM358P-TI",
            variant_type="PACKAGING_VARIANT",
            verification_status="VERIFIED",
        )
    )
    # Two duplicate rows of same verified part (4 + 7 = 11 -> crosses qty-10 price break!) + 1 unverified IPN
    db.add_all([
        BOMItem(
            id="li-1",
            bom_id="bom-pool",
            serial_number=1,
            original_part_number="RES-LM358",
            original_manufacturer="Texas Instruments",
            quantity=4,
            validation_status="MATCHED",
            confidence_score=100.0,
        ),
        BOMItem(
            id="li-2",
            bom_id="bom-pool",
            serial_number=2,
            original_part_number="RES-LM358",
            original_manufacturer="TI",
            quantity=7,
            validation_status="MATCHED",
            confidence_score=100.0,
        ),
        BOMItem(
            id="li-unverified",
            bom_id="bom-pool",
            serial_number=3,
            original_part_number="INTERNAL-ONLY-99",
            original_manufacturer="",
            quantity=2,
            validation_status="UNMATCHED",
            confidence_score=0.0,
        ),
    ])
    await db.commit()

    async def _override_db():
        yield db

    current_user_box = {"user": owner}

    async def _override_user():
        return current_user_box["user"]

    prev_overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(app) as client:
            # 1. Unauthenticated access -> 401
            app.dependency_overrides.pop(get_current_user, None)
            r_unauth = client.post("/api/v1/product-info/bom/bom-pool", json={})
            assert r_unauth.status_code == 401

            # 2. Non-owner access -> 404
            app.dependency_overrides[get_current_user] = _override_user
            current_user_box["user"] = other
            r_other = client.post("/api/v1/product-info/bom/bom-pool", json={})
            assert r_other.status_code == 404

            # 3. Owner request pools duplicate BOM rows (4+7=11 -> 10+ break @ 35.125 -> 11*35.125 = 386.38)
            #    and blocks unverified IPN with 0 extra API calls!
            current_user_box["user"] = owner
            r_bom = client.post("/api/v1/product-info/bom/bom-pool", json={"max_components": 25})
            assert r_bom.status_code == 200
            data = r_bom.json()
            assert data["persisted_to_database"] is False
            assert data["persisted_to_browser_storage"] is False
            assert data["actual_digikey_requests"] == 1
            assert http_calls["keyword"] == 1
            assert data["blocked_identities"] == 1
            assert data["estimate_completeness"] == "PARTIAL"
            assert data["total_estimated_cost"] == "386.38"
            assert len(data["items"]) == 2
            pooled = next(i for i in data["items"] if i["part_number"] == "RES-LM358")
            assert pooled["required_quantity"] == 11
            assert pooled["applied_break_quantity"] == 10
            assert set(pooled["bom_line_ids"]) == {"li-1", "li-2"}
            assert pooled["transient_risk"]["risk_basis"] == "TRANSIENT_DIGIKEY"

            # 4. Single-part ProductDetails endpoint uses ProductDetails V4 URL
            r_det = client.post(
                "/api/v1/product-info/part/details",
                json={
                    "part_number": "RES-LM358",
                    "manufacturer": "Texas Instruments",
                    "product_number": "LM358P",
                    "required_quantity": 10,
                    "use_product_details_endpoint": True,
                },
            )
            assert r_det.status_code == 200
            det = r_det.json()
            assert det["response_source_endpoint"] == "product_details"
            assert det["is_guaranteed_realtime_inventory"] is True
            assert det["lifecycle_status"] == "NRND"
            assert http_calls["details"] == 1

            # 5. Unverified IPN on /part/details -> 403 blocked cleanly
            r_blk = client.post(
                "/api/v1/product-info/part/details",
                json={"part_number": "UNVERIFIED-XYZ", "manufacturer": "", "required_quantity": 1},
            )
            assert r_blk.status_code == 403

        # Confirm zero DigiKey rows leaked to SQLite across all requests!
        assert (await db.execute(select(PartIdentityLifecycle))).scalars().all() == []
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev_overrides)
        provider_registry.set_default_provider(orig_default)
        if orig_instance is not None:
            provider_registry.register_provider("digikey", orig_instance)
        else:
            provider_registry._providers.pop("digikey", None)
        await db.close()
        await engine.dispose()
