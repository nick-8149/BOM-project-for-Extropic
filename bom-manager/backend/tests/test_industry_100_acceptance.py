"""
Regression & Acceptance Integration Tests for Industry BOM Format (Phase 10+ Acceptance).

100% offline (`BLOCK_EXTERNAL_APIS=True`, zero live DigiKey/Gemini/Nexar calls).
Verifies:
- Title row ("Annexure-A1") + header row ("Sl. No.", "Part Number", "Description", "Manufacturer") detection
- Integer part numbers preserved cleanly without `.0` float corruption
- Blank/OCR separator rows skipped cleanly with sequential serial numbers
- Absent or blank Quantity cells preserved as None (never silently defaulted to 1.0)
- Compatibility preserved for BOMs containing numeric Quantity columns
- Identity gatekeeper blocks multi-manufacturer, OCR-corrupted, and unmapped 9-digit IPNs
- Missing quantities keep BOM product cost estimate UNAVAILABLE without fabricating unit quantities
"""

from __future__ import annotations

import io
import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.deps import get_current_user
from app.config import settings
from app.core.security import hash_password
from app.database import Base, get_db
from app.main import app
from app.models.models import BOMItem, User
from app.services.bom_parser import parse_and_validate_bom
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.outbound_guard import (
    get_outbound_telemetry_summary,
    reset_outbound_counters,
    set_force_offline_block,
)
from app.services.lifecycle.registry import provider_registry


async def _mk_mem_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


def _build_annexure_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Table 1"
    ws.append(["Annexure-A1", None, None, None])
    ws.append(["Sl. No.", "Part Number", "Description", "Manufacturer"])
    ws.append([1, 120214406, "SEAL RING", ",Safran Electronics & Defense (SAGEM)(FRANCE),JOINT-FR(FRANCE)"])
    ws.append([2, 14099084, None, None])  # Check below replaced with 14099084-9
    ws.cell(row=4, column=2, value="14099084-9")
    ws.cell(row=4, column=3, value="MOUNTING PAD")
    ws.cell(row=4, column=4, value=",MILTON ROSS CO.(UNITED STATES)")
    ws.append(["I", None, None, None])
    ws.append(["I I\nI", None, None, None])
    ws.append([None, None, None, None])
    ws.append([39, "185289070                                        I", "NTEGRATED CIRCUIT", ",TEXAS INSTRUMENTS (NSC)(UNITED STATES)"])
    ws.append([64, 185489328, "INTEGRATED COMPONANT SMT 320C31 DSP", ",TEXAS INSTRUMENTS (NSC)(UNITED STATES)"])
    # Repeated header row inside exported sheet must be skipped cleanly
    ws.append(["Sl. No.", "Part Number", "Description", "Manufacturer"])
    ws.append([65, 185536198, "IC CPLD", ",XILINX(UNITED STATES)"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parse_annexure_format_preserves_missing_quantity_and_clean_pns():
    raw_bytes = _build_annexure_xlsx()
    records, summary = parse_and_validate_bom(raw_bytes, "industry_sample.xlsx")

    assert summary["valid_rows"] == 5
    assert summary["has_quantity_column"] is False
    assert summary["missing_quantities"] == 5
    assert summary["missing_part_numbers"] == 4  # 3 OCR/blank rows + 1 repeated header

    assert [r["serial_number"] for r in records] == [1, 2, 3, 4, 5]
    assert records[0]["original_part_number"] == "120214406"
    assert not records[0]["original_part_number"].endswith(".0")
    assert records[1]["original_part_number"] == "14099084-9"
    assert records[2]["original_part_number"] == "185289070                                        I"
    assert records[3]["original_part_number"] == "185489328"
    assert records[4]["original_part_number"] == "185536198"

    for r in records:
        assert r["quantity"] is None


def test_parse_csv_with_mixed_numeric_and_missing_quantities():
    csv_bytes = (
        b"Part Number,Manufacturer,Description,Quantity\n"
        b"RC0603FR-0710KL,YAGEO,10k Resistor,25\n"
        b"LM358P,Texas Instruments,OpAmp,\n"
        b"08055C104KAT2A,KYOCERA AVX,100nF Cap,0\n"
    )
    records, summary = parse_and_validate_bom(csv_bytes, "mixed_qty.csv")

    assert summary["valid_rows"] == 3
    assert summary["has_quantity_column"] is True
    assert summary["missing_quantities"] == 1
    assert records[0]["quantity"] == 25.0
    assert records[1]["quantity"] is None
    assert records[2]["quantity"] == 0.0


@pytest.mark.asyncio
async def test_industry_bom_upload_identity_blocking_and_cost_unavailable_offline(tmp_path):
    engine, factory = await _mk_mem_db()
    orig_upload_dir = settings.UPLOAD_DIR
    orig_block = settings.BLOCK_EXTERNAL_APIS
    orig_digikey_instance = provider_registry._providers.get("digikey")
    settings.UPLOAD_DIR = str(tmp_path)
    settings.BLOCK_EXTERNAL_APIS = True
    set_force_offline_block(True)
    reset_outbound_counters()

    try:
        async with factory() as db:
            db.add(User(id="u-ind-1", username="eng_ind", email="ind@example.com", password_hash="h", role="Engineer", is_active=True))
            await db.commit()

            # Check IdentityResolver behavior on real-style rows
            id_multi = await IdentityResolver.resolve(
                "120214406",
                ",Safran Electronics & Defense (SAGEM)(FRANCE),JOINT-FR(FRANCE)",
                db,
            )
            assert id_multi.resolution_status == "AMBIGUOUS"
            assert IdentityResolver.can_lookup_lifecycle(id_multi) is False

            id_ocr = await IdentityResolver.resolve(
                "185289070                                        I",
                ",TEXAS INSTRUMENTS (NSC)(UNITED STATES)",
                db,
            )
            assert id_ocr.resolution_status == "REQUIRES_MPN_MAPPING"
            assert IdentityResolver.can_lookup_lifecycle(id_ocr) is False

            id_ipn = await IdentityResolver.resolve(
                "185489328",
                ",TEXAS INSTRUMENTS (NSC)(UNITED STATES)",
                db,
            )
            assert id_ipn.resolution_status == "REQUIRES_MPN_MAPPING"
            assert IdentityResolver.can_lookup_lifecycle(id_ipn) is False

        async def _ov_db():
            async with factory() as s:
                yield s

        async def _ov_user():
            async with factory() as s:
                return await s.get(User, "u-ind-1")

        prev_db = app.dependency_overrides.get(get_db)
        prev_user = app.dependency_overrides.get(get_current_user)
        app.dependency_overrides[get_db] = _ov_db
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides[get_current_user] = _ov_user

        with TestClient(app) as client:
            up = client.post(
                "/api/v1/bom/upload",
                files={"file": ("annexure.xlsx", _build_annexure_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert up.status_code == 201, up.text
            bom_id = up.json()["id"]
            assert up.json()["total_items"] == 5

            proc = client.post(f"/api/v1/bom/{bom_id}/process")
            assert proc.status_code == 200
            assert proc.json()["status"] == "Completed"

            items_resp = client.get(f"/api/v1/bom/{bom_id}/items")
            assert items_resp.status_code == 200
            items = items_resp.json()
            assert len(items) == 5
            assert all(it["quantity"] is None for it in items)

            pi = client.post(f"/api/v1/product-info/bom/{bom_id}", json={"force_refresh": False, "max_components": 50})
            assert pi.status_code == 200
            report = pi.json()
            assert report["estimate_completeness"] == "UNAVAILABLE"
            assert report["total_estimated_cost"] is None
            assert report["missing_quantity_components"] == 5
            assert report["total_required_quantity"] == 0
            assert report["actual_digikey_requests"] == 0
            assert report["blocked_identities"] == 4

        telemetry = get_outbound_telemetry_summary()
        assert telemetry["digikey"]["transmitted"] == 0
        assert telemetry["nexar"]["transmitted"] == 0
        assert telemetry["gemini"]["transmitted"] == 0
    finally:
        if prev_db is not None:
            app.dependency_overrides[get_db] = prev_db
        else:
            app.dependency_overrides.pop(get_db, None)
        if prev_user is not None:
            app.dependency_overrides[get_current_user] = prev_user
        else:
            app.dependency_overrides.pop(get_current_user, None)
        settings.UPLOAD_DIR = orig_upload_dir
        settings.BLOCK_EXTERNAL_APIS = orig_block
        set_force_offline_block(False)
        if orig_digikey_instance is not None:
            provider_registry.register_provider("digikey", orig_digikey_instance)
        else:
            provider_registry._providers.pop("digikey", None)
        await engine.dispose()


@pytest.mark.asyncio
async def test_login_and_users_me_handle_nullable_created_at_with_cors():
    engine, factory = await _mk_mem_db()
    prev_db = app.dependency_overrides.get(get_db)
    prev_user = app.dependency_overrides.get(get_current_user)

    try:
        async with factory() as db:
            # Simulate direct SQL-inserted user row where SQLite nullable created_at is NULL
            await db.execute(
                text(
                    "INSERT INTO users (id, username, email, password_hash, role, is_active, created_at, updated_at) "
                    "VALUES (:id, :u, :e, :p, :r, :a, NULL, NULL)"
                ),
                {
                    "id": "u-null-dt-1",
                    "u": "sql_null_dt_user",
                    "e": "sqlnull@example.com",
                    "p": hash_password("TestPass#123"),
                    "r": "admin",
                    "a": True,
                },
            )
            await db.commit()

        async def _ov_db():
            async with factory() as s:
                yield s

        app.dependency_overrides[get_db] = _ov_db
        app.dependency_overrides.pop(get_current_user, None)

        with TestClient(app) as client:
            login_resp = client.post(
                "/api/v1/auth/login",
                data={"username": "sql_null_dt_user", "password": "TestPass#123"},
                headers={"Origin": "http://127.0.0.1:5173"},
            )
            assert login_resp.status_code == 200, login_resp.text
            assert login_resp.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
            token = login_resp.json()["access_token"]

            me_resp = client.get(
                "/api/v1/users/me",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Origin": "http://127.0.0.1:5173",
                },
            )
            assert me_resp.status_code == 200, me_resp.text
            assert me_resp.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
            payload = me_resp.json()
            assert payload["username"] == "sql_null_dt_user"
            assert payload["role"] == "admin"
            assert payload["created_at"] is None
    finally:
        if prev_db is not None:
            app.dependency_overrides[get_db] = prev_db
        else:
            app.dependency_overrides.pop(get_db, None)
        if prev_user is not None:
            app.dependency_overrides[get_current_user] = prev_user
        else:
            app.dependency_overrides.pop(get_current_user, None)
        await engine.dispose()
