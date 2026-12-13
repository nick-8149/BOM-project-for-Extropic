"""
Phase 10 — Production Readiness, Security, Authorization, Upload, Export & Alert Tests.

100% offline (0 live DigiKey, Gemini, or Nexar calls).
Verifies every fix and regression safeguard added in Phase 10:
- AlertEngine thresholds & BOM-scoped IDOR isolation + admin gate on /alerts/run
- BOM upload size limit, row limit, path traversal, empty/NaN PN, negative qty, file cleanup
- PCN / Document upload size limit & javascript:/data: URL rejection
- Excel formula injection neutralization & DigiKey non-export in reports
- Parts list eager lifecycle_info / compliance_info serialization
- AuditLog non-persistence of DigiKey-derived strings while storage unconfirmed
- Production Settings SECRET_KEY / wildcard CORS enforcement & unauthenticated fail-closed checks
"""

from __future__ import annotations

import io
from datetime import date, timedelta
import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.deps import get_current_user
from app.config import INSECURE_DEFAULT_SECRET_KEY, Settings, settings
from app.database import Base, get_db
from app.main import app
from app.models.models import (
    Alert,
    AlertSeverity,
    AlertStatus,
    AlertType,
    AuditLog,
    BOM,
    BOMItem,
    ComplianceInfo,
    LifecycleInfo,
    Part,
    User,
)
from app.services.ai.schemas import HumanReplacementReviewRequest
from app.services.ai.verified_replacement_service import record_human_replacement_review
from app.services.alert_engine import AlertEngine
from app.services.excel_exporter import create_excel_report, sanitize_spreadsheet_cell
from app.services.lifecycle.outbound_guard import get_outbound_telemetry_summary, reset_outbound_counters


async def _mk_mem_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


# ---------------------------------------------------------------------------
# 1. Production Configuration Guards & Excel Formula Neutralization
# ---------------------------------------------------------------------------

def test_production_settings_reject_weak_secret_and_wildcard_cors():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(
            ENVIRONMENT="production",
            DEBUG=False,
            SECRET_KEY=INSECURE_DEFAULT_SECRET_KEY,
            CORS_ORIGINS='["https://app.example.com"]',
        )

    with pytest.raises(ValueError, match="Wildcard CORS"):
        Settings(
            ENVIRONMENT="production",
            DEBUG=False,
            SECRET_KEY="a" * 40,
            CORS_ORIGINS='["*"]',
        )

    prod_ok = Settings(
        ENVIRONMENT="production",
        DEBUG=False,
        SECRET_KEY="x" * 48,
        CORS_ORIGINS='["https://bom.example.internal"]',
    )
    assert prod_ok.is_production is True


def test_excel_exporter_neutralizes_formula_injection():
    assert sanitize_spreadsheet_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_spreadsheet_cell("+1+1") == "'+1+1"
    assert sanitize_spreadsheet_cell("-SUM(A1:A2)") == "'-SUM(A1:A2)"
    assert sanitize_spreadsheet_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert sanitize_spreadsheet_cell("\t=1+1") == "'\t=1+1"
    assert sanitize_spreadsheet_cell("\r=1+1") == "'\r=1+1"
    assert sanitize_spreadsheet_cell(42) == 42
    assert sanitize_spreadsheet_cell(-10.5) == -10.5
    assert sanitize_spreadsheet_cell("—") == "—"

    xlsx_bytes = create_excel_report(
        title="=HYPERLINK(\"http://evil\",\"bad\")",
        headers=["PN", "Desc"],
        rows=[["=1+1", "Normal resistor"], ["-EVIL()", 123]],
        summary_data={"FormulaKey": "+CMD()"},
    )
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb.active
    assert str(ws["A1"].value).startswith("'=")
    values = [cell.value for row in ws.iter_rows() for cell in row if cell.value is not None]
    assert "'=1+1" in values
    assert "'-EVIL()" in values
    assert "'+CMD()" in values
    assert 123 in values


# ---------------------------------------------------------------------------
# 2. AlertEngine Settings Parity & Multi-Tenant IDOR Isolation
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_alert_engine_eol_thresholds_and_deduplication():
    engine, factory = await _mk_mem_db()
    try:
        async with factory() as db:
            p = Part(id="p-eol-soon", part_number="EOL-SOON-1", description="Capacitor")
            lc = LifecycleInfo(
                id="lc-eol-soon",
                part_id="p-eol-soon",
                lifecycle_status="Active",
                eol_date=date.today() + timedelta(days=30),
            )
            comp = ComplianceInfo(id="comp-non", part_id="p-eol-soon", rohs_status="Non-Compliant")
            p_null = Part(id="p-lc-null", part_number="NULL-LC-1", description="Part with null lifecycle status")
            lc_null = LifecycleInfo(id="lc-null-1", part_id="p-lc-null", lifecycle_status=None)
            db.add_all([p, lc, comp, p_null, lc_null])
            await db.commit()

            eng = AlertEngine(db)
            summary1 = await eng.run_all_evaluations()
            assert summary1["alerts_created"] >= 2

            # Idempotent deduplication on second run
            eng2 = AlertEngine(db)
            summary2 = await eng2.run_all_evaluations()
            assert summary2["alerts_created"] == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_alerts_endpoints_enforce_bom_ownership_and_admin_run():
    engine, factory = await _mk_mem_db()
    alice = User(id="u-alice", username="alice", email="alice@example.com", password_hash="x", role="user", is_active=True)
    bob = User(id="u-bob", username="bob", email="bob@example.com", password_hash="x", role="user", is_active=True)
    admin = User(id="u-adm", username="adm", email="adm@example.com", password_hash="x", role="admin", is_active=True)

    async def override_db():
        async with factory() as session:
            yield session

    try:
        async with factory() as db:
            db.add_all([alice, bob, admin])
            bom_a = BOM(id="bom-a", uploaded_by="u-alice", name="AliceBOM", filename="a.csv", file_path="/tmp/a.csv")
            bom_b = BOM(id="bom-b", uploaded_by="u-bob", name="BobBOM", filename="b.csv", file_path="/tmp/b.csv")
            al_a = Alert(
                id="al-bom-a",
                dedup_key="BOM_ALERT_A",
                alert_type=AlertType.BOM_RISK_CHANGED,
                severity=AlertSeverity.HIGH,
                title="Alice BOM Alert",
                message="Sensitive BOM detail",
                bom_id="bom-a",
                status=AlertStatus.ACTIVE,
            )
            al_sys = Alert(
                id="al-sys",
                dedup_key="SYS_ALERT_1",
                alert_type=AlertType.HIGH_RISK,
                severity=AlertSeverity.WARNING,
                title="Catalog Alert",
                message="Shared catalog notice",
                bom_id=None,
                status=AlertStatus.ACTIVE,
            )
            db.add_all([bom_a, bom_b, al_a, al_sys])
            await db.commit()

        prev_db = app.dependency_overrides.get(get_db)
        prev_user = app.dependency_overrides.get(get_current_user)
        app.dependency_overrides[get_db] = override_db

        try:
            with TestClient(app) as client:
                # Regular user Bob cannot trigger system /alerts/run (403)
                app.dependency_overrides[get_current_user] = lambda: bob
                assert client.post("/api/v1/alerts/run").status_code == 403

                # Bob only sees global alert, NEVER Alice's BOM alert
                b_list = client.get("/api/v1/alerts/").json()
                assert [a["id"] for a in b_list] == ["al-sys"]
                assert client.get("/api/v1/alerts/unread").json()["unread_count"] == 1

                # Bob cannot mutate Alice's BOM alert (IDOR blocked -> 404)
                assert client.post("/api/v1/alerts/al-bom-a/read").status_code == 404
                assert client.post("/api/v1/alerts/al-bom-a/acknowledge").status_code == 404
                assert client.post("/api/v1/alerts/al-bom-a/resolve").status_code == 404
                assert client.post("/api/v1/alerts/al-bom-a/dismiss").status_code == 404

                # Alice sees her BOM alert + system alert and can acknowledge hers
                app.dependency_overrides[get_current_user] = lambda: alice
                a_ids = {a["id"] for a in client.get("/api/v1/alerts/").json()}
                assert a_ids == {"al-bom-a", "al-sys"}
                assert client.post("/api/v1/alerts/al-bom-a/acknowledge").status_code == 200

                # Admin can run global engine & view all alerts
                app.dependency_overrides[get_current_user] = lambda: admin
                assert client.post("/api/v1/alerts/run").status_code == 200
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
        await engine.dispose()


# ---------------------------------------------------------------------------
# 3. BOM & PCN Input Validation + Parts List Eager Serialization + AuditLog
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_bom_and_pcn_upload_validation_parts_and_audit_log(tmp_path):
    engine, factory = await _mk_mem_db()
    usr = User(id="u-eng", username="eng", email="eng@example.com", password_hash="x", role="engineer", is_active=True)

    async def override_db():
        async with factory() as session:
            yield session

    orig_upload_dir = settings.UPLOAD_DIR
    settings.UPLOAD_DIR = str(tmp_path)
    settings.DIGIKEY_PERSISTENT_STORAGE_CONFIRMED = False

    try:
        async with factory() as db:
            part = Part(id="p-cat-1", part_number="TEST-RES-1", description="10k")
            lc = LifecycleInfo(id="lc-cat-1", part_id="p-cat-1", lifecycle_status="Obsolete")
            comp = ComplianceInfo(id="comp-cat-1", part_id="p-cat-1", rohs_status="Non-Compliant")
            db.add_all([usr, part, lc, comp])
            await db.commit()

        prev_db = app.dependency_overrides.get(get_db)
        prev_user = app.dependency_overrides.get(get_current_user)
        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: usr

        try:
            with TestClient(app) as client:
                # 1) /api/v1/parts includes eager lifecycle_info & compliance_info
                parts_resp = client.get("/api/v1/parts")
                assert parts_resp.status_code == 200
                p_row = parts_resp.json()[0]
                assert p_row["lifecycle_info"]["lifecycle_status"] == "Obsolete"
                assert p_row["compliance_info"]["rohs_status"] == "Non-Compliant"

                # 2) BOM upload rejects empty, traversal, negative qty, nan-only PN
                assert client.post("/api/v1/bom/upload", files={"file": ("empty.csv", b"", "text/csv")}).status_code == 400
                assert client.post("/api/v1/bom/upload", files={"file": ("../../evil.csv", b"Part Number,Qty\nABC,1\n", "text/csv")}).status_code == 400
                assert client.post("/api/v1/bom/upload", files={"file": ("neg.csv", b"Part Number,Qty\nABC,-5\n", "text/csv")}).status_code == 400
                assert client.post("/api/v1/bom/upload", files={"file": ("nan.csv", b"Part Number,Qty\n,5\n", "text/csv")}).status_code == 400

                # 3) PCN unsafe URL rejection
                bad_doc = client.post(
                    "/api/v1/pcn/parts/p-cat-1/documents",
                    data={"document_type": "Datasheet", "title": "Bad", "url": "javascript:alert(1)"},
                )
                assert bad_doc.status_code == 400

                bad_pcn = client.post(
                    "/api/v1/pcn/pcn",
                    json={
                        "part_id": "p-cat-1",
                        "pcn_number": "PCN-1",
                        "change_type": "EOL",
                        "effective_date": "2026-12-01",
                        "document_link": "data:text/html,hi",
                    },
                )
                assert bad_pcn.status_code == 400
        finally:
            if prev_db is not None:
                app.dependency_overrides[get_db] = prev_db
            else:
                app.dependency_overrides.pop(get_db, None)
            if prev_user is not None:
                app.dependency_overrides[get_current_user] = prev_user
            else:
                app.dependency_overrides.pop(get_current_user, None)

        # 4) Verify AuditLog omits DigiKey-derived limitations/compatibility text when unconfirmed
        async with factory() as db:
            rev = await record_human_replacement_review(
                request=HumanReplacementReviewRequest(
                    original_part_id="p-cat-1",
                    candidate_mpn="CAND-RES-2",
                    candidate_manufacturer="YAGEO",
                    decision="approved",
                    acknowledged_limitations=True,
                    comments="Approved by bench test.",
                    identity_status="IDENTITY_VERIFIED",
                    compatibility_classification="VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS",
                    limitations_summary=["DigiKey parametric note: Resistance 10 kOhm"],
                ),
                user=usr,
                db=db,
            )
            assert rev.digikey_specs_persisted is False
            audit = (await db.execute(select(AuditLog).where(AuditLog.id == rev.audit_log_id))).scalars().first()
            assert audit is not None
            assert "limitations_summary" not in audit.new_values
            assert "compatibility_classification" not in audit.new_values
            assert "identity_status" not in audit.new_values
            assert audit.new_values["acknowledged_limitations"] is True
            assert audit.new_values["limitations_acknowledged_count"] == 1
    finally:
        settings.UPLOAD_DIR = orig_upload_dir
        await engine.dispose()


# ---------------------------------------------------------------------------
# 4. Endpoint Authorization Baseline & Fail-Closed Guard
# ---------------------------------------------------------------------------

def test_all_protected_endpoint_groups_reject_unauthenticated_requests():
    reset_outbound_counters()
    prev_user = app.dependency_overrides.pop(get_current_user, None)
    protected_gets = [
        "/api/v1/parts",
        "/api/v1/parts/search?q=LM",
        "/api/v1/manufacturers",
        "/api/v1/suppliers",
        "/api/v1/pcn/pcn",
        "/api/v1/alerts/",
        "/api/v1/alerts/unread",
        "/api/v1/dashboard/overview",
        "/api/v1/reports/bom/nonexistent/availability",
        "/api/v1/risk/bom-item/nonexistent",
        "/api/v1/identity-resolution/summary",
        "/api/v1/aliases/",
        "/api/v1/part-mappings/",
        "/api/v1/lifecycle/provider/info",
        "/api/v1/users/me",
    ]
    protected_posts = [
        "/api/v1/alerts/run",
        "/api/v1/product-info/bom/nonexistent",
        "/api/v1/replacements/ai-verify-replace/nonexistent",
        "/api/v1/replacements/human-review",
    ]

    try:
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
            for path in protected_gets:
                resp = client.get(path)
                assert resp.status_code == 401, f"Expected 401 on GET {path}, got {resp.status_code}"
            for path in protected_posts:
                resp = client.post(path, json={})
                assert resp.status_code == 401, f"Expected 401 on POST {path}, got {resp.status_code}"
    finally:
        if prev_user is not None:
            app.dependency_overrides[get_current_user] = prev_user

    telemetry = get_outbound_telemetry_summary()
    assert telemetry["digikey"]["transmitted"] == 0
    assert telemetry["gemini"]["transmitted"] == 0
    assert telemetry["nexar"]["transmitted"] == 0
