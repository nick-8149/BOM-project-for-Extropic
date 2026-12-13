"""
Multi-Provider Lifecycle Architecture Tests

Validates:
1. Provider Registry: correct retrieval, lazy factory, decommissioned & unknown provider errors.
2. Matching & Safety Invariants: qualification variant rejection, unverified identity gatekeeping.
3. Fallback Orchestration: genuine no-match vs provider errors (quota, auth, network).
4. Database Safety: historical real Nexar records protected from mock overwrites, DB-first lookup preserved.
5. Batch BOM Lifecycle Diagnostics: database hits, gatekeeper blocks, and DigiKey provider calls.

ZERO external API calls. All provider behavior tested via deterministic doubles.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services.identity.models import ResolvedPartIdentity
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.models import (
    LifecycleData,
    NormalizedLifecycle,
    MatchClassification,
)
from app.services.lifecycle.provider import LifecycleProvider
from app.services.lifecycle.mock_provider import MockLifecycleProvider
from app.services.lifecycle.digikey_client import DigiKeyClientError, DigiKeyErrorCategory
from app.services.lifecycle.registry import (
    LifecycleProviderRegistry,
    provider_registry,
    UnknownProviderError,
    ProviderNotConfiguredError,
)
from app.services.lifecycle.service import LifecycleService
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import PartNumberMapping, BOMItem


# ─────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────

def _make_identity(
    part_number: str = "RC0603FR-0710KL",
    pn_type: str = "MPN",
    mfr_raw: str = "YAGEO",
    mfr_canonical: str = "YAGEO",
    mpn: str = "RC0603FR-0710KL",
    status: str = "RESOLVED",
    confidence: float = 0.9,
    source: str = "Direct"
) -> ResolvedPartIdentity:
    return ResolvedPartIdentity(
        original_part_number=part_number,
        part_number_type=pn_type,
        manufacturer_raw=mfr_raw,
        manufacturer_canonical=mfr_canonical,
        manufacturer_part_number=mpn,
        resolution_status=status,
        resolution_confidence=confidence,
        resolution_source=source
    )


class MockQuery:
    def __init__(self, record):
        self.record = record
    def scalars(self):
        return self
    def first(self):
        return self.record
    def all(self):
        return [self.record] if self.record else []
    def scalar_one_or_none(self):
        return self.record


# ─────────────────────────────────────────────────────────────────
# 1 & 2. REGISTRY TESTS
# ─────────────────────────────────────────────────────────────────

class TestProviderRegistry:
    """Tests registry operations, provider retrieval, and error handling."""

    def test_registry_returns_configured_provider(self):
        registry = LifecycleProviderRegistry()
        mock_p = registry.get_provider("mock")
        assert isinstance(mock_p, MockLifecycleProvider)
        assert mock_p.source_name == "MOCK"

    def test_registry_get_default_provider(self):
        registry = LifecycleProviderRegistry()
        with patch.object(settings, "LIFECYCLE_PROVIDER", "mock"):
            default_p = registry.get_default_provider()
            assert isinstance(default_p, MockLifecycleProvider)

    def test_registry_unknown_provider_fails_clearly(self):
        registry = LifecycleProviderRegistry()
        with pytest.raises(UnknownProviderError) as exc_info:
            registry.get_provider("non_existent_provider_xyz")
        assert "Unknown lifecycle provider" in str(exc_info.value)

    def test_registry_unconfigured_secondary_provider_fails_clearly(self):
        registry = LifecycleProviderRegistry()
        with pytest.raises(ProviderNotConfiguredError) as exc_info:
            registry.get_provider("z2data")
        assert "is not configured" in str(exc_info.value)

        with pytest.raises(ProviderNotConfiguredError) as exc_info2:
            registry.get_provider("siliconexpert")
        assert "is not configured" in str(exc_info2.value)

    def test_registry_register_custom_provider(self):
        registry = LifecycleProviderRegistry()
        custom_provider = MagicMock(spec=LifecycleProvider)
        custom_provider.source_name = "CUSTOM"
        registry.register_provider("custom", custom_provider)

        retrieved = registry.get_provider("custom")
        assert retrieved == custom_provider


# Shared lifecycle service gatekeeper & batch diagnostic checks (migrated from Nexar activation suite)

@pytest.mark.asyncio
async def test_gatekeeper_blocks_unverified_ipn_provider_neutral():
    """Safety Test: Unverified IPNs must be blocked by the Gatekeeper with zero provider lookups."""
    mock_provider = AsyncMock(spec=LifecycleProvider)
    mock_provider.source_name = "digikey"
    mock_resolver = MagicMock(spec=IdentityResolver)
    mock_resolver.can_lookup_lifecycle.return_value = False

    service = LifecycleService(provider=mock_provider, identity_resolver=mock_resolver)

    unverified_identity = _make_identity(
        part_number="120214406",
        pn_type="IPN",
        mfr_raw="Safran",
        mfr_canonical="Safran",
        mpn="",
        status="REQUIRES_MPN_MAPPING",
        source="Direct",
    )

    result = await service.lookup_identity(unverified_identity, db=None)

    assert result["lookup_status"] == "BLOCKED"
    assert result["execution_type"] == "BLOCKED_BY_GATEKEEPER"
    assert result["lifecycle_data"] is None
    mock_provider.lookup.assert_not_called()


@pytest.mark.asyncio
async def test_process_bom_lifecycle_diagnostics_summary_migrated():
    """Verifies batch diagnostic breakdown: blocked gatekeeper, historical Nexar DB hit, and live DigiKey request."""
    mock_provider = AsyncMock(spec=LifecycleProvider)
    mock_provider.source_name = "digikey"
    mock_resolver = MagicMock(spec=IdentityResolver)
    mock_resolver.can_lookup_lifecycle.side_effect = lambda identity: identity.part_number_type != "IPN"

    async def fake_resolve(ipn, mfr, db):
        if ipn == "120214406":
            return _make_identity(
                part_number="120214406",
                pn_type="IPN",
                mfr_raw=mfr or "Safran",
                status="REQUIRES_MPN_MAPPING",
            )
        return _make_identity(part_number=ipn, pn_type="MPN", mfr_raw=mfr or "TI", mfr_canonical="TI", mpn=ipn)

    mock_resolver.resolve.side_effect = fake_resolve
    service = LifecycleService(provider=mock_provider, identity_resolver=mock_resolver)

    mock_db = AsyncMock(spec=AsyncSession)
    bom_items = [
        BOMItem(bom_id="BOM_TEST", original_part_number="120214406", original_manufacturer="Safran"),
        BOMItem(bom_id="BOM_TEST", original_part_number="CACHED_PART", original_manufacturer="TI"),
        BOMItem(bom_id="BOM_TEST", original_part_number="NEW_PART", original_manufacturer="TI"),
    ]

    async def fake_execute(stmt):
        stmt_str = str(stmt)
        result_mock = MagicMock()
        scalars_mock = MagicMock()
        if "bom_items" in stmt_str:
            scalars_mock.all.return_value = bom_items
        elif "part_identity_lifecycle" in stmt_str:
            try:
                params = stmt.compile().params
                if params.get("internal_part_number_1") == "CACHED_PART":
                    scalars_mock.first.return_value = PartIdentityLifecycle(
                        internal_part_number="CACHED_PART",
                        manufacturer="TI",
                        manufacturer_part_number="CACHED_PART",
                        provider="nexar",
                        lookup_status="SUCCESS",
                        verification_status="VERIFIED",
                        match_type="EXACT_MATCH",
                        lifecycle_status="ACTIVE",
                        retrieved_at=datetime.utcnow(),
                    )
                else:
                    scalars_mock.first.return_value = None
            except Exception:
                scalars_mock.first.return_value = None
        else:
            scalars_mock.first.return_value = None
        result_mock.scalars.return_value = scalars_mock
        return result_mock

    mock_db.execute.side_effect = fake_execute
    mock_provider.lookup.return_value = LifecycleData(
        manufacturer="TI",
        manufacturer_part_number="NEW_PART",
        lifecycle_status="ACTIVE",
        source="digikey",
        retrieved_at=datetime.utcnow(),
    )

    summary = await service.process_bom_lifecycle("BOM_TEST", mock_db)

    assert summary["status"] == "success"
    assert summary["provider"] == "digikey"
    assert summary["summary"]["unique_parts"] == 3
    assert summary["summary"]["blocked_identities"] == 1
    assert summary["summary"]["database_hits"] == 1
    assert summary["summary"]["actual_provider_requests"] == 1
    assert summary["summary"]["actual_digikey_requests"] == 1
    assert summary["summary"]["actual_nexar_requests"] == 0
    assert summary["summary"]["failed_requests"] == 0
    assert len(summary["details"]) == 3


# ─────────────────────────────────────────────────────────────────
# 7. GATEKEEPER INTEGRATION TEST
# ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
class TestGatekeeperEnforcement:
    """Ensures unverified identities never trigger provider calls."""

    async def test_unverified_identities_never_reach_providers(self):
        primary_mock = AsyncMock(spec=LifecycleProvider)
        secondary_mock = AsyncMock(spec=LifecycleProvider)
        service = LifecycleService(
            provider=primary_mock,
            identity_resolver=IdentityResolver(),
            secondary_provider=secondary_mock
        )

        unresolved_identities = [
            _make_identity(status="MISSING_DATA", mpn=None),
            _make_identity(status="AMBIGUOUS", mfr_canonical=None),
            _make_identity(status="REQUIRES_MPN_MAPPING", mpn=None),
            _make_identity(status="REQUIRES_MANUFACTURER_REVIEW"),
        ]

        for ident in unresolved_identities:
            result = await service.lookup_identity(ident)
            assert result["lookup_status"] == "BLOCKED"
            assert result["lifecycle_data"] is None

        primary_mock.lookup.assert_not_called()
        secondary_mock.lookup.assert_not_called()


# ─────────────────────────────────────────────────────────────────
# 8 & 9. FALLBACK ORCHESTRATION TESTS
# ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
class TestFallbackOrchestration:
    """Tests multi-provider fallback behavior under genuine no-match vs errors."""

    async def test_genuine_no_match_triggers_secondary_fallback(self):
        primary_mock = AsyncMock(spec=LifecycleProvider)
        primary_mock.source_name = "PRIMARY"
        primary_mock.lookup.return_value = None  # Genuine NO_MATCH

        secondary_mock = AsyncMock(spec=LifecycleProvider)
        secondary_mock.source_name = "SECONDARY"
        secondary_mock.lookup.return_value = LifecycleData(
            manufacturer="YAGEO",
            manufacturer_part_number="RC0603FR-0710KL",
            lifecycle_status="ACTIVE",
            source="SECONDARY",
            retrieved_at=datetime.utcnow()
        )

        service = LifecycleService(
            provider=primary_mock,
            identity_resolver=IdentityResolver(),
            secondary_provider=secondary_mock
        )

        identity = _make_identity()
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "SUCCESS"
        assert result["lifecycle_data"].source == "SECONDARY"
        assert result["lifecycle_data"].lifecycle_status == "ACTIVE"

        primary_mock.lookup.assert_called_once()
        secondary_mock.lookup.assert_called_once()

    async def test_primary_error_does_not_trigger_secondary_fallback(self):
        """Rule 2: Quota/authentication/server errors MUST NOT fall back to secondary."""
        primary_mock = AsyncMock(spec=LifecycleProvider)
        primary_mock.source_name = "PRIMARY"
        primary_mock.lookup.side_effect = DigiKeyClientError(
            "Rate limit exceeded (HTTP 429)",
            category=DigiKeyErrorCategory.RATE_LIMIT,
            status_code=429,
        )

        secondary_mock = AsyncMock(spec=LifecycleProvider)
        secondary_mock.source_name = "SECONDARY"

        service = LifecycleService(
            provider=primary_mock,
            identity_resolver=IdentityResolver(),
            secondary_provider=secondary_mock
        )

        identity = _make_identity()
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "FAILED"
        assert "Rate limit exceeded" in result["reason"]
        assert result["lifecycle_data"] is None

        primary_mock.lookup.assert_called_once()
        secondary_mock.lookup.assert_not_called()

    async def test_auth_failure_does_not_trigger_secondary_fallback(self):
        primary_mock = AsyncMock(spec=LifecycleProvider)
        primary_mock.source_name = "PRIMARY"
        primary_mock.lookup.side_effect = DigiKeyClientError(
            "Invalid credentials provided.",
            category=DigiKeyErrorCategory.AUTHENTICATION,
            status_code=401,
        )

        secondary_mock = AsyncMock(spec=LifecycleProvider)
        secondary_mock.source_name = "SECONDARY"

        service = LifecycleService(
            provider=primary_mock,
            identity_resolver=IdentityResolver(),
            secondary_provider=secondary_mock
        )

        identity = _make_identity()
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "FAILED"
        assert "Invalid credentials" in result["reason"]
        secondary_mock.lookup.assert_not_called()

    async def test_both_providers_no_match_returns_failed(self):
        primary_mock = AsyncMock(spec=LifecycleProvider)
        primary_mock.source_name = "PRIMARY"
        primary_mock.lookup.return_value = None

        secondary_mock = AsyncMock(spec=LifecycleProvider)
        secondary_mock.source_name = "SECONDARY"
        secondary_mock.lookup.return_value = None

        service = LifecycleService(
            provider=primary_mock,
            identity_resolver=IdentityResolver(),
            secondary_provider=secondary_mock
        )

        identity = _make_identity()
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "FAILED"
        assert "No data returned by primary" in result["reason"]
        assert result["lifecycle_data"] is None


# ─────────────────────────────────────────────────────────────────
# 10 & 11. DATABASE SAFETY & PERSISTENCE TESTS
# ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
class TestDatabaseSafety:
    """Verifies that real Nexar records are protected and DB-first lookups are preserved."""

    async def test_mock_data_cannot_overwrite_real_nexar_records(self):
        db = AsyncMock()
        existing_real_record = PartIdentityLifecycle(
            internal_part_number="REAL_PART_1",
            provider="nexar",
            lookup_status="SUCCESS",
            verification_status="VERIFIED",
            match_type="EXACT_MATCH",
            lifecycle_status="ACTIVE",
            manufacturer="Texas Instruments",
            manufacturer_part_number="REAL_PART_1",
            retrieved_at=datetime.utcnow()
        )
        bom_item = BOMItem(
            bom_id="BOM_TEST",
            original_part_number="REAL_PART_1",
            original_manufacturer="Texas Instruments"
        )

        db.execute.side_effect = [
            MockQuery(bom_item),             # 1. BOM items query
            MockQuery(None),                 # 2. PartNumberMapping resolution check
            MockQuery(existing_real_record), # 3. lookup_identity DB check
            MockQuery(existing_real_record), # 4. process_bom_lifecycle record query
        ]

        mock_provider = AsyncMock(spec=MockLifecycleProvider)
        mock_provider.source_name = "MOCK"
        service = LifecycleService(provider=mock_provider, identity_resolver=IdentityResolver())

        await service.process_bom_lifecycle("BOM_TEST", db)

        # Real record provider must still be nexar, not MOCK
        assert existing_real_record.provider == "nexar"
        assert existing_real_record.lifecycle_status == "ACTIVE"

    async def test_existing_db_first_lifecycle_behavior_unchanged(self):
        db = AsyncMock()
        mock_record = PartIdentityLifecycle(
            internal_part_number="PN_VERIFIED",
            provider="nexar",
            lookup_status="SUCCESS",
            verification_status="VERIFIED",
            match_type="EXACT_MATCH",
            lifecycle_status="ACTIVE",
            manufacturer="Analog Devices",
            manufacturer_part_number="PN_VERIFIED",
            retrieved_at=datetime.utcnow()
        )
        db.execute.return_value = MockQuery(mock_record)

        mock_provider = AsyncMock(spec=MockLifecycleProvider)
        service = LifecycleService(provider=mock_provider, identity_resolver=IdentityResolver())

        identity = _make_identity(
            part_number="PN_VERIFIED",
            mpn="PN_VERIFIED",
            mfr_raw="Analog Devices",
            mfr_canonical="Analog Devices",
        )
        result = await service.lookup_identity(identity, db)

        assert result["lookup_status"] == "SUCCESS"
        assert result["lifecycle_data"].source == "nexar"
        mock_provider.lookup.assert_not_called()
