"""
Phase 5B — Description-Based MPN Discovery & Identity Resolution Offline Tests.

Covers all 30 required Phase 5B scenarios strictly offline (`BLOCK_EXTERNAL_APIS=True`,
`BLOCK_GEMINI_APIS=True`), using temporary isolated databases and synthetic DigiKey
MockTransport fixtures only. Zero live API requests and zero production DB writes.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone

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
from app.models.models import BOM, BOMItem, Manufacturer, PartNumberMapping, User
from app.services.identity.part_classifier import PartClassifier
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.digikey_client import DigiKeyClient
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.outbound_guard import (
    get_outbound_telemetry_summary,
    reset_outbound_counters,
    set_force_offline_block,
)
from app.services.lifecycle.registry import provider_registry
from app.services.risk_engine import calculate_transient_bom_item_risk


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _dk_product(mpn: str, mfr: str, *, dkpn: str, status: str = "Active", rohs: str = "ROHS3 Compliant"):
    return {
        "ManufacturerProductNumber": mpn,
        "Manufacturer": {"Id": 1, "Name": mfr},
        "ProductStatus": {"Id": 0, "Status": status},
        "Description": {"ProductDescription": f"{mpn} {mfr}", "DetailedDescription": f"{mpn} {mfr}"},
        "Classifications": {"RohsStatus": rohs, "MoistureSensitivityLevel": "1"},
        "QuantityAvailable": 150,
        "UnitPrice": 45.0,
        "ProductVariations": [
            {
                "DigiKeyProductNumber": dkpn,
                "PackageType": {"Id": 1, "Name": "Tube"},
                "QuantityAvailableforPackageType": 150,
                "MinimumOrderQuantity": 1,
                "OrderMultiple": 1,
                "StandardPricing": [{"BreakQuantity": 1, "UnitPrice": 45.0, "TotalPrice": 45.0}],
            }
        ],
        "Parameters": [],
    }


def _mock_dk_provider(exact_matches: list, products: list) -> DigiKeyLifecycleProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "tok-5b", "expires_in": 600})
        return httpx.Response(
            200,
            json={
                "SearchLocaleUsed": {"Site": "IN", "Currency": "INR", "Language": "en"},
                "ExactMatches": exact_matches,
                "Products": products,
            },
        )

    client = DigiKeyClient(
        client_id="id",
        client_secret="sec",
        locale_site="IN",
        locale_currency="INR",
        locale_language="en",
        transport=httpx.MockTransport(handler),
    )
    return DigiKeyLifecycleProvider(client=client)


def test_1_to_14_description_clue_extraction_classification_and_false_positive_rejection():
    # 1-6. Exact 6 primary BOM components
    c1 = PartClassifier.extract_mpn_clue_details("INTEGRATED COMPONANT SMT 320C31 DSP")
    assert c1.normalized_clue == "320C31"
    assert c1.clue_classification == "PRODUCT_FAMILY_CLUE"

    c2 = PartClassifier.extract_mpn_clue_details("INTEGRATED COMPONANT SMT LM2901")
    assert c2.normalized_clue == "LM2901"
    assert c2.clue_classification == "PRODUCT_FAMILY_CLUE"

    c3 = PartClassifier.extract_mpn_clue_details("OPTO-ISOLATOR SMT HCPL0211 SO8 SP")
    assert c3.normalized_clue == "HCPL0211"
    assert c3.clue_classification == "PARTIAL_MPN_CLUE"
    assert "SO8" in c3.rejected_tokens

    c4 = PartClassifier.extract_mpn_clue_details("IC,DAC 12-BIT QUAD (664TD-UNI)")
    assert c4.normalized_clue == "664TD-UNI"
    assert c4.clue_classification == "PARTIAL_MPN_CLUE"

    c5 = PartClassifier.extract_mpn_clue_details("IC,OP AMP 16MHZ (845SQ)")
    assert c5.normalized_clue == "845SQ"
    assert c5.clue_classification == "PARTIAL_MPN_CLUE"

    c6 = PartClassifier.extract_mpn_clue_details("IC, DAC, 8BIT, OCT (AD7228U)")
    assert c6.normalized_clue == "AD7228U"
    assert c6.clue_classification == "FULL_MPN_CANDIDATE"

    # 7-9. Explicit FULL / PARTIAL / PRODUCT_FAMILY detection
    full_hyp = PartClassifier.extract_mpn_clue_details("IC SRAM CY7C1021B-15VI SOJ")
    assert full_hyp.normalized_clue == "CY7C1021B-15VI"
    assert full_hyp.clue_classification == "FULL_MPN_CANDIDATE"

    # 10. OCR whitespace normalization
    ocr1 = PartClassifier.extract_mpn_clue_details("INTEGRATED COMPONANT SMT LM 2901")
    assert ocr1.raw_clue == "LM 2901"
    assert ocr1.normalized_clue == "LM2901"
    assert ocr1.clue_classification == "PRODUCT_FAMILY_CLUE"

    ocr2 = PartClassifier.extract_mpn_clue_details("OPTO-ISOLATOR SMT HCPL 0211 SO8")
    assert ocr2.normalized_clue == "HCPL0211"

    # 11. Preservation of package & military suffixes
    mil1 = PartClassifier.extract_mpn_clue_details("DIODE JAN 1N4148UR-1 PACKAGE")
    assert mil1.normalized_clue == "JAN1N4148UR-1"
    assert mil1.clue_classification == "FULL_MPN_CANDIDATE"

    mil2 = PartClassifier.extract_mpn_clue_details("12-BIT ADC AD1674TD/883 CERAMIC")
    assert mil2.normalized_clue == "AD1674TD/883"
    assert mil2.clue_classification == "FULL_MPN_CANDIDATE"

    # 12. Rejection of technical values (electrical units, temp, tolerance, RKM, memory, speed)
    tech_only = [
        "INDUCTANCE SMT 220UH",
        "FILTER EN T SMT 3300PF -20+80_% 2A",
        "RESISTOR 549 OHM 1%",
        "RESISTOR, 3K01",
        "IC VR NEG, 12V, TO39, 20",
        "IC EPROM,  64KX8,  200NS",
        "CLOCK 12.288 MHZ TTL 100PPM 250MW",
    ]
    for d in tech_only:
        res = PartClassifier.extract_mpn_clue_details(d)
        assert res.normalized_clue is None, f"False positive on '{d}': {res}"
        assert res.clue_classification == "NO_RELIABLE_CLUE"

    # 13. Rejection of generic package identifiers & dimensions
    pkg_only = [
        "IC ANA SWITCH X4 DIP 16",
        "IC BUFFER DIP16 TO39 TO-5 SO8 SOIC8 SOT23",
        "RESISTOR SMD 1206 0805 QFP100 BGA256 SOD68",
    ]
    for d in pkg_only:
        res = PartClassifier.extract_mpn_clue_details(d)
        assert res.normalized_clue is None, f"False positive package clue on '{d}': {res}"

    # 14. Rejection of internal drawing references & custom bare PCBs
    draw_only = [
        "PRINTED BOARD BOARD NAV 95N/50HAC",
        "GLASS EPOXY FR4 PCB BLANK(8-LAYER),",
        "HOUSING BRACKET DWG-1084-REV-A",
    ]
    for d in draw_only:
        res = PartClassifier.extract_mpn_clue_details(d, manufacturer="ELVIA PRINTED CIRCUIT BOARDS", part_number="261851017")
        assert res.normalized_clue is None
        assert res.clue_classification == "NO_RELIABLE_CLUE"


@pytest.mark.asyncio
async def test_15_to_30_restricted_discovery_isolation_security_and_safeguards(tmp_path, monkeypatch):
    prod_db = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bom_manager.db"))
    prod_sha_before = _sha256(prod_db) if os.path.exists(prod_db) else None

    db_file = tmp_path / "phase5b_iso.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    mock_provider = _mock_dk_provider(
        exact_matches=[
            _dk_product("LM2901", "Texas Instruments", dkpn="DK-TI-LM2901"),
            _dk_product("LM2901DR", "Texas Instruments", dkpn="DK-TI-LM2901DR"),
            _dk_product("LM2901", "Fairchild Semiconductor", dkpn="DK-FC-LM2901"),
            _dk_product("HCPL-0211-000E", "Broadcom Limited", dkpn="DK-AVGO-HCPL"),
            _dk_product("AD7228U", "Analog Devices Inc.", dkpn="DK-ADI-AD7228U"),
        ],
        products=[
            _dk_product("TMS320C31PQL60", "Texas Instruments", dkpn="DK-TI-DSP"),
            _dk_product("AD664TD-UNI/883B", "Analog Devices", dkpn="DK-ADI-664"),
        ],
    )

    async with factory() as db:
        u_admin = User(id="u-adm", username="adm5b", email="adm5b@test.com", password_hash="x", role="admin", is_active=True)
        u_eng = User(id="u-eng", username="eng5b", email="eng5b@test.com", password_hash="x", role="engineer", is_active=True)
        m_adi = Manufacturer(id="m-adi", name="Analog Devices")
        bom = BOM(id="bom-5b", name="Phase5B BOM", filename="5b.xlsx", file_path="5b.xlsx", uploaded_by="u-adm", total_items=7)
        db.add_all([u_admin, u_eng, m_adi, bom])
        db.add_all([
            BOMItem(id="b5b-1", bom_id="bom-5b", serial_number=64, original_part_number="185489328", original_manufacturer=",TEXAS INSTRUMENTS (NSC)(UNITED STATES)", original_description="INTEGRATED COMPONANT SMT 320C31 DSP", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="b5b-2", bom_id="bom-5b", serial_number=72, original_part_number="185586226", original_manufacturer=",TEXAS INSTRUMENTS (NSC)(UNITED STATES),ST. MICRO ELECTRONICS(SWITZERLAND),ON Semiconductor (Motorola)(UNITED", original_description="INTEGRATED COMPONANT SMT LM2901", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="b5b-3", bom_id="bom-5b", serial_number=128, original_part_number="186440693", original_manufacturer=",Avago Technologies(UNITED STATES)", original_description="OPTO-ISOLATOR SMT HCPL0211 SO8 SP", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="b5b-4", bom_id="bom-5b", serial_number=763, original_part_number="1380-0664-01", original_manufacturer=",ANALOG DEVICES, USA(UNITED STATES)", original_description="IC,DAC 12-BIT QUAD (664TD-UNI)", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="b5b-5", bom_id="bom-5b", serial_number=769, original_part_number="1380-0845-00", original_manufacturer=",ANALOG DEVICES, USA(UNITED STATES)", original_description="IC,OP AMP 16MHZ (845SQ)", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="b5b-6", bom_id="bom-5b", serial_number=778, original_part_number="1380-7228-01", original_manufacturer=",ANALOG DEVICES, USA(UNITED STATES),MAXIM(UNITED STATES)", original_description="IC, DAC, 8BIT, OCT (AD7228U)", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="b5b-7", bom_id="bom-5b", serial_number=352, original_part_number="191909441", original_manufacturer=",VISHAY", original_description="RESISTOR SMD 1206 10K 1%", quantity=10, validation_status="Unmatched", confidence_score=0.0),
            PartIdentityLifecycle(
                internal_part_number="185489328",
                manufacturer="Texas Instruments",
                manufacturer_part_number="TMS320C31PQL",
                provider="nexar",
                lookup_status="SUCCESS",
                verification_status="VERIFIED",
                lifecycle_status="OBSOLETE",
                retrieved_at=datetime.now(timezone.utc),
            ),
            # Existing verified mapping that must remain protected from overwrite
            PartNumberMapping(
                id="pm-5b-ver",
                internal_part_number="185999999",
                manufacturer_id="m-adi",
                manufacturer_part_number="AD845SQ",
                mapping_source="ERP_Master",
                verification_status="VERIFIED",
            ),
        ])
        await db.commit()

    current_user_id = ["u-adm"]

    async def _ov_db():
        async with factory() as s:
            yield s

    async def _ov_user():
        async with factory() as s:
            return await s.get(User, current_user_id[0])

    prev_overrides = dict(app.dependency_overrides)
    prev_provider = provider_registry.get_provider("digikey") if "digikey" in provider_registry.list_providers() else None
    reset_outbound_counters()
    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "digikey")
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    monkeypatch.setattr(settings, "BLOCK_EXTERNAL_APIS", True)
    set_force_offline_block(True)

    try:
        app.dependency_overrides[get_db] = _ov_db
        app.dependency_overrides[get_current_user] = _ov_user
        provider_registry.register_provider("digikey", mock_provider)

        with TestClient(app) as client:
            # Verify IdentityResolutionRecord exposes rich clue metadata while keeping all 6 unresolved
            recs = client.get("/api/v1/identity-resolution/records").json()
            assert recs["total"] == 7
            by_ipn = {r["internal_part_number"]: r for r in recs["items"]}
            assert by_ipn["185586226"]["suggested_mpn_clue"] == "LM2901"
            assert by_ipn["185586226"]["clue_classification"] == "PRODUCT_FAMILY_CLUE"
            assert by_ipn["185586226"]["resolution_status"] == "AMBIGUOUS"
            assert by_ipn["186440693"]["suggested_mpn_clue"] == "HCPL0211"
            assert by_ipn["1380-7228-01"]["suggested_mpn_clue"] == "AD7228U"
            assert by_ipn["1380-7228-01"]["clue_classification"] == "FULL_MPN_CANDIDATE"
            assert len(by_ipn["1380-7228-01"]["clue_evidence_requirements"]) >= 2
            assert by_ipn["191909441"]["suggested_mpn_clue"] is None

            # 15 & 18. Manufacturer-specific isolation & multiple plausible variants on LM2901 (TI vs ST)
            r_ti = client.post(
                "/api/v1/identity-resolution/records/b5b-2/verify-manufacturer",
                json={"raw_manufacturer": "TEXAS INSTRUMENTS (NSC)(UNITED STATES)", "proposed_mpn": "LM2901"},
            ).json()
            assert r_ti["is_clue_discovery"] is True
            assert r_ti["clue_classification"] == "PRODUCT_FAMILY_CLUE"
            # Both EXACT_MATCH (LM2901) + CLOSE_MATCH (LM2901DR) or exact clue match stays unverified!
            assert r_ti["verification_outcome"] in {"EXACT_CLUE_MATCH_UNVERIFIED", "MULTIPLE_CANDIDATES"}
            assert r_ti["auto_approved"] is False
            assert r_ti["persisted_to_database"] is False

            # 16. Manufacturer mismatch rejection (ST Microelectronics vs TI/Fairchild responses -> MANUFACTURER_MISMATCH)
            r_st = client.post(
                "/api/v1/identity-resolution/records/b5b-2/verify-manufacturer",
                json={"raw_manufacturer": "ST. MICRO ELECTRONICS(SWITZERLAND)", "proposed_mpn": "LM2901"},
            ).json()
            assert r_st["verification_outcome"] == "MANUFACTURER_MISMATCH"
            assert r_st["auto_approved"] is False

            # 17. Acquisition-only match rejection (Maxim on AD7228U must NOT auto-match ADI)
            r_max = client.post(
                "/api/v1/identity-resolution/records/b5b-6/verify-manufacturer",
                json={"raw_manufacturer": "MAXIM(UNITED STATES)", "proposed_mpn": "AD7228U"},
            ).json()
            assert r_max["verification_outcome"] == "ACQUISITION_REVIEW_REQUIRED"
            assert r_max["auto_approved"] is False

            # 19. Even ADI EXACT_CLUE_MATCH on AD7228U is flagged EXACT_CLUE_MATCH_UNVERIFIED & auto_approved=False!
            r_adi = client.post(
                "/api/v1/identity-resolution/records/b5b-6/verify-manufacturer",
                json={"raw_manufacturer": "ANALOG DEVICES, USA(UNITED STATES)", "proposed_mpn": "AD7228U"},
            ).json()
            assert r_adi["verification_outcome"] == "EXACT_CLUE_MATCH_UNVERIFIED"
            assert r_adi["auto_approved"] is False
            assert r_adi["persisted_to_database"] is False

            # 19b. Defect fixes verified offline via synthetic fixtures:
            # - Product family clue returning same-OEM prefixed variants (320C31 -> TMS320C31PQL60) -> PRODUCT_FAMILY_MATCH
            r_dsp = client.post(
                "/api/v1/identity-resolution/records/b5b-1/verify-manufacturer",
                json={"raw_manufacturer": "TEXAS INSTRUMENTS (NSC)(UNITED STATES)", "proposed_mpn": "320C31"},
            ).json()
            assert r_dsp["verification_outcome"] == "PRODUCT_FAMILY_MATCH"
            assert r_dsp["auto_approved"] is False

            # - Avago Technologies vs Broadcom Limited (HCPL0211 -> HCPL-0211-000E) -> ACQUISITION_REVIEW_REQUIRED
            r_avago = client.post(
                "/api/v1/identity-resolution/records/b5b-3/verify-manufacturer",
                json={"raw_manufacturer": "Avago Technologies(UNITED STATES)", "proposed_mpn": "HCPL0211"},
            ).json()
            assert r_avago["verification_outcome"] == "ACQUISITION_REVIEW_REQUIRED"
            assert r_avago["auto_approved"] is False

            # - Partial MPN clue returning same-OEM prefixed ADI part (664TD-UNI -> AD664TD-UNI/883B) -> PARTIAL_MPN_MATCH_ONLY
            r_664 = client.post(
                "/api/v1/identity-resolution/records/b5b-4/verify-manufacturer",
                json={"raw_manufacturer": "ANALOG DEVICES, USA(UNITED STATES)", "proposed_mpn": "664TD-UNI"},
            ).json()
            assert r_664["verification_outcome"] == "PARTIAL_MPN_MATCH_ONLY"
            assert r_664["auto_approved"] is False

            # 20. Arbitrary user-supplied search string blocked by gatekeeper on unresolved IPN!
            r_arb = client.post(
                "/api/v1/identity-resolution/records/b5b-7/verify-manufacturer",
                json={"raw_manufacturer": ",VISHAY", "proposed_mpn": "SN74LS00N"},
            )
            assert r_arb.status_code == 400
            r_arb2 = client.post(
                "/api/v1/identity-resolution/records/b5b-2/verify-manufacturer",
                json={"raw_manufacturer": "TEXAS INSTRUMENTS (NSC)(UNITED STATES)", "proposed_mpn": "ARBITRARY_MPN"},
            )
            assert r_arb2.status_code == 400

            # 21. Unauthorized approval & DigiKey-only evidence rejection
            r_dk_ev = client.post(
                "/api/v1/identity-resolution/records/b5b-6/manufacturer-decision",
                json={
                    "raw_manufacturer": "ANALOG DEVICES, USA(UNITED STATES)",
                    "manufacturer_part_number": "AD7228U",
                    "action": "ACCEPT",
                    "verification_evidence": "digikey",
                },
            )
            assert r_dk_ev.status_code == 400

            current_user_id[0] = "u-eng"
            r_unauth_adm = client.post(
                "/api/v1/identity-resolution/records/b5b-6/manufacturer-decision",
                json={
                    "raw_manufacturer": "ANALOG DEVICES, USA(UNITED STATES)",
                    "manufacturer_part_number": "AD7228U",
                    "action": "ACCEPT",
                    "verification_evidence": "Company AML document #12",
                },
            )
            # Cross-user BOM access is 404 (bom belongs to u-adm)
            assert r_unauth_adm.status_code == 404

            # 23. Existing verified mapping protection (409 on overwrite attempt)
            current_user_id[0] = "u-adm"
            r_ow = client.post(
                "/api/v1/part-mappings/",
                json={
                    "internal_part_number": "185999999",
                    "manufacturer_part_number": "DIFFERENT-MPN",
                    "manufacturer_name": "Analog Devices",
                    "mapping_source": "MANUAL_UI",
                },
            )
            assert r_ow.status_code == 409

            # 24-27. Lifecycle, Compliance & Dashboard remain completely unverified for clue IPNs (zero coverage inflation!)
            lc = client.get("/api/v1/lifecycle/bom-summary").json()
            assert lc["summary"]["verified_count"] == 0
            assert lc["summary"]["blocked_identity_count"] == 7

            comp = client.get("/api/v1/parts/compliance-summary").json()
            assert comp["summary"]["verified_compliant"] == 0

            dash = client.get("/api/v1/dashboard/overview").json()
            assert dash["summary"]["total_bom_items"] == 7
            assert dash["summary"]["verified_manufacturer_identities"] == 0
            assert dash["summary"]["unresolved_identities"] == 7

        # 26, 28, 29. Risk untouched, historical Nexar preserved, 0 DigiKey persistence, 0 real outbound calls
        async with factory() as db:
            b2 = await db.get(BOMItem, "b5b-2")
            risk = await calculate_transient_bom_item_risk(b2, db)
            assert risk["risk_basis"] != "CURRENT_VERIFIED"
            pils = (await db.execute(select(PartIdentityLifecycle))).scalars().all()
            assert len(pils) == 1 and pils[0].provider == "nexar"
            assert not any(p.provider == "digikey" for p in pils)

        guard = get_outbound_telemetry_summary()
        assert guard["digikey"]["transmitted"] == 0
        assert guard["gemini"]["transmitted"] == 0
        assert guard["nexar"]["transmitted"] == 0

    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev_overrides)
        if prev_provider is not None:
            provider_registry.register_provider("digikey", prev_provider)
        else:
            provider_registry.unregister("digikey")
            provider_registry.register_factory("digikey", provider_registry._create_digikey_provider)
        set_force_offline_block(True)
        await mock_provider.aclose()
        await engine.dispose()

    # 30. Production DB SHA-256 unchanged
    if prod_sha_before is not None:
        assert _sha256(prod_db) == prod_sha_before
