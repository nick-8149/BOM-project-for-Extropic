"""
Step 9 Lifecycle Tests

Tests:
1. Gatekeeper — can_lookup_lifecycle enforces identity resolution
2. MockLifecycleProvider — deterministic results, source=MOCK, zero network calls
3. LifecycleService — gatekeeper integration with provider
4. Batch processing — eligible/blocked, persistence, idempotency
"""
import pytest
import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.identity.models import ResolvedPartIdentity
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.models import LifecycleData
from app.services.lifecycle.mock_provider import MockLifecycleProvider
from app.services.lifecycle.service import LifecycleService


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


# ─────────────────────────────────────────────────────────────────
# 1. GATEKEEPER TESTS
# ─────────────────────────────────────────────────────────────────

class TestGatekeeper:
    """Tests that can_lookup_lifecycle blocks unresolved/ambiguous identities."""

    def test_mpn_with_canonical_manufacturer_allowed(self):
        identity = _make_identity()
        assert IdentityResolver.can_lookup_lifecycle(identity) is True

    def test_ipn_without_mapping_blocked(self):
        identity = _make_identity(
            part_number="12345678",
            pn_type="IPN",
            mpn=None,
            status="REQUIRES_MPN_MAPPING"
        )
        assert IdentityResolver.can_lookup_lifecycle(identity) is False

    def test_draft_mapping_blocked(self):
        # DRAFT means resolution_status is still REQUIRES_MPN_MAPPING
        identity = _make_identity(
            part_number="12345678",
            pn_type="IPN",
            mpn=None,
            status="REQUIRES_MPN_MAPPING"
        )
        assert IdentityResolver.can_lookup_lifecycle(identity) is False

    def test_verified_mapping_allowed(self):
        identity = _make_identity(
            part_number="12345678",
            pn_type="IPN",
            mpn="RC0603FR-0710KL",
            status="RESOLVED",
            confidence=1.0,
            source="part_number_mapping_table"
        )
        assert IdentityResolver.can_lookup_lifecycle(identity) is True

    def test_ambiguous_manufacturer_blocked(self):
        identity = _make_identity(
            status="AMBIGUOUS",
            mfr_canonical=None,
            mpn=None
        )
        assert IdentityResolver.can_lookup_lifecycle(identity) is False

    def test_missing_manufacturer_blocked(self):
        identity = _make_identity(
            status="MISSING_DATA",
            mfr_canonical=None,
            mpn=None
        )
        assert IdentityResolver.can_lookup_lifecycle(identity) is False

    def test_missing_mpn_blocked(self):
        identity = _make_identity(
            mpn=None,
            status="RESOLVED"
        )
        assert IdentityResolver.can_lookup_lifecycle(identity) is False

    def test_missing_canonical_blocked(self):
        identity = _make_identity(
            mfr_canonical=None,
            status="RESOLVED"
        )
        assert IdentityResolver.can_lookup_lifecycle(identity) is False


# ─────────────────────────────────────────────────────────────────
# 2. MOCK PROVIDER TESTS
# ─────────────────────────────────────────────────────────────────

class TestMockProvider:
    """Tests that MockLifecycleProvider returns deterministic data."""

    @pytest.mark.asyncio
    async def test_known_part_active(self):
        provider = MockLifecycleProvider()
        data = await provider.lookup("YAGEO", "RC0603FR-0710KL")
        assert data is not None
        assert data.lifecycle_status == "ACTIVE"
        assert data.is_obsolete is False
        assert data.is_discontinued is False
        assert data.availability_status == "AVAILABLE"
        assert data.source == "MOCK"

    @pytest.mark.asyncio
    async def test_known_part_nrnd(self):
        provider = MockLifecycleProvider()
        data = await provider.lookup("MAXIM", "MAX232CPE+")
        assert data is not None
        assert data.lifecycle_status == "NRND"
        assert data.availability_status == "LIMITED"
        assert data.source == "MOCK"

    @pytest.mark.asyncio
    async def test_known_part_obsolete(self):
        provider = MockLifecycleProvider()
        data = await provider.lookup("TEST", "OBSOLETE-PART-1")
        assert data is not None
        assert data.lifecycle_status == "OBSOLETE"
        assert data.is_obsolete is True
        assert data.is_discontinued is True
        assert data.source == "MOCK"

    @pytest.mark.asyncio
    async def test_unknown_part_returns_unknown(self):
        provider = MockLifecycleProvider()
        data = await provider.lookup("UNKNOWN_MFR", "UNKNOWN-MPN-XYZ")
        assert data is not None
        assert data.lifecycle_status == "UNKNOWN"
        assert data.is_obsolete is False
        assert data.availability_status == "UNKNOWN"
        assert data.source == "MOCK"

    @pytest.mark.asyncio
    async def test_source_is_mock(self):
        provider = MockLifecycleProvider()
        assert provider.source_name == "MOCK"

    @pytest.mark.asyncio
    async def test_deterministic_results(self):
        """Calling the same MPN twice must produce the same lifecycle status."""
        provider = MockLifecycleProvider()
        data1 = await provider.lookup("YAGEO", "RC0603FR-0710KL")
        data2 = await provider.lookup("YAGEO", "RC0603FR-0710KL")
        assert data1.lifecycle_status == data2.lifecycle_status
        assert data1.is_obsolete == data2.is_obsolete


# ─────────────────────────────────────────────────────────────────
# 3. LIFECYCLE SERVICE TESTS
# ─────────────────────────────────────────────────────────────────

class TestLifecycleService:
    """Tests that LifecycleService correctly enforces gatekeeper before calling provider."""

    @pytest.mark.asyncio
    async def test_eligible_identity_calls_provider(self):
        provider = MockLifecycleProvider()
        resolver = IdentityResolver()
        service = LifecycleService(provider=provider, identity_resolver=resolver)

        identity = _make_identity()
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "SUCCESS"
        assert result["lifecycle_data"] is not None
        assert result["lifecycle_data"].source == "MOCK"

    @pytest.mark.asyncio
    async def test_blocked_identity_does_not_call_provider(self):
        mock_provider = AsyncMock(spec=MockLifecycleProvider)
        mock_provider.source_name = "MOCK"
        resolver = IdentityResolver()
        service = LifecycleService(provider=mock_provider, identity_resolver=resolver)

        identity = _make_identity(
            status="REQUIRES_MPN_MAPPING",
            mpn=None
        )
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "BLOCKED"
        assert result["lifecycle_data"] is None
        assert "mapping" in result["reason"].lower() or "required" in result["reason"].lower()
        # Provider should NOT have been called
        mock_provider.lookup.assert_not_called()

    @pytest.mark.asyncio
    async def test_provider_exception_becomes_failed(self):
        mock_provider = AsyncMock(spec=MockLifecycleProvider)
        mock_provider.source_name = "MOCK"
        mock_provider.lookup.side_effect = Exception("Connection timeout")
        resolver = IdentityResolver()
        service = LifecycleService(provider=mock_provider, identity_resolver=resolver)

        identity = _make_identity()
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "FAILED"
        assert "Connection timeout" in result["reason"]
        assert result["lifecycle_data"] is None

    @pytest.mark.asyncio
    async def test_success_result_has_correct_structure(self):
        provider = MockLifecycleProvider()
        resolver = IdentityResolver()
        service = LifecycleService(provider=provider, identity_resolver=resolver)

        identity = _make_identity()
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "SUCCESS"
        lc = result["lifecycle_data"]
        assert isinstance(lc, LifecycleData)
        assert lc.manufacturer == "YAGEO"
        assert lc.manufacturer_part_number == "RC0603FR-0710KL"
        assert isinstance(lc.retrieved_at, datetime)

    @pytest.mark.asyncio
    async def test_blocked_ambiguous_identity(self):
        provider = MockLifecycleProvider()
        resolver = IdentityResolver()
        service = LifecycleService(provider=provider, identity_resolver=resolver)

        identity = _make_identity(status="AMBIGUOUS", mfr_canonical=None, mpn=None)
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "BLOCKED"
        assert "ambiguous" in result["reason"].lower()

    @pytest.mark.asyncio
    async def test_blocked_missing_data_identity(self):
        provider = MockLifecycleProvider()
        resolver = IdentityResolver()
        service = LifecycleService(provider=provider, identity_resolver=resolver)

        identity = _make_identity(status="MISSING_DATA", mfr_canonical=None, mpn=None)
        result = await service.lookup_identity(identity)

        assert result["lookup_status"] == "BLOCKED"
        assert "missing" in result["reason"].lower()
