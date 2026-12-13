"""
Phase 4 — Manufacturer Normalization & Identity Classification Repair Tests.

Strictly offline (`BLOCK_EXTERNAL_APIS=True`), using temporary isolated databases and
synthetic DigiKey responses only. Verifies parser fixes, same-entity deduplication,
distributor separation, acquisition vs same-entity canonicalization, custom PCB/drawing
detection, MIL/industrial MPN preservation, API consistency, and DB/Nexar safety.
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
from app.models.models import (
    BOM,
    BOMItem,
    Manufacturer,
    PartNumberAlias,
    PartNumberMapping,
    User,
)
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from app.services.identity.manufacturer_parser import ManufacturerParser
from app.services.identity.part_classifier import PartClassifier
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.digikey_client import DigiKeyClient, _evaluate_candidate_match, _manufacturers_match
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import MatchClassification
from app.services.lifecycle.outbound_guard import reset_outbound_counters, set_force_offline_block
from app.services.lifecycle.registry import provider_registry
from app.services.risk_engine import evaluate_risk_components


class _NoMapDB:
    async def execute(self, _q):
        class _R:
            def scalar_one_or_none(self):
                return None

        return _R()


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_country_typo_facility_and_division_parsing():
    # 'UAS(UNITED STATES)' attached to DDC as USA country typo (standalone UAS never removed)
    assert ManufacturerParser.parse(",DDC, UAS(UNITED STATES)") == ["DDC, UAS(UNITED STATES)"]
    assert ManufacturerCanonicalizer.canonicalize("DDC, UAS(UNITED STATES)").canonical_name == "DDC"
    assert ManufacturerParser.parse("UAS TECHNOLOGIES") == ["UAS TECHNOLOGIES"]

    # Division + country parenthesized continuations stay attached
    assert ManufacturerParser.parse(
        ",OPTEK(UNITED STATES),MICROPAC INDUSTRIES, INC. (OPTOELECTRONIC PRODUCTS)(UNITED STATES)"
    ) == [
        "OPTEK(UNITED STATES)",
        "MICROPAC INDUSTRIES, INC. (OPTOELECTRONIC PRODUCTS)(UNITED STATES)",
    ]

    # Facility city commas, empty parens, truncated tags, extended country tags
    assert ManufacturerParser.parse(",Aircraft Division,Nasik(INDIA)") == ["Aircraft Division, Nasik(INDIA)"]
    assert ManufacturerParser.parse(",Rainbow commercial center, Kanpur(INDIA)") == [
        "Rainbow commercial center, Kanpur(INDIA)"
    ]
    assert ManufacturerCanonicalizer.canonicalize("CHOMERICS INC()").canonical_name == "CHOMERICS INC"
    assert ManufacturerCanonicalizer.canonicalize("BERGS(NORWAY)").canonical_name == "BERGS"
    assert ManufacturerCanonicalizer.canonicalize("EVOX RIFA(FINLAND)").canonical_name == "EVOX RIFA"
    assert ManufacturerCanonicalizer.canonicalize("BETA TRANSFORMER(MEXICO)").canonical_name == "BETA TRANSFORMER"
    assert ManufacturerCanonicalizer.canonicalize("ELTEK LEDING PCB TECHNOLOGY ISRAEL(ISRAEL)").canonical_name == (
        "ELTEK LEDING PCB TECHNOLOGY ISRAEL"
    )


def test_distributor_separation_and_conservative_non_distributor_guard():
    oems, dists = ManufacturerParser.parse_with_distributors(
        ",Smart electronics Delhi(INDIA),ANALOG DEVICES, USA(UNITED STATES)"
    )
    assert oems == ["ANALOG DEVICES, USA(UNITED STATES)"]
    assert dists == ["Smart electronics Delhi(INDIA)"]

    oems2, dists2 = ManufacturerParser.parse_with_distributors(
        ",RS COMPONENTS(UNITED KINGDOM),NEOHM(JAPAN),TYCO ELECTRONICS(SWITZERLAND),ARROW(UNITED STATES)"
    )
    assert oems2 == ["NEOHM(JAPAN)", "TYCO ELECTRONICS(SWITZERLAND)"]
    assert dists2 == ["RS COMPONENTS(UNITED KINGDOM)", "ARROW(UNITED STATES)"]

    # Distributor-only entry leaves oems empty
    oems_only_dist, dists_only = ManufacturerParser.parse_with_distributors(",ARROW(UNITED STATES)")
    assert oems_only_dist == []
    assert dists_only == ["ARROW(UNITED STATES)"]

    # Unverified organizations / OEMs containing 'Marketing' must NOT be stripped as distributors
    for non_dist in ("CORNELL-DUBILIER MARKETING(INDIA)", "SMART MODULATOR TECHNOLOGY(UNITED STATES)"):
        oems_nd, dists_nd = ManufacturerParser.parse_with_distributors(non_dist)
        assert len(oems_nd) == 1
        assert dists_nd == []


def test_same_entity_canonical_matching_vs_acquisition_non_equivalence():
    # 1. Established same-entity, regional, spelling, and divisional aliases match cleanly
    assert _manufacturers_match("TYCO ELECTRONICS(SWITZERLAND)", "TE Connectivity Passive Product") is True
    assert _manufacturers_match("CTS Corporation (Formarly Tusonix)(UNITED STATES)", "CTS Electronic Components") is True
    assert _manufacturers_match("TDK CORPORATION AMERIKA(UNITED STATES)", "TDK Corporation") is True
    assert _manufacturers_match("ST. MICRO ELECTRONICS(SWITZERLAND)", "STMICROELECTRONICS(SWITZERLAND)") is True
    assert _manufacturers_match("3M, USA(UNITED STATES)", "TROIS M(FRANCE)") is True
    # Co-branded Maxim under ADI retains explicit Maxim identity
    assert _manufacturers_match("MAXIM(UNITED STATES)", "Analog Devices Inc./Maxim Integrated") is True

    # 2. Corporate acquisitions WITHOUT explicit same-entity branding do NOT auto-match
    assert _manufacturers_match("MAXIM(UNITED STATES)", "Analog Devices") is False
    assert _manufacturers_match("MICROSEMI CORP(UNITED STATES)", "Microchip Technology") is False
    assert _manufacturers_match("HARRIS (RCA & GE SEMICONDUCTOR)(UNITED STATES)", "Renesas Electronics Corporation") is False
    assert _manufacturers_match("TUSONIX(UNITED STATES)", "CTS Corporation") is False
    assert _manufacturers_match("Murata Electronics", "Vishay Intertechnology") is False

    # 3. DigiKey _evaluate_candidate_match surfaces acquisition review notice without auto-approving
    cls_acq, reason_acq = _evaluate_candidate_match(
        target_mpn="JANTX1N5811",
        target_manufacturer="MICROSEMI CORP(UNITED STATES)",
        candidate_mpn="JANTX1N5811",
        candidate_manufacturer="Microchip Technology",
    )
    assert cls_acq == MatchClassification.CLOSE_MATCH
    assert "verified alias" in reason_acq.lower()

    # Verified alias explicitly bridges acquisition with product-level approval
    cls_ver, _ = _evaluate_candidate_match(
        target_mpn="JANTX1N5811",
        target_manufacturer="MICROSEMI CORP(UNITED STATES)",
        candidate_mpn="JANTX1N5811",
        candidate_manufacturer="Microchip Technology",
        verified_aliases=[
            {
                "returned_mpn": "JANTX1N5811",
                "returned_manufacturer": "Microchip Technology",
                "verification_status": "VERIFIED",
                "variant_type": "ACQUISITION_ALIAS",
            }
        ],
    )
    assert cls_ver == MatchClassification.VERIFIED_ALIAS


@pytest.mark.asyncio
async def test_resolver_dedup_distributors_and_multi_oem_preservation():
    db = _NoMapDB()

    # Same-entity dedup resolves clean MPN
    res_st = await IdentityResolver.resolve(
        "M29F160FB55N", ",ST. MICRO ELECTRONICS(SWITZERLAND),STMICROELECTRONICS(SWITZERLAND)", db
    )
    assert res_st.resolution_status == "RESOLVED"
    assert res_st.manufacturer_canonical == "STMicroelectronics"
    assert IdentityResolver.can_lookup_lifecycle(res_st) is True

    res_3m = await IdentityResolver.resolve("3M-PART-100", ",3M, USA(UNITED STATES),TROIS M(FRANCE)", db)
    assert res_3m.resolution_status == "RESOLVED"
    assert res_3m.manufacturer_canonical == "3M"

    # Distributor stripped + single real OEM remaining -> RESOLVED
    res_dist = await IdentityResolver.resolve(
        "ADG508ATE", ",Smart electronics Delhi(INDIA),ANALOG DEVICES, USA(UNITED STATES)", db
    )
    assert res_dist.resolution_status == "RESOLVED"
    assert res_dist.manufacturer_canonical == "Analog Devices"
    assert res_dist.parsed_distributors == ["Smart electronics Delhi(INDIA)"]
    assert IdentityResolver.can_lookup_lifecycle(res_dist) is True

    # Typo 'DDC, UAS(UNITED STATES)' -> RESOLVED single OEM
    res_ddc = await IdentityResolver.resolve(
        "BU61688P3-110", ",DDC, UAS(UNITED STATES)", db, raw_description="IC MIL 1553B 64K BC/RT"
    )
    assert res_ddc.resolution_status == "RESOLVED"
    assert res_ddc.manufacturer_canonical == "DDC"

    # Distributor-only IPN -> REQUIRES_MANUFACTURER_REVIEW (never promotes distributor to OEM)
    res_dist_only = await IdentityResolver.resolve("1345-1915-05", ",ARROW(UNITED STATES)", db)
    assert res_dist_only.resolution_status == "REQUIRES_MANUFACTURER_REVIEW"
    assert res_dist_only.manufacturer_canonical is None
    assert res_dist_only.block_reason == "DISTRIBUTOR_ONLY_NO_OEM"
    assert IdentityResolver.can_lookup_lifecycle(res_dist_only) is False

    # Acquisition multi-OEM row -> stays AMBIGUOUS (never auto-collapsed or first-picked)
    res_acq_multi = await IdentityResolver.resolve(
        "JAN 1N4148UR-1",
        ",Smart electronics Delhi(INDIA),MICROSEMI CORP(UNITED STATES),MICROCHIP TECHNOLOGY(UNITED STATES)",
        db,
    )
    assert res_acq_multi.resolution_status == "AMBIGUOUS"
    assert len(res_acq_multi.deduplicated_oems) == 2
    assert res_acq_multi.parsed_distributors == ["Smart electronics Delhi(INDIA)"]
    assert IdentityResolver.can_lookup_lifecycle(res_acq_multi) is False

    # Manufacturer normalization on numeric IPN must NOT resolve missing MPN
    res_ipn_dedup = await IdentityResolver.resolve(
        "185006562", ",3M, USA(UNITED STATES),TROIS M(FRANCE)", db, raw_description="CONNECTOR"
    )
    assert res_ipn_dedup.part_number_type == "IPN"
    assert res_ipn_dedup.resolution_status == "REQUIRES_MPN_MAPPING"
    assert res_ipn_dedup.manufacturer_canonical == "3M"
    assert IdentityResolver.can_lookup_lifecycle(res_ipn_dedup) is False


@pytest.mark.asyncio
async def test_custom_component_classification_and_mil_mpn_preservation():
    db = _NoMapDB()

    # Custom PCBs & HAL aircraft drawings must classify CUSTOM/IPN and remain blocked from DigiKey
    custom_cases = [
        ("SML-1083-12-006/1.00", "MULTI LAYER FLEXI RIGID GLASS EPOXY", ",ELTEK LEDING PCB TECHNOLOGY ISRAEL(ISRAEL)", "CUSTOM"),
        ("SML-1084-12-001/1.00", "GLASS EPOXY MULTILAYER FR4 PCB.", ",MICROPACK LTD.(INDIA)", "CUSTOM"),
        ("5148A-10", "P-CLAMP(LOOM CLAMP)", ",Aircraft Division,Nasik(INDIA)", "CUSTOM"),
        ("723944-B", "TERMINAL PIN", ",HALHYDERABAD(INDIA)", "CUSTOM"),
        ("236418874", "BOARD PRINTED TOOLED FILTER(PCB)", ",TECHCI RHONES ALPES(FRANCE)", "IPN"),
        ("260947968-B", "SEAL COVER battery", ",SUPRAERO(FRANCE)", "IPN"),
        ("262172829-00", "BASEMENT FOR WHEEL", ",BOUE MOULES ET PLASTURGIE(FRANCE)", "IPN"),
    ]
    for pn, desc, mfr, expected_cls in custom_cases:
        cls = PartClassifier.classify(pn, description=desc, manufacturer=mfr)
        assert cls == expected_cls, pn
        is_cust, _ = PartClassifier.assess_custom_component(pn, description=desc, manufacturer=mfr)
        assert is_cust is True, pn
        ident = await IdentityResolver.resolve(pn, mfr, db, raw_description=desc)
        assert IdentityResolver.can_lookup_lifecycle(ident) is False, pn

    # Valid military, industrial, and PCB-mount connector MPNs MUST NOT be blocked by custom rules
    valid_mpns = [
        ("D38999/20WE35PB-CA2", "55-PIN NON-FILTERED WALL MOUNT", ",AMPHENOL(FRANCE)"),
        ("M39003/01-2792", "TANTALUM CAPACITOR AXIAL, 47UF", ",VISHAY SEMICONDUCTORS(FRANCE)"),
        ("JAN 1N4148UR-1", "SWITCHING DIODE, SMD,", ",MICROCHIP TECHNOLOGY(UNITED STATES)"),
        ("87831-1411", "HEADER, 14POS", ",MOLEX INC INTL DIV(UNITED STATES)"),
        ("3-487952-0", "CONNECTOR HEADER", ",TE CONNECTIVITY(UNITED STATES)"),
        ("ADSP-21060CZ-133", "32-BIT SHARC DSP", ",ANALOG DEVICES, USA(UNITED STATES)"),
        ("SN54LS374J", "OCTAL D-TYPE FLIP FLOP", ",TEXAS INSTRUMENTS (NSC)(UNITED STATES)"),
        ("HFJ11-E1G01ERL", "ETH JACK", ",HALO ELECTRONICS(UNITED STATES)"),
        ("8D0C15W35PN", "37-PIN NON-FILTERED PCB MOUNT", ",SOURIAU(FRANCE)"),
        ("M20-9993605", "PCB PIN STRIP HEADER, -55 DEG C", ",HARWIN(UNITED KINGDOM)"),
    ]
    for pn, desc, mfr in valid_mpns:
        assert PartClassifier.classify(pn, description=desc, manufacturer=mfr) == "MPN", pn
        is_cust, _ = PartClassifier.assess_custom_component(pn, description=desc, manufacturer=mfr)
        assert is_cust is False, pn
        ident = await IdentityResolver.resolve(pn, mfr, db, raw_description=desc)
        assert ident.resolution_status == "RESOLVED", pn
        assert IdentityResolver.can_lookup_lifecycle(ident) is True, pn

    # Description clues remain unverified suggestions only
    ident_clue = await IdentityResolver.resolve(
        "185586226", ",TEXAS INSTRUMENTS (NSC)(UNITED STATES)", db, raw_description="INTEGRATED COMPONANT SMT LM2901"
    )
    assert ident_clue.resolution_status == "REQUIRES_MPN_MAPPING"
    assert PartClassifier.extract_mpn_clue("INTEGRATED COMPONANT SMT LM2901") == "LM2901"


@pytest.mark.asyncio
async def test_verified_mappings_nexar_preservation_api_and_zero_digikey_persistence():
    prod_db = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bom_manager.db"))
    prod_hash_before = _sha256(prod_db)

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    orig_block = settings.BLOCK_EXTERNAL_APIS
    orig_default = provider_registry._default_provider_name
    orig_dk = provider_registry._providers.get("digikey")
    settings.BLOCK_EXTERNAL_APIS = True
    set_force_offline_block(True)
    reset_outbound_counters()

    # Synthetic DigiKey transport matching CRG0805F10K (TE Connectivity Passive Product) -> ZERO live network
    def handler(request: httpx.Request) -> httpx.Response:
        if "/v1/oauth2/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "tok", "token_type": "Bearer", "expires_in": 600})
        return httpx.Response(
            200,
            json={
                "Products": [
                    {
                        "ManufacturerProductNumber": "BU61688P3-110",
                        "Manufacturer": {"Name": "DDC"},
                        "Description": {"ProductDescription": "IC MIL 1553B"},
                        "ProductStatus": {"Id": 0, "Status": "Active"},
                        "EndOfLife": False,
                        "Discontinued": False,
                        "QuantityAvailable": 5,
                        "UnitPrice": 100.0,
                        "Classifications": {"RohsStatus": "ROHS3 Compliant"},
                    }
                ]
            },
        )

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
            u = User(id="u-p4", username="p4_adm", email="p4@local", password_hash="h", role="admin", is_active=True)
            m_ti = Manufacturer(id="m-p4-ti", name="Texas Instruments", country_of_origin="USA")
            bom = BOM(id="bom-p4", name="Phase4 Test", filename="p4.xlsx", file_path="p4.xlsx", uploaded_by="u-p4", total_items=4)
            db.add_all([u, m_ti, bom])
            db.add_all([
                BOMItem(
                    id="bi-p4-1",
                    bom_id="bom-p4",
                    serial_number=1,
                    original_part_number="BU61688P3-110",
                    original_manufacturer=",DDC, UAS(UNITED STATES)",
                    original_description="IC MIL 1553B 64K BC/RT",
                    quantity=None,
                    validation_status="Unmatched",
                    confidence_score=0.0,
                ),
                BOMItem(
                    id="bi-p4-2",
                    bom_id="bom-p4",
                    serial_number=2,
                    original_part_number="5148A-10",
                    original_manufacturer=",Aircraft Division,Nasik(INDIA)",
                    original_description="P-CLAMP(LOOM CLAMP)",
                    quantity=None,
                    validation_status="Unmatched",
                    confidence_score=0.0,
                ),
                BOMItem(
                    id="bi-p4-3",
                    bom_id="bom-p4",
                    serial_number=3,
                    original_part_number="1345-1915-05",
                    original_manufacturer=",ARROW(UNITED STATES)",
                    original_description="CAPACITOR",
                    quantity=None,
                    validation_status="Unmatched",
                    confidence_score=0.0,
                ),
                BOMItem(
                    id="bi-p4-4",
                    bom_id="bom-p4",
                    serial_number=4,
                    original_part_number="185000001",
                    original_manufacturer=",TEXAS INSTRUMENTS (NSC)(UNITED STATES)",
                    original_description="NUM MPN MAPPED",
                    quantity=None,
                    validation_status="Unmatched",
                    confidence_score=0.0,
                ),
                PartNumberMapping(
                    id="map-p4-4",
                    internal_part_number="185000001",
                    manufacturer_id="m-p4-ti",
                    manufacturer_part_number="SN74LS00N",
                    mapping_source="ERP_Verified",
                    verification_status="VERIFIED",
                ),
                PartIdentityLifecycle(
                    internal_part_number="SN54LS374J",
                    manufacturer="Texas Instruments",
                    manufacturer_part_number="SN54LS374J",
                    provider="nexar",
                    lookup_status="SUCCESS",
                    verification_status="VERIFIED",
                    lifecycle_status="ACTIVE",
                    retrieved_at=datetime.now(timezone.utc),
                ),
            ])
            await db.commit()

            # Check risk engine offline fallback classifies 5148A-10 & 1345-1915-05 as unresolved cleanly
            item_hal = await db.get(BOMItem, "bi-p4-2")
            r_hal = evaluate_risk_components(item_hal, None, None)
            assert r_hal.identity_status == "REQUIRES_MPN_MAPPING"

        async def _ov_db():
            async with factory() as s:
                yield s

        async def _ov_user():
            async with factory() as s:
                return await s.get(User, "u-p4")

        prev = dict(app.dependency_overrides)
        app.dependency_overrides[get_db] = _ov_db
        app.dependency_overrides[get_current_user] = _ov_user
        try:
            with TestClient(app) as client:
                id_sum = client.get("/api/v1/identity-resolution/summary").json()
                assert id_sum["total_rows"] == 4
                assert id_sum["resolved"] == 2  # BU61688P3-110 + verified numeric mapping 185000001
                assert id_sum["total_custom"] == 1
                assert id_sum["requires_mpn_mapping"] == 1  # 5148A-10 CUSTOM blocked
                assert id_sum["requires_manufacturer_review"] == 1  # 1345-1915-05 ARROW distributor-only

                items_api = client.get("/api/v1/bom/bom-p4/items").json()
                by_pn = {r["original_part_number"]: r for r in items_api}
                assert by_pn["5148A-10"]["part_classification"] == "CUSTOM"
                assert by_pn["5148A-10"]["identity_lookup_allowed"] is False
                assert by_pn["1345-1915-05"]["parsed_manufacturers"] == []
                assert by_pn["1345-1915-05"]["parsed_distributors"] == ["ARROW(UNITED STATES)"]
                assert by_pn["BU61688P3-110"]["canonical_manufacturer"] == "DDC"

                # Custom item 5148A-10 blocked by gatekeeper on /part/details
                blocked = client.post(
                    "/api/v1/product-info/part/details",
                    json={
                        "part_number": "5148A-10",
                        "manufacturer": "Aircraft Division,Nasik(INDIA)",
                        "bom_item_id": "bi-p4-2",
                        "quantity_missing": True,
                        "use_product_details_endpoint": False,
                    },
                )
                assert blocked.status_code == 403

                # Resolved BU61688P3-110 uses synthetic DigiKey without persisting
                settings.BLOCK_EXTERNAL_APIS = False
                set_force_offline_block(False)
                ok_dk = client.post(
                    "/api/v1/product-info/part/details",
                    json={
                        "part_number": "BU61688P3-110",
                        "manufacturer": ",DDC, UAS(UNITED STATES)",
                        "bom_item_id": "bi-p4-1",
                        "quantity_missing": True,
                        "use_product_details_endpoint": False,
                    },
                )
                assert ok_dk.status_code == 200, ok_dk.text

                async with factory() as s_chk:
                    dk_rows = (
                        await s_chk.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.provider == "digikey"))
                    ).scalars().all()
                    assert dk_rows == []
                    nexar_rows = (
                        await s_chk.execute(select(PartIdentityLifecycle).where(PartIdentityLifecycle.provider == "nexar"))
                    ).scalars().all()
                    assert len(nexar_rows) == 1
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

    assert _sha256(prod_db) == prod_hash_before
