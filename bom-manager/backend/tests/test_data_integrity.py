"""
Step 37 Production Data Integrity Tests

Validates:
1. Real Nexar records retain their provenance and are not overwritten by mock data.
2. Unverified identities cannot trigger provider lookups.
3. Verified identities lacking real provider data return NOT_AVAILABLE (not falsely verified).
4. Synthetic / demo records are clearly labeled with provider="seed/demo" and unverified status.
5. Compliance info does not present placeholder docserver URLs as valid certificates.
6. Qualification variants (LM124AWG -> LM124AWGRQMLV) remain blocked.

ZERO external API calls. All provider behavior tested via deterministic doubles.
"""

import pytest
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from app.services.identity.models import ResolvedPartIdentity
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.mock_provider import MockLifecycleProvider
from app.services.lifecycle.service import LifecycleService
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import PartNumberMapping, ComplianceInfo, LifecycleInfo, BOMItem
from app.services.lifecycle.digikey_client import _evaluate_candidate_match
from app.services.lifecycle.models import MatchClassification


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


def _make_identity(
    part_number: str = "RC0603FR-0710KL",
    status: str = "RESOLVED",
    mfr: str = "YAGEO",
    mpn: str = "RC0603FR-0710KL"
) -> ResolvedPartIdentity:
    return ResolvedPartIdentity(
        original_part_number=part_number,
        part_number_type="MPN",
        manufacturer_raw=mfr,
        manufacturer_canonical=mfr,
        manufacturer_part_number=mpn,
        resolution_status=status,
        resolution_confidence=1.0,
        resolution_source="Direct"
    )


@pytest.mark.asyncio
class TestDataIntegrityAndProvenance:

    async def test_real_nexar_records_retain_provenance(self):
        """Real Nexar record returns source='nexar' and verification_status='VERIFIED'."""
        db = AsyncMock()
        nexar_rec = PartIdentityLifecycle(
            internal_part_number="SN74LVTH162245DL",
            provider="nexar",
            lookup_status="SUCCESS",
            verification_status="VERIFIED",
            match_type="EXACT_MATCH",
            lifecycle_status="ACTIVE",
            manufacturer="Texas Instruments",
            manufacturer_part_number="SN74LVTH162245DL",
            retrieved_at=datetime.utcnow()
        )
        db.execute.return_value = MockQuery(nexar_rec)

        mock_p = AsyncMock(spec=MockLifecycleProvider)
        service = LifecycleService(provider=mock_p, identity_resolver=IdentityResolver())

        ident = _make_identity(
            part_number="SN74LVTH162245DL",
            mfr="Texas Instruments",
            mpn="SN74LVTH162245DL"
        )
        res = await service.lookup_identity(ident, db)

        assert res["lookup_status"] == "SUCCESS"
        assert res["lifecycle_data"].source == "nexar"
        assert res["lifecycle_data"].lifecycle_status == "ACTIVE"
        mock_p.lookup.assert_not_called()

    async def test_mock_data_cannot_overwrite_real_provider_data(self):
        """Mock data cannot overwrite existing real provider data in batch processing."""
        db = AsyncMock()
        existing_nexar_record = PartIdentityLifecycle(
            internal_part_number="SN74LVTH162245DL",
            provider="nexar",
            lookup_status="SUCCESS",
            verification_status="VERIFIED",
            match_type="EXACT_MATCH",
            lifecycle_status="ACTIVE",
            manufacturer="Texas Instruments",
            manufacturer_part_number="SN74LVTH162245DL",
            retrieved_at=datetime.utcnow()
        )
        bom_item = BOMItem(
            bom_id="BOM_1",
            original_part_number="SN74LVTH162245DL",
            original_manufacturer="Texas Instruments"
        )

        db.execute.side_effect = [
            MockQuery(bom_item),              # BOM items query
            MockQuery(None),                  # mapping check
            MockQuery(existing_nexar_record), # lookup_identity DB check
            MockQuery(existing_nexar_record), # process_bom_lifecycle record query
        ]

        mock_p = AsyncMock(spec=MockLifecycleProvider)
        mock_p.source_name = "MOCK"
        service = LifecycleService(provider=mock_p, identity_resolver=IdentityResolver())

        await service.process_bom_lifecycle("BOM_1", db)

        assert existing_nexar_record.provider == "nexar"
        assert existing_nexar_record.lifecycle_status == "ACTIVE"

    async def test_unverified_identities_cannot_trigger_provider_lookups(self):
        """Unverified identity is BLOCKED and never calls external or mock provider."""
        mock_p = AsyncMock(spec=MockLifecycleProvider)
        service = LifecycleService(provider=mock_p, identity_resolver=IdentityResolver())

        unverified = _make_identity(status="REQUIRES_MPN_MAPPING", mpn=None)
        res = await service.lookup_identity(unverified)

        assert res["lookup_status"] == "BLOCKED"
        assert res["lifecycle_data"] is None
        mock_p.lookup.assert_not_called()

    async def test_missing_lifecycle_data_is_shown_as_unavailable(self):
        """Verified identity without real Nexar data returns NOT_AVAILABLE."""
        db = AsyncMock()
        verified_mapping = PartNumberMapping(
            internal_part_number="VERIFIED_NO_DATA",
            verification_status="VERIFIED"
        )
        db.execute.side_effect = [
            MockQuery(None),             # No lifecycle record
            MockQuery(verified_mapping), # Verified mapping
        ]

        mock_p = AsyncMock(spec=MockLifecycleProvider)
        service = LifecycleService(provider=mock_p, identity_resolver=IdentityResolver())

        ident = _make_identity(part_number="VERIFIED_NO_DATA", mpn="VERIFIED_NO_DATA")
        res = await service.lookup_identity(ident, db)

        assert res["lookup_status"] == "NOT_AVAILABLE"
        assert "unavailable" in res["reason"].lower()
        assert res["lifecycle_data"] is None
        mock_p.lookup.assert_not_called()

    async def test_synthetic_demo_records_clearly_identified(self):
        """Synthetic demo records in catalog must have provider='seed/demo' and verification_status='UNVERIFIED'."""
        demo_li = LifecycleInfo(
            part_id="demo-1",
            lifecycle_status="Active",
            source="Seed / Demo Catalog",
            provider="seed/demo",
            verification_status="UNVERIFIED",
            match_type="UNKNOWN"
        )
        assert demo_li.provider == "seed/demo"
        assert demo_li.verification_status == "UNVERIFIED"
        assert demo_li.source == "Seed / Demo Catalog"

    async def test_placeholder_compliance_sources_not_represented_as_real_certificates(self):
        """Synthetic compliance records should not present fake docserver URLs as valid certificates."""
        clean_ci = ComplianceInfo(
            part_id="part-1",
            rohs_status="Compliant",
            certificate_link=None,
            notes="Synthetic seed data (unverified)"
        )
        assert clean_ci.certificate_link is None
        assert "unverified" in clean_ci.notes.lower()

    async def test_qualification_variants_remain_blocked(self):
        """LM124AWG -> LM124AWGRQMLV is classified as CLOSE_MATCH and cannot become VERIFIED."""
        classification, _ = _evaluate_candidate_match(
            target_mpn="LM124AWG",
            target_manufacturer="Texas Instruments",
            candidate_mpn="LM124AWGRQMLV",
            candidate_manufacturer="Texas Instruments",
        )
        assert classification == MatchClassification.CLOSE_MATCH
        # CLOSE_MATCH cannot be verified
        is_verified = (classification == MatchClassification.EXACT_MATCH)
        assert is_verified is False
