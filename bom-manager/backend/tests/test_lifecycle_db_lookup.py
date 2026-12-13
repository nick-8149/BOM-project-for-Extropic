import pytest
from unittest.mock import AsyncMock, MagicMock
from app.services.lifecycle.service import LifecycleService
from app.services.identity.resolver import IdentityResolver
from app.services.identity.models import ResolvedPartIdentity
from app.services.lifecycle.mock_provider import MockLifecycleProvider
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import PartNumberMapping
from datetime import datetime

class MockQuery:
    def __init__(self, record):
        self.record = record
    def scalars(self):
        return self
    def first(self):
        return self.record

@pytest.mark.asyncio
class TestLifecycleDbLookup:

    async def test_real_nexar_record_returned(self):
        """1. Persisted real Nexar record is returned without external API call."""
        db = AsyncMock()
        mock_record = PartIdentityLifecycle(
            internal_part_number="PN1",
            provider="nexar",
            lookup_status="SUCCESS",
            verification_status="VERIFIED",
            match_type="EXACT_MATCH",
            lifecycle_status="ACTIVE",
            manufacturer="Texas Instruments",
            manufacturer_part_number="PN1",
            retrieved_at=datetime.utcnow()
        )
        db.execute.return_value = MockQuery(mock_record)

        mock_provider = AsyncMock(spec=MockLifecycleProvider)
        service = LifecycleService(provider=mock_provider, identity_resolver=IdentityResolver())

        identity = ResolvedPartIdentity(
            original_part_number="PN1",
            part_number_type="MPN",
            manufacturer_raw="Texas Instruments",
            resolution_source="SYSTEM",
            resolution_status="RESOLVED",
            manufacturer_part_number="PN1",
            manufacturer_canonical="Texas Instruments",
            is_manufacturer_canonical=True
        )

        result = await service.lookup_identity(identity, db)
        
        assert result["lookup_status"] == "SUCCESS"
        assert result["lifecycle_data"].source == "nexar"
        assert result["lifecycle_data"].lifecycle_status == "ACTIVE"
        assert result["lifecycle_data"].manufacturer == "Texas Instruments"
        
        # Verify provider was NOT called
        mock_provider.lookup.assert_not_called()

    async def test_verified_alias_record_returned(self):
        """2. VERIFIED_ALIAS real record is returned without external API call."""
        db = AsyncMock()
        mock_record = PartIdentityLifecycle(
            internal_part_number="1N4531",
            provider="nexar",
            lookup_status="SUCCESS",
            verification_status="VERIFIED",
            match_type="VERIFIED_ALIAS",
            lifecycle_status="OBSOLETE",
            manufacturer="Nexperia",
            manufacturer_part_number="1N4531",
            retrieved_at=datetime.utcnow()
        )
        db.execute.return_value = MockQuery(mock_record)

        mock_provider = AsyncMock(spec=MockLifecycleProvider)
        service = LifecycleService(provider=mock_provider, identity_resolver=IdentityResolver())

        identity = ResolvedPartIdentity(
            original_part_number="1N4531",
            part_number_type="MPN",
            manufacturer_raw="Nexperia",
            resolution_source="SYSTEM",
            resolution_status="RESOLVED",
            manufacturer_part_number="1N4531",
            manufacturer_canonical="Nexperia",
            is_manufacturer_canonical=True
        )

        result = await service.lookup_identity(identity, db)
        
        assert result["lookup_status"] == "SUCCESS"
        assert result["lifecycle_data"].source == "nexar"
        assert result["lifecycle_data"].lifecycle_status == "OBSOLETE"
        mock_provider.lookup.assert_not_called()

    async def test_verified_identity_no_record_returns_not_available(self):
        """3. VERIFIED identity with no real lifecycle record returns NOT_AVAILABLE."""
        db = AsyncMock()
        # Side effect: first execute is lifecycle check (returns None), second is mapping check (returns VERIFIED)
        mock_mapping = PartNumberMapping(internal_part_number="PN2", verification_status="VERIFIED")
        
        db.execute.side_effect = [
            MockQuery(None), # No lifecycle record
            MockQuery(mock_mapping) # But mapping is verified
        ]

        mock_provider = AsyncMock(spec=MockLifecycleProvider)
        service = LifecycleService(provider=mock_provider, identity_resolver=IdentityResolver())

        identity = ResolvedPartIdentity(
            original_part_number="PN2",
            part_number_type="MPN",
            manufacturer_raw="Texas Instruments",
            resolution_source="SYSTEM",
            resolution_status="RESOLVED",
            manufacturer_part_number="PN2",
            manufacturer_canonical="Texas Instruments",
            is_manufacturer_canonical=True
        )

        result = await service.lookup_identity(identity, db)
        
        assert result["lookup_status"] == "NOT_AVAILABLE"
        assert result["reason"] == "Real verified lifecycle data is unavailable for this verified identity."
        assert result["lifecycle_data"] is None
        mock_provider.lookup.assert_not_called()
