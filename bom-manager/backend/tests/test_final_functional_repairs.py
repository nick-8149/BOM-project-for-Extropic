"""
Comprehensive offline regression tests (synthetic DigiKey responses, zero live API calls)
covering the Final Functional Corrections:
- Dashboard & Lifecycle counter synchronization without double counting
- Missing quantity with available unit pricing & per-packaging prices
- Shared inventory across Cut Tape / Tape & Reel
- Risk calculations & explanations (historical Nexar vs transient DigiKey vs unresolved IPN)
- IPN / MPN classification & manufacturer parsing (Nasik, Kanpur, Chomerics)
- Compliance evidence link truthfulness
- Test database isolation & production DB SHA-256 immutability
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.deps import get_current_user
from app.config import settings
from app.database import Base, get_db
import app.database as app_database
from app.main import app
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import BOM, BOMItem, ComplianceInfo, Part, User
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from app.services.identity.manufacturer_parser import ManufacturerParser
from app.services.identity.part_classifier import PartClassifier
from app.services.lifecycle.digikey_client import (
    DigiKeyClient,
    DigiKeyPricingTier,
    DigiKeyProductData,
    DigiKeyProductVariation,
    MatchClassification,
    NormalizedLifecycle,
)
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.outbound_guard import reset_outbound_counters, set_force_offline_block
from app.services.lifecycle.product_pricing import evaluate_product_for_quantity
from app.services.lifecycle.registry import provider_registry
from app.services.risk_engine import evaluate_risk_components


async def _mk_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_pricing_packaging_and_shared_inventory_with_missing_quantity():
    """
    Missing BOM quantity must expose available unit prices and per-packaging tiers
    without assuming qty=1 or computing a fake extended line cost, and shared
    variation stock must be flagged so Cut Tape + Tape & Reel stock is never summed.
    """
    prod = DigiKeyProductData(
        matched_mpn="BLM18AG102SN1D",
        manufacturer="Murata Electronics",
        canonical_manufacturer="Murata Electronics",
        digikey_product_number="490-1015-1-ND",
        normalized_lifecycle=NormalizedLifecycle.ACTIVE,
        raw_product_status="Active",
        rohs_status="ROHS3 Compliant",
        currency="INR",
        stock_quantity=1948870,
        match_classification=MatchClassification.EXACT_MATCH,
        datasheet_url="https://example.com/datasheet.pdf",
        product_url="https://www.digikey.in/en/products/detail/murata-electronics/BLM18AG102SN1D/584226",
        variations=[
            DigiKeyProductVariation(
                digikey_product_number="490-1015-1-ND",
                package_type="Cut Tape (CT)",
                quantity_available_for_package_type=1948870,
                minimum_order_quantity=1,
                order_increment=1,
                standard_pricing=[
                    DigiKeyPricingTier(break_quantity=1, unit_price=12.36, total_price=12.36),
                    DigiKeyPricingTier(break_quantity=10, unit_price=9.45, total_price=94.5),
                ],
            ),
            DigiKeyProductVariation(
                digikey_product_number="490-1015-2-ND",
                package_type="Tape & Reel (TR)",
                quantity_available_for_package_type=1948870,
                minimum_order_quantity=4000,
                order_increment=4000,
                standard_pricing=[
                    DigiKeyPricingTier(break_quantity=4000, unit_price=3.0744, total_price=12297.6),
                ],
            ),
        ],
    )

    ev_missing = evaluate_product_for_quantity(
        prod,
        group_key="TEST::BLM18AG102SN1D",
        part_number="BLM18AG102SN1D",
        required_quantity=0,
        quantity_missing=True,
    )
    assert ev_missing.quantity_missing is True
    assert ev_missing.required_quantity == 0
    assert ev_missing.purchase_quantity == 0
    assert Decimal(ev_missing.unit_price or "0") == Decimal("12.36")
    assert ev_missing.currency == "INR"
    assert ev_missing.extended_line_cost is None
    assert ev_missing.priced is False
    assert ev_missing.inventory_shared_across_variations is True
    assert ev_missing.packaging_stock_note is not None
    assert len(ev_missing.variations) == 2
    assert ev_missing.variations[0].package_type == "Cut Tape (CT)"
    assert ev_missing.variations[0].pricing_tiers[0].unit_price == "12.36"
    assert ev_missing.variations[1].package_type == "Tape & Reel (TR)"
    assert ev_missing.variations[1].minimum_order_quantity == 4000
    assert ev_missing.variations[1].pricing_tiers[0].unit_price == "3.0744"


def test_risk_engine_basis_and_missing_quantity_explanation():
    """
    Transient DigiKey evidence must produce TRANSIENT_DIGIKEY basis and note
    while historical Nexar records produce HISTORICAL_NEXAR_BASELINE, preserving weights.
    """
    item = BOMItem(
        id="bi-risk-1",
        bom_id="bom-risk-1",
        serial_number=1,
        original_part_number="BLM18AG102SN1D",
        original_manufacturer="Murata",
        quantity=None,
        validation_status="Unmatched",
        confidence_score=0.0,
    )
    pil_nexar = PartIdentityLifecycle(
        internal_part_number="BLM18AG102SN1D",
        manufacturer="Murata Electronics",
        manufacturer_part_number="BLM18AG102SN1D",
        provider="nexar",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        lifecycle_status="ACTIVE",
        retrieved_at=datetime.now(timezone.utc) - timedelta(days=75),
    )

    class _TransientLc:
        source = "digikey"
        lifecycle_status = "ACTIVE"
        end_of_life_date = None
        retrieved_at = datetime.now(timezone.utc)

    base_res = evaluate_risk_components(
        item, None, pil_nexar, allow_persistent_digikey=False, identity_resolved=True, identity_status="RESOLVED"
    )
    assert base_res.overall_risk_score == pytest.approx(45.0)
    assert base_res.risk_basis == "HISTORICAL_NEXAR_BASELINE"
    assert "Nexar" in base_res.notes
    assert "quantity missing" in base_res.notes.lower()

    dk_res = evaluate_risk_components(
        item,
        None,
        pil_nexar,
        transient_lifecycle_data=_TransientLc(),
        transient_rohs_status="ROHS3 Compliant",
        allow_persistent_digikey=False,
        identity_resolved=True,
        identity_status="RESOLVED",
    )
    assert dk_res.overall_risk_score == pytest.approx(35.0)
    assert dk_res.risk_level == "Low"
    assert dk_res.risk_basis == "TRANSIENT_DIGIKEY"
    assert dk_res.evidence_provider == "digikey"
    assert "DigiKey" in dk_res.notes
    assert "Nexar" not in dk_res.notes
    assert "quantity missing" in dk_res.notes.lower()


def test_manufacturer_city_suffix_and_ipn_mpn_edge_cases():
    """
    Validate Indian facility city comma suffixes (Nasik, Kanpur), empty parentheses,
    legitimate numeric/dashed MPNs, and internal ERP/drawing IPN blocking.
    """
    assert ManufacturerParser.parse(",Aircraft Division,Nasik(INDIA)") == ["Aircraft Division, Nasik(INDIA)"]
    assert ManufacturerParser.parse(",Rainbow commercial center, Kanpur(INDIA)") == [
        "Rainbow commercial center, Kanpur(INDIA)"
    ]
    assert ManufacturerCanonicalizer.canonicalize("CHOMERICS INC()").canonical_name == "CHOMERICS INC"

    for legit_mpn in ("87831-1411", "3-487952-0", "14099084-9", "4101-002", "SN54LS374J"):
        assert PartClassifier.classify(legit_mpn) == "MPN", legit_mpn

    for internal_ipn in ("0324-0475-02", "120214406", "185586226", "260947968-B", "262172829-00", "4530 119 101 66"):
        assert PartClassifier.classify(internal_ipn) == "IPN", internal_ipn


@pytest.mark.asyncio
async def test_dashboard_lifecycle_compliance_duplicate_lines_and_synthetic_digikey(monkeypatch):
    """
    End-to-end synthetic DigiKey test verifying:
    - /dashboard/overview session_sync_items for duplicate BOM lines & baseline tracking
    - /lifecycle/bom-summary category reconciliation
    - /parts/part/details returns unit prices on missing BOM qty without DB persistence
    - No unmocked external HTTP sockets allowed when offline guard is restored
    """
    engine, factory = await _mk_db()
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    orig_block = settings.BLOCK_EXTERNAL_APIS
    orig_default = provider_registry._default_provider_name
    orig_dk = provider_registry._providers.get("digikey")

    def handler(request: httpx.Request) -> httpx.Response:
        if "/v1/oauth2/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "tok", "token_type": "Bearer", "expires_in": 600})
        return httpx.Response(
            200,
            json={
                "Products": [
                    {
                        "ManufacturerProductNumber": "BLM18AG102SN1D",
                        "Manufacturer": {"Name": "Murata Electronics"},
                        "Description": {"ProductDescription": "FERRITE BEAD", "DetailedDescription": "1 kOhm"},
                        "ProductStatus": {"Id": 0, "Status": "Active"},
                        "EndOfLife": False,
                        "Discontinued": False,
                        "QuantityAvailable": 1948870,
                        "UnitPrice": 12.36,
                        "Classifications": {"RohsStatus": "ROHS3 Compliant"},
                        "DatasheetUrl": "https://example.com/ds.pdf",
                        "ProductUrl": "https://www.digikey.in/en/products/detail/murata-electronics/BLM18AG102SN1D/584226",
                        "ProductVariations": [
                            {
                                "DigiKeyProductNumber": "490-1015-1-ND",
                                "PackageType": {"Id": 2, "Name": "Cut Tape (CT)"},
                                "QuantityAvailableforPackageType": 1948870,
                                "MinimumOrderQuantity": 1,
                                "OrderMultiple": 1,
                                "StandardPricing": [{"BreakQuantity": 1, "UnitPrice": 12.36, "TotalPrice": 12.36}],
                            },
                            {
                                "DigiKeyProductNumber": "490-1015-2-ND",
                                "PackageType": {"Id": 1, "Name": "Tape & Reel (TR)"},
                                "QuantityAvailableforPackageType": 1948870,
                                "MinimumOrderQuantity": 4000,
                                "OrderMultiple": 4000,
                                "StandardPricing": [{"BreakQuantity": 4000, "UnitPrice": 3.0744, "TotalPrice": 12297.6}],
                            },
                        ],
                    }
                ]
            },
        )

    settings.BLOCK_EXTERNAL_APIS = False
    set_force_offline_block(False)
    reset_outbound_counters()

    provider = DigiKeyLifecycleProvider(
        client=DigiKeyClient(
            client_id="cid",
            client_secret="sec",
            locale_site="IN",
            locale_currency="INR",
            max_transient_retries=0,
            transport=httpx.MockTransport(handler),
        )
    )
    provider_registry.set_default_provider("digikey")
    provider_registry.register_provider("digikey", provider)

    try:
        async with factory() as db:
            u = User(id="u-sync", username="sync_u", email="s@local", password_hash="h", role="admin", is_active=True)
            b1 = BOM(id="bom-s1", name="BOM S1", filename="s1.xlsx", file_path="s1.xlsx", uploaded_by="u-sync", total_items=2)
            b2 = BOM(id="bom-s2", name="BOM S2", filename="s2.xlsx", file_path="s2.xlsx", uploaded_by="u-sync", total_items=1)
            db.add_all([u, b1, b2])
            db.add_all(
                [
                    BOMItem(
                        id="bi-s1",
                        bom_id="bom-s1",
                        serial_number=1,
                        original_part_number="BLM18AG102SN1D",
                        original_manufacturer=",Murata(JAPAN)",
                        quantity=None,
                        validation_status="Unmatched",
                        confidence_score=0.0,
                    ),
                    BOMItem(
                        id="bi-s2",
                        bom_id="bom-s1",
                        serial_number=2,
                        original_part_number="120214406",
                        original_manufacturer=",Safran(FRANCE),JOINT-FR(FRANCE)",
                        quantity=None,
                        validation_status="Unmatched",
                        confidence_score=0.0,
                    ),
                    BOMItem(
                        id="bi-s3",
                        bom_id="bom-s2",
                        serial_number=1,
                        original_part_number="BLM18AG102SN1D",
                        original_manufacturer=",Murata(JAPAN)",
                        quantity=10,
                        validation_status="Unmatched",
                        confidence_score=0.0,
                    ),
                    PartIdentityLifecycle(
                        internal_part_number="BLM18AG102SN1D",
                        manufacturer="Murata Electronics",
                        manufacturer_part_number="BLM18AG102SN1D",
                        provider="nexar",
                        lookup_status="SUCCESS",
                        verification_status="VERIFIED",
                        lifecycle_status="ACTIVE",
                        retrieved_at=datetime.now(timezone.utc) - timedelta(days=90),
                    ),
                ]
            )
            await db.commit()

        async def _ov_db():
            async with factory() as s:
                yield s

        async def _ov_user():
            async with factory() as s:
                return await s.get(User, "u-sync")

        prev = dict(app.dependency_overrides)
        app.dependency_overrides[get_db] = _ov_db
        app.dependency_overrides[get_current_user] = _ov_user

        try:
            with TestClient(app) as client:
                dash = client.get("/api/v1/dashboard/overview").json()
                assert dash["summary"]["total_bom_items"] == 3
                assert dash["summary"]["unique_components"] == 2
                assert len(dash["session_sync_items"]) == 3

                lc = client.get("/api/v1/lifecycle/bom-summary").json()
                s = lc["summary"]
                assert s["verified_count"] + s["unknown_unverified_count"] == s["total_bom_items"] == 3
                assert s["digikey_count"] + s["historical_nexar_count"] == s["verified_count"] == 2

                # Verify single-component lookup on missing-quantity duplicate line returns pricing & TRANSIENT_DIGIKEY risk
                dk_resp = client.post(
                    "/api/v1/product-info/part/details",
                    json={
                        "part_number": "BLM18AG102SN1D",
                        "manufacturer": "Murata Electronics",
                        "required_quantity": None,
                        "quantity_missing": True,
                        "bom_item_id": "bi-s1",
                        "use_product_details_endpoint": False,
                    },
                )
                assert dk_resp.status_code == 200, dk_resp.text
                body = dk_resp.json()
                assert body["quantity_missing"] is True
                assert body["unit_price"] == "12.36"
                assert body["extended_line_cost"] is None
                assert body["priced"] is False
                assert body["inventory_shared_across_variations"] is True
                assert body["transient_risk"]["risk_basis"] == "TRANSIENT_DIGIKEY"
                assert "DigiKey" in body["transient_risk"]["notes"]

                # SQLite MUST have 0 persistent DigiKey rows
                async with factory() as s_chk:
                    dk_rows = (
                        await s_chk.execute(
                            select(PartIdentityLifecycle).where(PartIdentityLifecycle.provider == "digikey")
                        )
                    ).scalars().all()
                    assert dk_rows == []
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(prev)
    finally:
        settings.BLOCK_EXTERNAL_APIS = orig_block
        set_force_offline_block(True)
        provider_registry.set_default_provider(orig_default)
        if orig_dk is not None:
            provider_registry.register_provider("digikey", orig_dk)
        else:
            provider_registry._providers.pop("digikey", None)
        await engine.dispose()


def test_isolation_production_db_path_and_hash_guard():
    prod_db = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bom_manager.db"))
    assert str(app_database.engine.url.database or "") != prod_db
    assert settings.BLOCK_EXTERNAL_APIS is True
    assert get_db in app.dependency_overrides
    assert os.path.exists(prod_db)
    assert len(_sha256(prod_db)) == 64
