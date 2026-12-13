import pytest
import json
import re

# Since this is a minimal step test without full db integration,
# we will just test the contracts via direct import or standard pytest.

from app.schemas.identity_resolution import IdentityResolutionSummary, IdentityResolutionRecord, IdentityResolutionListResponse, ManufacturerCandidate

def test_summary_contract():
    data = {
        "total_rows": 1026,
        "total_mpns": 583,
        "total_ipns": 406,
        "resolved": 295,
        "requires_mpn_mapping": 144,
        "ambiguous": 564,
        "missing_data": 23,
        "requires_manufacturer_review": 0
    }
    
    summary = IdentityResolutionSummary(**data)
    assert summary.total_rows == 1026
    assert summary.ambiguous == 564

def test_record_contract():
    data = {
        "id": "1",
        "internal_part_number": "120214406",
        "manufacturer_raw": "HELLERMANN(INDIA)",
        "manufacturers": [
            {
                "raw": "HELLERMANN(INDIA)",
                "canonical": "HELLERMANN(INDIA)",
                "status": "DISTINCT"
            }
        ],
        "part_classification": "IPN",
        "manufacturer_part_number": None,
        "resolution_status": "REQUIRES_MPN_MAPPING",
        "verification_status": "DRAFT",
        "mapping_id": "mapping-123",
        "lifecycle_lookup_allowed": False,
        "lifecycle_block_reason": "IDENTITY_NOT_VERIFIED"
    }
    
    record = IdentityResolutionRecord(**data)
    assert record.part_classification == "IPN"
    assert record.lifecycle_lookup_allowed is False
    assert record.resolution_status == "REQUIRES_MPN_MAPPING"
    assert len(record.manufacturers) == 1
    assert record.manufacturers[0].status == "DISTINCT"

def test_list_response_contract():
    data = {
        "items": [],
        "total": 1026,
        "page": 1,
        "page_size": 50,
        "has_next": True
    }
    resp = IdentityResolutionListResponse(**data)
    assert resp.total == 1026
    assert resp.has_next is True
