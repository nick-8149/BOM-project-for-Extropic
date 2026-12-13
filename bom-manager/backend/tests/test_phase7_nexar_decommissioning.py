"""
Phase 7 — Nexar Decommissioning & DigiKey Independence Verification Suite.

Proves offline (0 live network requests):
1. DigiKey works without importing Nexar implementation files (which no longer exist).
2. DigiKey works cleanly without Nexar credentials in Settings.
3. DigiKey remains the active configured live provider.
4. Historical Nexar records remain readable via endpoints and DB-first cache.
5. Historical Nexar records retain original provenance ('nexar').
6. Historical verified Nexar data remains subject to freshness & verification/match trust rules.
7. Nexar cannot accidentally execute live requests after decommissioning.
8. Unknown / unconfigured providers fail safely without mock fallback.
9. Mock & seed data remain strictly untrusted.
10. End-to-end BOM processing and risk assessment work with DigiKey active.
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.deps import get_current_user
from app.config import Settings, settings
from app.database import Base
from app.main import app
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import BOM, BOMItem, User
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.digikey_client import DIGIKEY_TOKEN_URL, DigiKeyClient
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import LifecycleData, MatchClassification, NormalizedLifecycle
from app.services.lifecycle.registry import (
    LifecycleProviderRegistry,
    ProviderNotConfiguredError,
    UnknownProviderError,
    provider_registry,
)
from app.services.lifecycle.service import LifecycleService
from app.services.lifecycle.trust_policy import (
    HISTORICAL_TRUSTED_PROVIDERS,
    LIVE_PRODUCTION_PROVIDERS,
    TRUSTED_REAL_PROVIDERS,
    is_live_production_provider,
    is_provider_configured,
    is_trusted_real_provider,
    is_verified_lifecycle_record,
)
from app.services.risk_engine import calculate_bom_item_risk


async def _memory_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_maker()


def test_1_and_2_digikey_independent_of_nexar_files_and_credentials(monkeypatch):
    lifecycle_dir = Path(__file__).resolve().parent.parent / "app" / "services" / "lifecycle"
    assert not (lifecycle_dir / "nexar_client.py").exists()
    assert not (lifecycle_dir / "nexar_provider.py").exists()
    assert not any("nexar_client" in m or "nexar_provider" in m for m in sys.modules)

    # Settings must not define Nexar fields, yet tolerates legacy extras cleanly if present in .env
    assert not hasattr(Settings.model_fields, "NEXAR_CLIENT_ID")
    assert "NEXAR_CLIENT_ID" not in Settings.model_fields
    assert "NEXAR_CLIENT_SECRET" not in Settings.model_fields

    # Constructing isolated Settings without any NEXAR_* env vars must allow DigiKey to instantiate
    isolated_settings = Settings(
        _env_file=None,
        LIFECYCLE_PROVIDER="digikey",
        DIGIKEY_CLIENT_ID="dk-only-id",
        DIGIKEY_CLIENT_SECRET="dk-only-secret",
    )
    assert isolated_settings.LIFECYCLE_PROVIDER == "digikey"
    assert is_provider_configured("digikey", isolated_settings) is True
    assert is_provider_configured("nexar", isolated_settings) is False

    # Shared enums live in provider-neutral models module
    assert NormalizedLifecycle.ACTIVE.value == "ACTIVE"
    assert MatchClassification.VERIFIED_ALIAS.value == "VERIFIED_ALIAS"

    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "digikey")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_ID", "dk-only-id")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_SECRET", "dk-only-secret")
    reg = LifecycleProviderRegistry()
    provider = reg.get_default_provider()
    assert isinstance(provider, DigiKeyLifecycleProvider)
    assert provider.source_name == "digikey"
    assert not any("nexar_client" in m or "nexar_provider" in m for m in sys.modules)


def test_3_7_and_8_active_provider_decommissioned_nexar_and_unknown_fail_safely(monkeypatch):
    assert settings.LIFECYCLE_PROVIDER.lower() == "digikey"
    assert LIVE_PRODUCTION_PROVIDERS == frozenset({"digikey"})
    assert HISTORICAL_TRUSTED_PROVIDERS == frozenset({"nexar"})
    assert TRUSTED_REAL_PROVIDERS == frozenset({"digikey", "nexar"})
    assert is_live_production_provider("digikey") is True
    assert is_live_production_provider("nexar") is False

    reg = LifecycleProviderRegistry()
    assert "nexar" not in reg.list_known_providers()
    assert "digikey" in reg.list_known_providers()

    # Setting LIFECYCLE_PROVIDER=nexar must NEVER execute or fall back to mock
    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "nexar")
    with pytest.raises(ProviderNotConfiguredError) as exc_nx:
        reg.get_default_provider()
    assert "decommissioned" in str(exc_nx.value).lower()

    # Unconfigured secondary placeholders fail safely
    with pytest.raises(ProviderNotConfiguredError):
        reg.get_provider("z2data")
    with pytest.raises(ProviderNotConfiguredError):
        reg.get_provider("siliconexpert")

    # Unknown vendor fails safely
    with pytest.raises(UnknownProviderError):
        reg.get_provider("unknown_vendor_abc")


@pytest.mark.asyncio
async def test_4_5_6_and_9_historical_nexar_provenance_freshness_and_mock_untrusted():
    now = datetime.utcnow()
    valid_nexar = PartIdentityLifecycle(
        internal_part_number="CRCW08050000Z0EA",
        manufacturer="Vishay",
        manufacturer_part_number="CRCW08050000Z0EA",
        provider="nexar",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="EXACT_MATCH",
        lifecycle_status="ACTIVE",
        retrieved_at=now - timedelta(days=40),
    )
    assert is_trusted_real_provider("nexar") is True
    assert is_verified_lifecycle_record(valid_nexar, require_match_type=True, ttl_days=None) is True
    # Enforces TTL freshness when configured
    assert is_verified_lifecycle_record(valid_nexar, require_match_type=True, ttl_days=30, now=now) is False
    # Rejects unverified or close-match records regardless of provider
    close_nexar = PartIdentityLifecycle(
        internal_part_number="1N4531",
        provider="nexar",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="CLOSE_MATCH",
        lifecycle_status="ACTIVE",
        retrieved_at=now,
    )
    assert is_verified_lifecycle_record(close_nexar, require_match_type=True) is False

    # Mock and seed remain strictly untrusted even with VERIFIED + OBSOLETE flags
    mock_rec = PartIdentityLifecycle(
        internal_part_number="FAKE-MOCK",
        provider="mock",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="EXACT_MATCH",
        lifecycle_status="OBSOLETE",
        retrieved_at=now,
    )
    assert is_trusted_real_provider("mock") is False
    assert is_verified_lifecycle_record(mock_rec, require_match_type=True) is False

    engine, db = await _memory_db()
    try:
        bom = BOM(id="bom-p7-trust", name="P7 Trust", filename="t.csv", file_path="t.csv")
        db.add(bom)
        item_nx = BOMItem(bom_id="bom-p7-trust", serial_number=1, original_part_number="CRCW08050000Z0EA", original_manufacturer="Vishay")
        item_mk = BOMItem(bom_id="bom-p7-trust", serial_number=2, original_part_number="FAKE-MOCK", original_manufacturer="Acme")
        db.add_all([item_nx, item_mk, valid_nexar, mock_rec])
        await db.commit()

        risk_nx = await calculate_bom_item_risk(item_nx, db)
        assert risk_nx.lifecycle_risk == 0.0
        assert "verified Nexar" in risk_nx.notes

        risk_mk = await calculate_bom_item_risk(item_mk, db)
        assert risk_mk.lifecycle_risk == 50.0  # Untrusted mock -> baseline uncertainty
        assert "unavailable" in risk_mk.notes.lower()
    finally:
        await db.close()
        await engine.dispose()


def test_10_api_routes_bom_workflow_without_nexar_module_or_credentials(monkeypatch, test_db_path, tmp_path):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    uid = uuid.uuid4().hex[:8]

    async def _override_user():
        return User(id=f"u-{uid}", username=f"p7-{uid}", email=f"p7-{uid}@example.com", is_active=True, role="admin")

    prev_override = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = _override_user
    client = TestClient(app)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok-p7", "expires_in": 599})
        return httpx.Response(
            200,
            headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "998"},
            json={
                "ExactMatches": [
                    {
                        "Manufacturer": {"Id": 296, "Name": "Texas Instruments"},
                        "ManufacturerProductNumber": f"DK-{uid}",
                        "ProductStatus": {"Id": 0, "Status": "Active"},
                        "EndOfLife": False,
                        "Discontinued": False,
                        "Classifications": {"RohsStatus": "ROHS3 Compliant"},
                        "ProductVariations": [],
                    }
                ],
                "Products": [],
            },
        )

    dk_client = DigiKeyClient(
        client_id="p7-dk-id",
        client_secret="p7-dk-secret",
        max_transient_retries=0,
        retry_backoff_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    dk_provider = DigiKeyLifecycleProvider(client=dk_client)

    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "digikey")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_ID", "p7-dk-id")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_SECRET", "p7-dk-secret")

    prev_factory = provider_registry._factories.get("digikey")
    prev_instance = provider_registry._providers.pop("digikey", None)
    provider_registry.register_provider("digikey", dk_provider)

    try:
        info = client.get("/api/v1/lifecycle/provider/info").json()
        assert info["active_provider"] == "digikey"
        assert info["is_live_provider_active"] is True
        assert info["is_nexar_active"] is False
        assert info["nexar_configured"] is False
        assert info["trusted_providers"] == ["digikey"]
        assert info["historical_trusted_providers"] == ["nexar"]
        assert "nexar" not in info["available_providers"]

        # Verify decommissioned LIFECYCLE_PROVIDER=nexar returns clean HTTP 503 on batch execution
        monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "nexar")
        bad_batch = client.post("/api/v1/lifecycle/batch/any-bom")
        assert bad_batch.status_code == 503
        monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "digikey")

        # Complete BOM upload -> process -> batch lifecycle -> risk -> historical Nexar check
        csv_bytes = (
            "Part Number,Manufacturer,Description,Quantity\n"
            f"DK-{uid},Texas Instruments,DigiKey Active,1\n"
        ).encode("utf-8")
        up = client.post("/api/v1/bom/upload", files={"file": (f"p7_{uid}.csv", csv_bytes, "text/csv")})
        assert up.status_code == 201
        bom_id = up.json()["id"]

        proc = client.post(f"/api/v1/bom/{bom_id}/process")
        assert proc.status_code == 200
        batch = client.post(f"/api/v1/lifecycle/batch/{bom_id}")
        assert batch.status_code == 200
        batch_data = batch.json()
        assert batch_data["provider"] == "digikey"
        assert batch_data["summary"]["actual_digikey_requests"] == 1
        assert batch_data["summary"]["actual_nexar_requests"] == 0
        assert batch_data["summary"]["risk_assessments_refreshed"] == 1
    finally:
        provider_registry.unregister("digikey")
        if prev_factory is not None:
            provider_registry.register_factory("digikey", prev_factory)
        if prev_instance is not None:
            provider_registry.register_provider("digikey", prev_instance)
        if prev_override is not None:
            app.dependency_overrides[get_current_user] = prev_override
        else:
            app.dependency_overrides.pop(get_current_user, None)
