"""
Phase 5A — Multiple-Manufacturer Identity Resolution Regression Tests.

Strictly offline using isolated temp SQLite databases and synthetic DigiKey
MockTransport responses only. Covers all 21 required Phase 5A safety, isolation,
workflow, RBAC, and DB integrity checks.
"""

from __future__ import annotations

import hashlib
import json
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
    ComplianceInfo,
    LifecycleInfo,
    Manufacturer,
    ManufacturerIdentityCandidate,
    Part,
    PartNumberAlias,
    PartNumberMapping,
    User,
)
from app.services.identity.resolver import IdentityResolver, _deduplicate_oems, load_mfr_identity_candidates
from app.services.lifecycle.digikey_client import DigiKeyClient
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import MatchClassification
from app.services.lifecycle.outbound_guard import (
    get_outbound_telemetry_summary,
    reset_outbound_counters,
    set_force_offline_block,
)
from app.services.lifecycle.registry import provider_registry
from app.services.risk_engine import calculate_transient_bom_item_risk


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


def _make_dk_product(
    mpn: str,
    mfr: str,
    *,
    dkpn: str,
    status: str = "Active",
    rohs: str = "ROHS3 Compliant",
    stock: int = 100,
    unit_price: float = 10.5,
):
    return {
        "ManufacturerProductNumber": mpn,
        "Manufacturer": {"Id": 1, "Name": mfr},
        "ProductStatus": {"Id": 0, "Status": status},
        "Description": {"ProductDescription": f"{mpn} {mfr}", "DetailedDescription": f"{mpn} {mfr}"},
        "Classifications": {"RohsStatus": rohs, "MoistureSensitivityLevel": "1"},
        "QuantityAvailable": stock,
        "UnitPrice": unit_price,
        "ProductVariations": [
            {
                "DigiKeyProductNumber": dkpn,
                "PackageType": {"Id": 1, "Name": "Cut Tape (CT)"},
                "QuantityAvailableforPackageType": stock,
                "MinimumOrderQuantity": 1,
                "OrderMultiple": 1,
                "StandardPricing": [{"BreakQuantity": 1, "UnitPrice": unit_price, "TotalPrice": unit_price}],
            }
        ],
        "Parameters": [],
    }


def _make_mock_dk_provider(exact_matches: list, products: list) -> tuple[DigiKeyLifecycleProvider, list[str]]:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if "oauth2/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "tok-test", "expires_in": 600})
        return httpx.Response(
            200,
            json={
                "SearchLocaleUsed": {"Site": "IN", "Currency": "INR", "Language": "en"},
                "ExactMatches": exact_matches,
                "Products": products,
            },
        )

    client = DigiKeyClient(
        client_id="dummy-id",
        client_secret="dummy-secret",
        locale_site="IN",
        locale_currency="INR",
        locale_language="en",
        transport=httpx.MockTransport(handler),
    )
    return DigiKeyLifecycleProvider(client=client), seen_urls


@pytest.mark.asyncio
async def test_1_to_2_multi_distinct_vs_same_oem_dedup():
    # 1. Multiple distinct OEMs remain ambiguous (never auto-pick first OEM)
    ident = await IdentityResolver.resolve(
        "M39003/01-2792",
        "VISHAY, KEMET, AVX, BOURNS, VPG",
        _NoMapDB(),
        raw_description="CAP TANT 10UF 20V",
    )
    assert ident.resolution_status == "AMBIGUOUS"
    assert ident.manufacturer_canonical is None
    assert not IdentityResolver.can_lookup_lifecycle(ident)

    # 2. Same-OEM duplicate normalization resolves without fabricating ambiguity
    ident_same = await IdentityResolver.resolve(
        "MF2510E",
        "TROIS M(FRANCE), 3M(UNITED STATES)",
        _NoMapDB(),
        raw_description="RESISTOR",
    )
    assert ident_same.resolution_status == "RESOLVED"
    assert ident_same.manufacturer_canonical == "3M"
    assert len(_deduplicate_oems(["ST. MICRO(FRANCE)", "STMICROELECTRONICS(ITALY)"])[1]) == 1


@pytest.mark.asyncio
async def test_3_to_9_per_mfr_provider_matching_acquisitions_mil_aliases():
    # 3-9. Candidate matching checks via synthetic provider
    p_exact, _ = _make_mock_dk_provider(
        [_make_dk_product("M39003/01-2792", "Vishay", dkpn="DK-VIS-1")],
        [
            _make_dk_product("M39003/01-2792", "KEMET", dkpn="DK-KEM-1"),
            _make_dk_product("M39003/01-2792-TR", "AVX Corporation", dkpn="DK-AVX-1"),
        ],
    )
    try:
        # 3 & 9. Manufacturer-specific exact MPN match for MIL MPN (Vishay matches; others flagged)
        cands_vis = await p_exact.lookup_candidates("Vishay", "M39003/01-2792")
        assert len(cands_vis) == 3
        vis = [c for c in cands_vis if c.manufacturer == "Vishay"][0]
        kem = [c for c in cands_vis if c.manufacturer == "KEMET"][0]
        avx = [c for c in cands_vis if "AVX" in (c.manufacturer or "")][0]
        assert vis.match_classification == MatchClassification.EXACT_MATCH
        # 4. Manufacturer mismatch rejected
        assert kem.match_classification != MatchClassification.EXACT_MATCH
        # 5. Partial MPN mismatch rejected (-TR suffix)
        assert avx.match_classification == MatchClassification.CLOSE_MATCH
        assert "prefix/suffix mismatch" in avx.match_reason.lower()

        # 6. Explicit verified alias acceptance ONLY for matching OEM
        cands_alias = await p_exact.lookup_candidates(
            "KYOCERA AVX",
            "M39003/01-2792",
            verified_aliases=[
                {
                    "returned_mpn": "M39003/01-2792-TR",
                    "returned_manufacturer": "AVX Corporation",
                    "verification_status": "VERIFIED",
                }
            ],
        )
        assert any(c.match_classification == MatchClassification.VERIFIED_ALIAS for c in cands_alias)

        # 7. Acquisition relationship requires review (Maxim Integrated vs Analog Devices Inc.)
        p_acq, _ = _make_mock_dk_provider(
            [_make_dk_product("MAX232CPE+", "Analog Devices Inc.", dkpn="DK-MAX-1")],
            [],
        )
        try:
            cands_acq = await p_acq.lookup_candidates("Maxim Integrated", "MAX232CPE+")
            assert len(cands_acq) == 1
            assert cands_acq[0].match_classification == MatchClassification.CLOSE_MATCH
            assert "verified alias" in cands_acq[0].match_reason.lower()
        finally:
            await p_acq.aclose()

        # 8. Multiple plausible candidates flagged safely by default lookup_detailed
        p_mult, _ = _make_mock_dk_provider(
            [
                _make_dk_product("LM2901", "Texas Instruments", dkpn="DK-TI-1"),
                _make_dk_product("LM2901", "Texas Instruments", dkpn="DK-TI-2", status="Obsolete"),
            ],
            [],
        )
        try:
            best = await p_mult.lookup_detailed("Texas Instruments", "LM2901")
            assert best is None  # Strict gatekeeper refuses to guess between 2 TI variants
            all_cands = await p_mult.lookup_candidates("Texas Instruments", "LM2901")
            assert len(all_cands) == 2
        finally:
            await p_mult.aclose()
    finally:
        await p_exact.aclose()


@pytest.mark.asyncio
async def test_10_to_21_multi_oem_isolation_rbac_overwrite_offline_and_prod_hash(tmp_path, monkeypatch):
    prod_db = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "bom_manager.db")
    )
    prod_sha_before = _sha256(prod_db) if os.path.exists(prod_db) else None

    db_file = tmp_path / "phase5a_iso.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # Mock active DigiKey client with distinct TI ACTIVE vs ST OBSOLETE responses on LM2901
    def _dual_dk_handler(request: httpx.Request) -> httpx.Response:
        if "oauth2/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "tok-5a", "expires_in": 600})
        return httpx.Response(
            200,
            json={
                "SearchLocaleUsed": {"Site": "IN", "Currency": "INR", "Language": "en"},
                "ExactMatches": [
                    _make_dk_product("LM2901", "Texas Instruments", dkpn="DK-LM2901-TI", status="Active", rohs="ROHS3 Compliant", stock=5000, unit_price=22.0),
                    _make_dk_product("LM2901", "STMicroelectronics", dkpn="DK-LM2901-ST", status="Obsolete", rohs="Non-Compliant", stock=0, unit_price=99.0),
                    _make_dk_product("M39003/01-2792", "Vishay", dkpn="DK-MIL-VIS", status="Active", rohs="ROHS3 Compliant", stock=250, unit_price=180.0),
                    _make_dk_product("MAX232", "Analog Devices Inc.", dkpn="DK-ADI-MAX", status="Active"),
                ],
                "Products": [],
            },
        )

    mock_client = DigiKeyClient(
        client_id="id",
        client_secret="sec",
        locale_site="IN",
        locale_currency="INR",
        locale_language="en",
        transport=httpx.MockTransport(_dual_dk_handler),
    )
    mock_provider = DigiKeyLifecycleProvider(client=mock_client)

    async with factory() as db:
        u_admin = User(id="u-adm", username="adm_5a", email="adm@test.com", password_hash="x", role="admin", is_active=True)
        u_eng = User(id="u-eng", username="eng_5a", email="eng@test.com", password_hash="x", role="engineer", is_active=True)
        m_ti = Manufacturer(id="m-ti", name="Texas Instruments")
        m_vis = Manufacturer(id="m-vis", name="Vishay")
        bom = BOM(id="bom-5a", name="Phase5A BOM", filename="5a.xlsx", file_path="5a.xlsx", uploaded_by="u-adm", total_items=5)
        bom_eng = BOM(id="bom-eng", name="Eng BOM", filename="eng.xlsx", file_path="eng.xlsx", uploaded_by="u-eng", total_items=1)
        db.add_all([u_admin, u_eng, m_ti, m_vis, bom, bom_eng])

        # 5 BOM lines: LM2901 (multi-OEM TI/ST/onsemi), M39003 (MIL multi-OEM), SML-1084 (CUSTOM), SN54LS374J (historical Nexar TI), MAX232 (acquisition)
        db.add_all([
            BOMItem(id="bi-lm", bom_id="bom-5a", serial_number=1, original_part_number="LM2901", original_manufacturer=",TEXAS INSTRUMENTS(UNITED STATES),STMICROELECTRONICS(FRANCE),ONSEMI(UNITED STATES)", original_description="QUAD COMP", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-lm-eng", bom_id="bom-eng", serial_number=1, original_part_number="LM2901", original_manufacturer=",TEXAS INSTRUMENTS(UNITED STATES),STMICROELECTRONICS(FRANCE)", original_description="QUAD COMP", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-mil", bom_id="bom-5a", serial_number=2, original_part_number="M39003/01-2792", original_manufacturer="VISHAY, KEMET, AVX", original_description="MIL CAPACITOR", quantity=5, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-cust", bom_id="bom-5a", serial_number=3, original_part_number="SML-1084-12-001/1.00", original_manufacturer="MICROPACK, BEL", original_description="MULTILAYER FR4 PCB BLANK", quantity=1, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-nex", bom_id="bom-5a", serial_number=4, original_part_number="SN54LS374J", original_manufacturer="FAIRCHILD SEMICONDUCTOR", original_description="OCTAL D FLIP-FLOP", quantity=2, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-acq", bom_id="bom-5a", serial_number=5, original_part_number="MAX232", original_manufacturer="MAXIM(UNITED STATES)", original_description="RS232 TRANSCEIVER", quantity=1, validation_status="Unmatched", confidence_score=0.0),
            # Historical Nexar record strictly scoped to Texas Instruments for SN54LS374J (must NOT bleed onto Fairchild!)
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
            # Pre-existing primary VERIFIED mapping for primary overwrite test
            PartNumberMapping(
                id="pm-mil-vis",
                internal_part_number="M39003/01-2792",
                manufacturer_id="m-vis",
                manufacturer_part_number="M39003/01-2792",
                mapping_source="QPL_Verified",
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
            # 12. Unauthorized approval rejection (403 for engineer trying ACCEPT without save_as_draft on own BOM)
            current_user_id[0] = "u-eng"
            resp_403 = client.post(
                "/api/v1/identity-resolution/records/bi-lm-eng/manufacturer-decision",
                json={
                    "raw_manufacturer": "TEXAS INSTRUMENTS(UNITED STATES)",
                    "manufacturer_part_number": "LM2901",
                    "action": "ACCEPT",
                    "verification_evidence": "Datasheet checked",
                },
            )
            assert resp_403.status_code == 403

            # Admin checks evidence gate (400 if empty evidence)
            current_user_id[0] = "u-adm"
            resp_no_ev = client.post(
                "/api/v1/identity-resolution/records/bi-lm/manufacturer-decision",
                json={
                    "raw_manufacturer": "TEXAS INSTRUMENTS(UNITED STATES)",
                    "manufacturer_part_number": "LM2901",
                    "action": "ACCEPT",
                },
            )
            assert resp_no_ev.status_code == 400

            # Admin verifies 3 distinct OEMs for LM2901 independently without overwriting!
            for raw_m, canon_m, mpn_m in [
                ("TEXAS INSTRUMENTS(UNITED STATES)", "Texas Instruments", "LM2901"),
                ("STMICROELECTRONICS(FRANCE)", "STMicroelectronics", "LM2901"),
                ("ONSEMI(UNITED STATES)", "ON Semiconductor / onsemi", "LM2901"),
            ]:
                # Step A: Explicit read-only DigiKey candidate verification (never auto-approves!)
                cand_res = client.post(
                    "/api/v1/identity-resolution/records/bi-lm/verify-manufacturer",
                    json={"raw_manufacturer": raw_m, "proposed_mpn": mpn_m},
                )
                assert cand_res.status_code == 200
                cand_json = cand_res.json()
                assert cand_json["auto_approved"] is False
                assert cand_json["persisted_to_database"] is False

                # Step B: Admin accepts explicitly with evidence
                dec_res = client.post(
                    "/api/v1/identity-resolution/records/bi-lm/manufacturer-decision",
                    json={
                        "raw_manufacturer": raw_m,
                        "canonical_manufacturer": canon_m,
                        "manufacturer_part_number": mpn_m,
                        "action": "ACCEPT",
                        "verification_evidence": f"Verified {canon_m} AML/datasheet",
                    },
                )
                assert dec_res.status_code == 200
                assert dec_res.json()["verification_status"] == "VERIFIED"

            # 11. Existing mapping overwrite protection (409 on both part-mappings & manufacturer-decision)
            resp_ow1 = client.post(
                "/api/v1/part-mappings/",
                json={
                    "internal_part_number": "M39003/01-2792",
                    "manufacturer_part_number": "DIFFERENT-MPN",
                    "manufacturer_name": "Vishay",
                    "mapping_source": "MANUAL_UI",
                },
            )
            assert resp_ow1.status_code == 409

            resp_ow2 = client.post(
                "/api/v1/identity-resolution/records/bi-lm/manufacturer-decision",
                json={
                    "raw_manufacturer": "TEXAS INSTRUMENTS(UNITED STATES)",
                    "canonical_manufacturer": "Texas Instruments",
                    "manufacturer_part_number": "LM2901DR-OTHER",
                    "action": "ACCEPT",
                    "verification_evidence": "Try overwrite",
                },
            )
            assert resp_ow2.status_code == 409

            # 10 & 16. Verify LM2901 has 3 verified OEMs yet still counts as 1 BOM item in Dashboard & Summary
            id_recs = client.get("/api/v1/identity-resolution/records?search=LM2901").json()
            assert id_recs["total"] == 1
            assert id_recs["items"][0]["verified_manufacturer_count"] == 3
            assert len(id_recs["items"][0]["verified_identities"]) == 3

            dash = client.get("/api/v1/dashboard/overview").json()
            assert dash["summary"]["total_bom_items"] == 5
            # Verified OEM identities must <= total_bom_items (LM2901 with 3 verified OEMs counts as 1 BOM item!)
            assert dash["summary"]["verified_manufacturer_identities"] <= 5

            # 13, 14, 15. Manufacturer-specific Lifecycle, Compliance, Stock & Pricing isolation (TI ACTIVE vs ST OBSOLETE)
            ev_ti = client.post(
                "/api/v1/product-info/part/details",
                json={"part_number": "LM2901", "manufacturer": "Texas Instruments", "bom_item_id": "bi-lm", "use_product_details_endpoint": False},
            ).json()
            ev_st = client.post(
                "/api/v1/product-info/part/details",
                json={"part_number": "LM2901", "manufacturer": "STMicroelectronics", "bom_item_id": "bi-lm", "use_product_details_endpoint": False},
            ).json()
            assert ev_ti["lifecycle_status"] == "ACTIVE"
            assert ev_st["lifecycle_status"] == "OBSOLETE"
            assert ev_ti["rohs_status"] == "ROHS3 Compliant"
            assert ev_st["rohs_status"] == "Non-Compliant"
            assert ev_ti["available_stock"] == 5000
            assert ev_st["available_stock"] == 0
            assert ev_ti["unit_price"] != ev_st["unit_price"]

            # Also verify TI's Nexar historical ACTIVE record for SN54LS374J does NOT bleed onto Fairchild BOM line
            bom_items_api = {r["original_part_number"]: r for r in client.get("/api/v1/bom/bom-5a/items").json()}
            assert bom_items_api["SN54LS374J"]["lifecycle_status"] is None
            assert bom_items_api["SN54LS374J"]["lifecycle_source"] is None

            # 17. Custom component blocking (SML-1084-12-001/1.00 blocked from DigiKey lookup)
            resp_cust = client.post(
                "/api/v1/identity-resolution/records/bi-cust/verify-manufacturer",
                json={"raw_manufacturer": "MICROPACK", "proposed_mpn": "SML-1084-12-001/1.00"},
            )
            assert resp_cust.status_code == 400
            assert bom_items_api["SML-1084-12-001/1.00"]["part_classification"] == "CUSTOM"
            assert bom_items_api["SML-1084-12-001/1.00"]["identity_lookup_allowed"] is False

            # Test acquisition review flow on MAX232 (Maxim vs ADI) -> stays ACQUISITION_REVIEW_REQUIRED
            resp_acq = client.post(
                "/api/v1/identity-resolution/records/bi-acq/verify-manufacturer",
                json={"raw_manufacturer": "MAXIM(UNITED STATES)", "proposed_mpn": "MAX232"},
            )
            assert resp_acq.status_code == 200
            assert resp_acq.json()["verification_outcome"] == "ACQUISITION_REVIEW_REQUIRED"
            assert resp_acq.json()["auto_approved"] is False

            # Section 11 Security & Authorization checks
            # S1. Outside-permitted-OEM candidate bypass attempt rejected (400)
            resp_out_mfr = client.post(
                "/api/v1/identity-resolution/records/bi-mil/verify-manufacturer",
                json={"raw_manufacturer": "Murata Electronics", "proposed_mpn": "M39003/01-2792"},
            )
            assert resp_out_mfr.status_code == 400

            # S2. Placeholder / insufficient evidence rejected (400)
            resp_bad_ev = client.post(
                "/api/v1/identity-resolution/records/bi-acq/manufacturer-decision",
                json={
                    "raw_manufacturer": "MAXIM(UNITED STATES)",
                    "manufacturer_part_number": "MAX232",
                    "action": "ACCEPT",
                    "verification_evidence": "ok",
                },
            )
            assert resp_bad_ev.status_code == 400

            # S3. Downgrading a VERIFIED OEM record via UNRESOLVED/REQUEST_COMPANY_DOCS rejected (409)
            resp_downgrade = client.post(
                "/api/v1/identity-resolution/records/bi-lm/manufacturer-decision",
                json={
                    "raw_manufacturer": "TEXAS INSTRUMENTS(UNITED STATES)",
                    "canonical_manufacturer": "Texas Instruments",
                    "action": "REQUEST_COMPANY_DOCS",
                },
            )
            assert resp_downgrade.status_code == 409

            # S4. Cross-user BOM access rejected (404) & global mapping modification by non-admin rejected (403)
            current_user_id[0] = "u-eng"
            resp_cross = client.post(
                "/api/v1/identity-resolution/records/bi-mil/verify-manufacturer",
                json={"raw_manufacturer": "VISHAY", "proposed_mpn": "M39003/01-2792"},
            )
            assert resp_cross.status_code == 404

            resp_global_mut = client.post(
                "/api/v1/identity-resolution/records/bi-lm-eng/manufacturer-decision",
                json={
                    "raw_manufacturer": "TEXAS INSTRUMENTS(UNITED STATES)",
                    "canonical_manufacturer": "Texas Instruments",
                    "action": "REJECT",
                },
            )
            assert resp_global_mut.status_code == 403

            # S5. Scoped PartNumberAlias cannot leak across different components
            current_user_id[0] = "u-adm"
            async with factory() as db:
                db.add(
                    PartNumberAlias(
                        id="al-scoped",
                        requested_mpn="M39003/01-2792",
                        requested_manufacturer="Vishay",
                        returned_mpn="MAX232",
                        returned_manufacturer="Analog Devices Inc.",
                        variant_type="CORPORATE_ACQUISITION",
                        verification_status="VERIFIED",
                    )
                )
                await db.commit()
            # Alias for M39003/Vishay must NEVER verify MAX232/Maxim!
            resp_alias_iso = client.post(
                "/api/v1/identity-resolution/records/bi-acq/verify-manufacturer",
                json={"raw_manufacturer": "MAXIM(UNITED STATES)", "proposed_mpn": "MAX232"},
            )
            assert resp_alias_iso.json()["verification_outcome"] == "ACQUISITION_REVIEW_REQUIRED"

        # S6. Unauthenticated calls rejected (401)
        app.dependency_overrides.pop(get_current_user, None)
        with TestClient(app) as unauth_client:
            r_unauth = unauth_client.post(
                "/api/v1/identity-resolution/records/bi-lm/verify-manufacturer",
                json={"raw_manufacturer": "TEXAS INSTRUMENTS", "proposed_mpn": "LM2901"},
            )
            assert r_unauth.status_code == 401

        # 18, 19, 20. Historical Nexar preserved (=1), zero DigiKey writes to DB, zero real network traffic
        async with factory() as db:
            pils = (await db.execute(select(PartIdentityLifecycle))).scalars().all()
            assert len(pils) == 1
            assert pils[0].provider == "nexar"
            assert pils[0].internal_part_number == "SN54LS374J"
            assert not any(p.provider == "digikey" for p in pils)

            # Check risk engine manufacturer isolation on SN54LS374J (Fairchild item ignores TI Nexar row)
            sn_item = await db.get(BOMItem, "bi-nex")
            sn_risk = await calculate_transient_bom_item_risk(sn_item, db)
            assert sn_risk["risk_basis"] != "HISTORICAL_NEXAR_BASELINE"

        guard = get_outbound_telemetry_summary()
        assert guard["digikey"]["transmitted"] == 0  # MockTransport never hits real outbound network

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

    # 21. Production database isolation (SHA-256 unchanged)
    if prod_sha_before is not None:
        assert _sha256(prod_db) == prod_sha_before


@pytest.mark.asyncio
async def test_digikey_fail_closed_request_budget_cap(monkeypatch):
    from app.services.lifecycle.digikey_client import DigiKeyClientError

    p, seen_urls = _make_mock_dk_provider(
        [_make_dk_product("BLM18AG102SN1D", "Murata Electronics", dkpn="490-1015-1-ND")],
        [],
    )
    monkeypatch.setenv("DIGIKEY_MAX_OAUTH_REQUESTS", "1")
    monkeypatch.setenv("DIGIKEY_MAX_PRODUCT_REQUESTS", "2")
    monkeypatch.setenv("DIGIKEY_BLOCK_PRODUCT_DETAILS", "True")
    monkeypatch.setenv("DIGIKEY_BLOCK_PCN", "True")
    try:
        # 2 keyword searches permitted (uses 1 OAuth + 2 Product)
        await p.lookup_candidates("Murata Electronics", "BLM18AG102SN1D")
        await p.lookup_candidates("Murata Electronics", "BLM18AG102SN1D")
        assert len(seen_urls) == 3  # 1 oauth + 2 keyword searches

        # 3rd keyword search MUST fail closed without hitting transport
        with pytest.raises(DigiKeyClientError, match="budget reached"):
            await p.lookup_candidates("Murata Electronics", "BLM18AG102SN1D")
        assert len(seen_urls) == 3

        # ProductDetails MUST fail closed when DIGIKEY_BLOCK_PRODUCT_DETAILS=True
        with pytest.raises(DigiKeyClientError, match="ProductDetails"):
            await p.lookup_product_details("490-1015-1-ND", "Murata Electronics", "BLM18AG102SN1D")
        assert len(seen_urls) == 3

        # Forced OAuth refresh (>1) MUST fail closed
        with pytest.raises(DigiKeyClientError, match="OAuth limit"):
            await p.client.get_access_token(force_refresh=True)
        assert len(seen_urls) == 3
    finally:
        await p.aclose()
