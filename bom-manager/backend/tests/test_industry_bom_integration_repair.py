"""
End-to-End Integration & Regression Tests for Critical Integration Repair.

100% offline (`BLOCK_EXTERNAL_APIS=True`, zero live DigiKey/Gemini/Nexar calls).
Verifies repaired behavior across Dashboard, BOM Results, Identity Resolution,
Manual MPN Mapping & Admin Verification, Lifecycle & EOL, Compliance Evidence,
Risk Assessment separation, Parts BOM Search, Replacements, Reports, and Alerts.
"""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import openpyxl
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
    ComplianceInfo,
    LifecycleInfo,
    Manufacturer,
    Part,
    PartManufacturer,
    PartSupplier,
    Supplier,
    User,
)
from app.services.alert_engine import AlertEngine
from app.services.lifecycle.outbound_guard import reset_outbound_counters, set_force_offline_block
from app.services.replacement_engine import find_replacement_candidates
from app.services.risk_engine import calculate_bom_item_risk


async def _mk_mem_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


@pytest.mark.asyncio
async def test_full_repaired_workflow_and_positive_synthetic_separation(tmp_path):
    engine, factory = await _mk_mem_db()
    orig_upload = settings.UPLOAD_DIR
    orig_block = settings.BLOCK_EXTERNAL_APIS
    settings.UPLOAD_DIR = str(tmp_path)
    settings.BLOCK_EXTERNAL_APIS = True
    set_force_offline_block(True)
    reset_outbound_counters()

    try:
        async with factory() as db:
            admin = User(id="u-adm", username="adm_rep", email="adm@rep.local", password_hash="h", role="admin", is_active=True)
            eng = User(id="u-eng", username="eng_rep", email="eng@rep.local", password_hash="h", role="engineer", is_active=True)
            mfr_ti = Manufacturer(id="m-ti", name="Texas Instruments", country_of_origin="USA")
            sup_dk = Supplier(id="s-dk", name="DigiKey", is_authorized=True)

            # Part 1: Catalog part matching an UNRESOLVED IPN with evidenceless default compliance & unresolved lifecycle
            p_unver = Part(id="p-ipn-1", part_number="120214406", description="SEAL RING", category="Hardware")
            p_unver.lifecycle_info = LifecycleInfo(id="lc-unv", part_id="p-ipn-1", provider="unresolved", lifecycle_status=None)
            p_unver.compliance_info = ComplianceInfo(id="cp-unv", part_id="p-ipn-1", rohs_status="Compliant")  # NO directive/link/notes/date

            # Part 2: Positive synthetic fixture with genuine verified compliance + approved supplier + verified historical Nexar ACTIVE
            p_pos = Part(id="p-pos-1", part_number="LM358P", description="SYNTHETIC POS OPAMP", category="IC", package_type="DIP-8")
            p_pos.lifecycle_info = LifecycleInfo(
                id="lc-pos", part_id="p-pos-1", provider="nexar", lifecycle_status="ACTIVE",
                eol_date=datetime.now(timezone.utc).date() + timedelta(days=90),
            )
            p_pos.compliance_info = ComplianceInfo(
                id="cp-pos", part_id="p-pos-1", rohs_status="Compliant",
                rohs_directive_ref="RoHS 3 (2015/863)",
                certificate_link="https://www.ti.com/lit/rohs/lm358p.pdf",
                notes="Verified synthetic fixture",
                updated_at=datetime.now(timezone.utc),
            )

            # Part 3: Obsolete replacement test candidate
            p_obs = Part(id="p-obs-1", part_number="OBS-IC-1", description="SYNTHETIC OBS OPAMP", category="IC", package_type="DIP-8")
            p_obs.lifecycle_info = LifecycleInfo(id="lc-obs", part_id="p-obs-1", provider="nexar", lifecycle_status="OBSOLETE")
            p_obs.compliance_info = ComplianceInfo(id="cp-obs", part_id="p-obs-1", rohs_status="Non-Compliant", rohs_directive_ref="RoHS 2")

            db.add_all([
                admin, eng, mfr_ti, sup_dk, p_unver, p_pos, p_obs,
                PartManufacturer(id="pm-pos", part_id="p-pos-1", manufacturer_id="m-ti", manufacturer_part_number="LM358P"),
                PartSupplier(id="ps-pos", part_id="p-pos-1", supplier_id="s-dk", supplier_part_number="296-LM358P-ND", is_approved=True),
                PartIdentityLifecycle(
                    internal_part_number="LM358P",
                    manufacturer="Texas Instruments",
                    manufacturer_part_number="LM358P",
                    provider="nexar",
                    lookup_status="SUCCESS",
                    verification_status="VERIFIED",
                    match_type="EXACT_MATCH",
                    lifecycle_status="ACTIVE",
                    retrieved_at=datetime.now(timezone.utc) - timedelta(days=120),
                ),
            ])
            await db.commit()

            # Verify replacement engine is null-safe on p_unver & finds p_pos (NOT p_unver) for p_obs
            reps = await find_replacement_candidates("p-obs-1", db)
            assert len(reps) == 1
            assert reps[0]["replacement_part_number"] == "LM358P"

        # TestClient setup scoped to admin initially
        active_user = {"id": "u-adm"}

        async def _ov_db():
            async with factory() as s:
                yield s

        async def _ov_user():
            async with factory() as s:
                return await s.get(User, active_user["id"])

        prev_db = app.dependency_overrides.get(get_db)
        prev_user = app.dependency_overrides.get(get_current_user)
        app.dependency_overrides[get_db] = _ov_db
        app.dependency_overrides[get_current_user] = _ov_user

        try:
            with TestClient(app) as client:
                # 1. Upload realistic mixed BOM (no Qty col; 1 multi-mfr IPN matching catalog p_unver, 1 single-mfr IPN, 1 verified MPN matching p_pos, 1 unmatched IPN)
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.append(["Annexure-A1", None, None, None])
                ws.append(["Sl. No.", "Part Number", "Description", "Manufacturer"])
                ws.append([1, 120214406, "SEAL RING", ",Safran Electronics & Defense (SAGEM)(FRANCE),JOINT-FR(FRANCE)"])
                ws.append([2, 185489328, "INTEGRATED COMPONANT SMT 320C31 DSP", ",TEXAS INSTRUMENTS (NSC)(UNITED STATES)"])
                ws.append([3, "LM358P", "SYNTHETIC POS OPAMP", "Texas Instruments"])
                ws.append([4, 999888777, "RESISTOR", ",YAGEO CORP(TAIWAN)"])
                buf = io.BytesIO()
                wb.save(buf)

                up = client.post(
                    "/api/v1/bom/upload",
                    files={"file": ("mixed_repair.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                )
                assert up.status_code == 201, up.text
                bom_id = up.json()["id"]

                proc = client.post(f"/api/v1/bom/{bom_id}/process")
                assert proc.status_code == 200
                assert proc.json()["matched_items"] == 2
                assert proc.json()["unmatched_items"] == 2

                # 2. Verify BOM Results enrichment & risk separation
                items = client.get(f"/api/v1/bom/{bom_id}/items").json()
                assert len(items) == 4
                by_pn = {i["original_part_number"]: i for i in items}

                assert by_pn["120214406"]["quantity"] is None
                assert by_pn["120214406"]["original_description"] == "SEAL RING"
                assert len(by_pn["120214406"]["parsed_manufacturers"]) == 2
                assert by_pn["120214406"]["identity_resolution_status"] == "AMBIGUOUS"
                # 120214406 matched catalog (100% match) yet unresolved identity & evidenceless compliance -> 57.5 Medium (NOT 37.5 Low!)
                assert by_pn["120214406"]["risk_score"] == pytest.approx(57.5)
                assert by_pn["120214406"]["risk_level"] == "Medium"

                # LM358P has verified historical Nexar ACTIVE + verified RoHS + approved DigiKey supplier -> 0.0 Low
                assert by_pn["LM358P"]["identity_resolution_status"] == "RESOLVED"
                assert by_pn["LM358P"]["risk_score"] == pytest.approx(0.0)
                assert by_pn["LM358P"]["risk_basis"] == "HISTORICAL_NEXAR_BASELINE"

                r_det = client.get(f"/api/v1/risk/bom-item/{by_pn['120214406']['id']}").json()
                assert r_det["catalog_confidence"] == 100.0
                assert r_det["identity_status"] == "AMBIGUOUS"
                assert r_det["compliance_evidence_status"] == "UNVERIFIED_DEFAULT"
                assert "match_identity" in r_det["risk_contributions"]

                # 3. Verify Dashboard distinguishes BOM items, catalog matches, identities, lifecycle, compliance
                dash = client.get("/api/v1/dashboard/overview").json()
                s = dash["summary"]
                assert s["total_bom_items"] == 4
                assert s["total_components"] == 4
                assert s["unique_components"] == 4
                assert s["catalog_matches"] == 2
                assert s["unmatched_components"] == 2
                assert s["verified_manufacturer_identities"] == 1
                assert s["unresolved_identities"] == 3
                assert s["verified_lifecycle_coverage"] == 1
                assert dash["compliance_overview"]["compliant"] == 1  # LM358P only
                assert dash["compliance_overview"]["unknown"] == 3  # 120214406 evidenceless default + 2 unmatched

                # 4. Verify Identity Resolution returns ALL 4 BOM records + DRAFT -> Admin Verify workflow works!
                id_sum = client.get("/api/v1/identity-resolution/summary").json()
                assert id_sum["total_rows"] == 4
                assert id_sum["ambiguous"] == 1
                assert id_sum["requires_mpn_mapping"] == 2
                assert id_sum["resolved"] == 1

                id_recs = client.get("/api/v1/identity-resolution/records").json()["items"]
                assert len(id_recs) == 4
                rec_320 = next(r for r in id_recs if r["internal_part_number"] == "185489328")
                assert rec_320["description"] == "INTEGRATED COMPONANT SMT 320C31 DSP"

                # Engineer submits DRAFT mapping (with manufacturer_name + evidence notes, no manufacturer_id needed)
                active_user["id"] = "u-eng"
                draft = client.post(
                    "/api/v1/part-mappings/",
                    json={
                        "internal_part_number": "185489328",
                        "manufacturer_name": "TEXAS INSTRUMENTS (NSC)(UNITED STATES)",
                        "manufacturer_part_number": "TMS320C31PQL60",
                        "mapping_source": "MANUAL_UI",
                        "notes": "Verified from TI DSP datasheet",
                    },
                )
                assert draft.status_code == 201, draft.text
                m_id = draft.json()["id"]
                assert draft.json()["verification_status"] == "DRAFT"
                assert draft.json()["manufacturer_id"] is not None

                # Engineer cannot self-verify
                assert client.post(f"/api/v1/part-mappings/{m_id}/verify", json={"verification_status": "VERIFIED"}).status_code == 403

                # Admin verifies mapping
                active_user["id"] = "u-adm"
                ver = client.post(f"/api/v1/part-mappings/{m_id}/verify", json={"verification_status": "VERIFIED"})
                assert ver.status_code == 200, ver.text
                assert ver.json()["verification_status"] == "VERIFIED"

                id_sum_after = client.get("/api/v1/identity-resolution/summary").json()
                assert id_sum_after["resolved"] == 2
                assert id_sum_after["requires_mpn_mapping"] == 1

                # 5. Verify Lifecycle & EOL endpoint reflects real BOM coverage & historical separation
                lc_sum = client.get("/api/v1/lifecycle/bom-summary").json()
                assert lc_sum["summary"]["total_bom_items"] == 4
                assert lc_sum["summary"]["verified_count"] == 1
                assert lc_sum["summary"]["historical_nexar_count"] == 1
                assert lc_sum["summary"]["unknown_unverified_count"] == 3
                assert lc_sum["summary"]["blocked_identity_count"] == 2  # 120214406 AMBIGUOUS + 999888777 IPN

                # 6. Verify Compliance summary & Part Detail sanitization
                comp_sum = client.get("/api/v1/parts/compliance-summary").json()
                assert comp_sum["summary"]["total_components"] == 4
                assert comp_sum["summary"]["verified_compliant"] == 1
                assert comp_sum["summary"]["unknown_unverified"] == 3
                assert comp_sum["summary"]["evidenceless_default_count"] == 1

                part_unv = client.get("/api/v1/parts/p-ipn-1").json()
                assert part_unv["compliance_info"]["rohs_status"] == "Unknown (Unverified)"
                assert part_unv["compliance_info"]["is_verified"] is False

                # 7. Verify Parts BOM Search & Reports & Alerts Engine
                bom_search = client.get("/api/v1/parts/bom-search?q=320C31").json()
                assert len(bom_search) == 1
                assert bom_search[0]["part_number"] == "185489328"

                rohs_xlsx = client.get(f"/api/v1/reports/bom/{bom_id}/rohs")
                assert rohs_xlsx.status_code == 200
                wb_rohs = openpyxl.load_workbook(io.BytesIO(rohs_xlsx.content))
                sheet_text = "\n".join(str(c) for row in wb_rohs.active.iter_rows(values_only=True) for c in row if c)
                assert "Unknown (Unverified)" in sheet_text

                origin_xlsx = client.get(f"/api/v1/reports/bom/{bom_id}/country-of-origin")
                assert origin_xlsx.status_code == 200
                wb_orig = openpyxl.load_workbook(io.BytesIO(origin_xlsx.content))
                orig_text = "\n".join(str(c) for row in wb_orig.active.iter_rows(values_only=True) for c in row if c)
                assert "YAGEO CORP" in orig_text

                alert_run = client.post("/api/v1/alerts/run")
                assert alert_run.status_code == 200, alert_run.text
                alerts_list = client.get("/api/v1/alerts/").json()
                assert len(alerts_list) >= 1
        finally:
            if prev_db is not None:
                app.dependency_overrides[get_db] = prev_db
            else:
                app.dependency_overrides.pop(get_db, None)
            if prev_user is not None:
                app.dependency_overrides[get_current_user] = prev_user
            else:
                app.dependency_overrides.pop(get_current_user, None)
    finally:
        settings.UPLOAD_DIR = orig_upload
        settings.BLOCK_EXTERNAL_APIS = orig_block
        set_force_offline_block(False)
        await engine.dispose()


def test_identity_classification_manufacturer_canonicalization_and_digikey_mfr_match():
    from app.services.identity.manufacturer_parser import ManufacturerParser
    from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
    from app.services.identity.part_classifier import PartClassifier
    from app.services.lifecycle.digikey_client import _manufacturers_match

    # Comma-separated geographic/corporate qualifiers stay attached to single OEM
    assert ManufacturerParser.parse(",ANALOG DEVICES, USA(UNITED STATES)") == ["ANALOG DEVICES, USA(UNITED STATES)"]
    assert ManufacturerParser.parse(",3M, USA(UNITED STATES),TROIS M(FRANCE)") == ["3M, USA(UNITED STATES)", "TROIS M(FRANCE)"]
    assert ManufacturerParser.parse(",S.S.D. POLYMERS, MACHILIPATNAM (A.P.)(INDIA)") == ["S.S.D. POLYMERS, MACHILIPATNAM (A.P.)(INDIA)"]

    # Trailing country suffix stripped & regional aliases canonicalized
    ti = ManufacturerCanonicalizer.canonicalize("TEXAS INSTRUMENTS (NSC)(UNITED STATES)")
    assert ti.canonical_name == "Texas Instruments"
    assert ti.mapping_status == "CONFIRMED_ALIAS"
    assert _manufacturers_match(ti.canonical_name, "Texas Instruments") is True

    adi = ManufacturerCanonicalizer.canonicalize("ANALOG DEVICES, USA(UNITED STATES)")
    assert adi.canonical_name == "Analog Devices"
    assert _manufacturers_match(adi.canonical_name, "Analog Devices Inc.") is True

    # IPN vs MPN classification improvements
    for ipn in ("0324-0475-02", "1440-0025-09", "260947968-B", "262172829-00", "4530 119 101 66", "185289070                                        I"):
        assert PartClassifier.classify(ipn) == "IPN", ipn
    for mpn in ("SN54LS374J", "LM358P", "MAX 232MJE", "CY37064P44 -154JI", "JAN 1N4148UR-1", "87831-1411", "M572T33_14.7456-1/-40+85"):
        assert PartClassifier.classify(mpn) == "MPN", mpn
    assert PartClassifier.normalize_mpn_token("MAX 232MJE") == "MAX232MJE"
    assert PartClassifier.normalize_mpn_token("CY37064P44 -154JI") == "CY37064P44-154JI"
    assert PartClassifier.extract_mpn_clue("INTEGRATED COMPONANT SMT LM2901") == "LM2901"

