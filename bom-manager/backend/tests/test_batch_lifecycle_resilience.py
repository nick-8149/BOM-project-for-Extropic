import asyncio
import hashlib
import os
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings
from app.core.security import create_access_token
from app.database import Base, get_db
from app.main import app
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import BOM, BOMItem, User
from app.services.lifecycle.digikey_client import DigiKeyClient
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.outbound_guard import set_force_offline_block
from app.services.lifecycle.registry import provider_registry
from app.services.lifecycle.service import LifecycleService
from app.services.identity.resolver import IdentityResolver


def _sha256(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _dk_search_json(mpn: str, mfr: str, status: str = "Active", rohs: str = "ROHS3 Compliant") -> dict:
    return {
        "ExactMatches": [
            {
                "ManufacturerProductNumber": mpn,
                "Manufacturer": {"Id": 1, "Name": mfr},
                "ProductStatus": {"Id": 0, "Status": status},
                "EndOfLife": status == "Obsolete",
                "Discontinued": False,
                "Classifications": {"RohsStatus": rohs},
                "DatasheetUrl": "https://example.com/ds.pdf",
                "ProductUrl": "https://example.com/prod",
                "QuantityAvailable": 100,
                "UnitPrice": 1.25,
                "ProductVariations": [],
            }
        ],
        "Products": [],
    }


@pytest.mark.asyncio
async def test_concurrent_401_coalesces_to_single_oauth_refresh():
    token_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_calls
        if request.url.path.endswith("/oauth2/token"):
            token_calls += 1
            tok = "tok-1" if token_calls == 1 else f"tok-{token_calls}"
            return httpx.Response(200, json={"access_token": tok, "expires_in": 599})
        auth = request.headers.get("Authorization", "")
        if auth == "Bearer tok-1":
            # Force 401 on the stale first token
            return httpx.Response(401, json={"ErrorMessage": "Expired"})
        return httpx.Response(200, json=_dk_search_json("LM358P", "Texas Instruments"))

    # First let client acquire tok-1, then simulate concurrent 401s on 4 parallel searches
    transport = httpx.MockTransport(handler)
    client = DigiKeyClient(client_id="cid", client_secret="sec", transport=transport)
    try:
        tok = await client.get_access_token()
        assert tok == "tok-1"
        assert token_calls == 1

        results = await asyncio.gather(
            client.search_keyword("LM358P", "Texas Instruments"),
            client.search_keyword("LM358P", "Texas Instruments"),
            client.search_keyword("LM358P", "Texas Instruments"),
            client.search_keyword("LM358P", "Texas Instruments"),
        )
        assert all(r is not None and r.matched_mpn == "LM358P" for r in results)
        # All 4 concurrent 401 retries must coalesce into a single additional OAuth request (total 2, not 5!)
        assert token_calls == 2
        assert client.metrics.auth_requests == 2
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_chunked_batch_processing_preserves_nexar_and_syncs_transient(tmp_path, monkeypatch):
    prod_db = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bom_manager.db"))
    prod_sha_before = _sha256(prod_db) if os.path.exists(prod_db) else None

    db_file = tmp_path / "batch_resilience.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    orig_updated = datetime(2026, 9, 24, 9, 0, 0)
    async with factory() as db:
        u1 = User(id="u-1", username="batch_u1", email="b1@test.com", password_hash="x", role="admin", is_active=True)
        u2 = User(id="u-2", username="batch_u2", email="b2@test.com", password_hash="y", role="engineer", is_active=True)
        bom = BOM(id="bom-chunk", name="Chunk BOM", filename="chunk.xlsx", file_path="chunk.xlsx", uploaded_by="u-1", total_items=5)
        db.add_all([u1, u2, bom])
        db.add_all([
            BOMItem(id="bi-1", bom_id="bom-chunk", serial_number=1, original_part_number="BLM18AG102SN1D", original_manufacturer="Murata Electronics", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-2", bom_id="bom-chunk", serial_number=2, original_part_number="120214406", original_manufacturer="Safran", quantity=None, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-3", bom_id="bom-chunk", serial_number=3, original_part_number="SN54LS374J", original_manufacturer="Texas Instruments", quantity=2, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-4", bom_id="bom-chunk", serial_number=4, original_part_number="LM358P", original_manufacturer="Texas Instruments", quantity=5, validation_status="Unmatched", confidence_score=0.0),
            BOMItem(id="bi-5", bom_id="bom-chunk", serial_number=5, original_part_number="LM358P", original_manufacturer="Texas Instruments", quantity=3, validation_status="Unmatched", confidence_score=0.0),
            PartIdentityLifecycle(
                internal_part_number="SN54LS374J",
                manufacturer="Texas Instruments",
                manufacturer_part_number="SN54LS374J",
                provider="nexar",
                lookup_status="SUCCESS",
                verification_status="VERIFIED",
                match_type="EXACT_MATCH",
                lifecycle_status="ACTIVE",
                retrieved_at=orig_updated,
                updated_at=orig_updated,
            ),
        ])
        await db.commit()

    def dk_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth2/token"):
            return httpx.Response(200, json={"access_token": "batch-tok", "expires_in": 599})
        body = request.content.decode("utf-8")
        if "BLM18AG102SN1D" in body:
            return httpx.Response(200, json=_dk_search_json("BLM18AG102SN1D", "Murata Electronics", "Active", "ROHS3 Compliant"))
        if "LM358P" in body:
            return httpx.Response(200, json=_dk_search_json("LM358P", "Texas Instruments", "Active", "ROHS3 Compliant"))
        return httpx.Response(200, json={"ExactMatches": [], "Products": []})

    client_dk = DigiKeyClient(client_id="cid", client_secret="sec", transport=httpx.MockTransport(dk_handler))
    dk_provider = DigiKeyLifecycleProvider(client=client_dk)
    svc = LifecycleService(provider=dk_provider, identity_resolver=IdentityResolver())

    prev_overrides = dict(app.dependency_overrides)
    prev_provider = provider_registry.get_provider("digikey") if "digikey" in provider_registry.list_providers() else None
    current_user_id = ["u-1"]

    async def _ov_db():
        async with factory() as s:
            yield s

    async def _ov_user():
        async with factory() as s:
            return await s.get(User, current_user_id[0])

    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "digikey")
    monkeypatch.setattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False)
    monkeypatch.setattr(settings, "BLOCK_EXTERNAL_APIS", True)
    set_force_offline_block(True)

    try:
        # 1. Direct chunking over service
        async with factory() as db:
            c1 = await svc.process_bom_lifecycle("bom-chunk", db, offset=0, limit=2)
            assert c1["chunk_start"] == 0
            assert c1["chunk_end"] == 2
            assert c1["total_unique_parts"] == 4  # bi-4 & bi-5 share (LM358P, TI)
            assert c1["has_more"] is True
            assert c1["next_offset"] == 2
            assert c1["summary"]["risk_assessments_refreshed"] == 0  # skipped on intermediate chunk!
            assert "BLM18AG102SN1D" in c1["transient_lifecycles"]
            tl1 = c1["transient_lifecycles"]["BLM18AG102SN1D"]
            assert tl1["rohs_status"] == "ROHS3 Compliant"
            assert tl1["bom_line_ids"] == ["bi-1"]

            c2 = await svc.process_bom_lifecycle("bom-chunk", db, offset=2, limit=2)
            assert c2["chunk_start"] == 2
            assert c2["chunk_end"] == 4
            assert c2["has_more"] is False
            assert c2["next_offset"] is None
            assert c2["summary"]["risk_assessments_refreshed"] == 5  # refreshed once at final chunk
            assert "LM358P" in c2["transient_lifecycles"]
            assert c2["transient_lifecycles"]["LM358P"]["bom_line_ids"] == ["bi-4", "bi-5"]

            # Historical Nexar row was NOT dirtied (updated_at unchanged!) and 0 DigiKey DB rows written
            pils = (await db.execute(select(PartIdentityLifecycle))).scalars().all()
            assert len(pils) == 1
            assert pils[0].provider == "nexar"
            assert pils[0].updated_at == orig_updated

        # 2. Test HTTP endpoint pagination + auth refresh + cross-user IDOR
        app.dependency_overrides[get_db] = _ov_db
        provider_registry.register_provider("digikey", dk_provider)

        with TestClient(app) as http:
            # Unauthenticated refresh rejected (401)
            assert http.post("/api/v1/auth/refresh").status_code == 401
            # Expired token refresh strictly rejected (401)
            expired_tok = create_access_token("u-1", expires_delta=timedelta(minutes=-5))
            assert http.post("/api/v1/auth/refresh", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401
            # Valid active token refresh returns new JWT
            valid_tok = create_access_token("u-1", expires_delta=timedelta(minutes=30))
            ref = http.post("/api/v1/auth/refresh", headers={"Authorization": f"Bearer {valid_tok}"})
            assert ref.status_code == 200
            new_tok = ref.json()["access_token"]
            assert http.get("/api/v1/users/me", headers={"Authorization": f"Bearer {new_tok}"}).status_code == 200

            # Cross-user IDOR on chunked batch returns 404
            tok_u2 = create_access_token("u-2", expires_delta=timedelta(minutes=30))
            assert http.post(
                "/api/v1/lifecycle/batch/bom-chunk?offset=0&limit=2",
                headers={"Authorization": f"Bearer {tok_u2}"},
            ).status_code == 404

            # Authorized chunked batch endpoint returns expected slice metadata
            r_chunk = http.post(
                "/api/v1/lifecycle/batch/bom-chunk?offset=0&limit=2",
                headers={"Authorization": f"Bearer {new_tok}"},
            )
            assert r_chunk.status_code == 200
            body = r_chunk.json()
            assert body["has_more"] is True
            assert body["next_offset"] == 2
            assert body["total_unique_parts"] == 4
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prev_overrides)
        if prev_provider is not None:
            provider_registry.register_provider("digikey", prev_provider)
        else:
            provider_registry.unregister("digikey")
            provider_registry.register_factory("digikey", provider_registry._create_digikey_provider)
        set_force_offline_block(True)
        await dk_provider.aclose()
        await engine.dispose()

    if prod_sha_before is not None:
        assert _sha256(prod_db) == prod_sha_before
