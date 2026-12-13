import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import datetime, date

from app.config import settings
from app.services.risk_engine import calculate_bom_item_risk
from app.models.models import BOMItem, Part, RiskAssessment, LifecycleInfo
from app.models.lifecycle import PartIdentityLifecycle


@pytest.mark.asyncio
async def test_risk_engine_prefers_verified_nexar_over_demo():
    """Verifies that risk engine prioritizes verified Nexar lifecycle data over seed/demo data."""
    mock_db = AsyncMock()

    # Part has demo data saying OBSOLETE
    demo_part = Part(id="part-1", part_number="SN74LVTH162245DL")
    demo_part.lifecycle_info = LifecycleInfo(
        lifecycle_status="OBSOLETE",
        source="seed/demo",
        years_to_eol=0.0
    )
    demo_part.compliance_info = None
    demo_part.suppliers = []

    # But PartIdentityLifecycle has verified Nexar record saying ACTIVE
    verified_pil = PartIdentityLifecycle(
        internal_part_number="SN74LVTH162245DL",
        provider="nexar",
        lookup_status="SUCCESS",
        verification_status="VERIFIED",
        match_type="EXACT_MATCH",
        lifecycle_status="ACTIVE",
        end_of_life_date=None
    )

    item = BOMItem(
        id="item-1",
        original_part_number="SN74LVTH162245DL",
        matched_part_id="part-1",
        confidence_score=100.0
    )

    async def mock_execute(query):
        mock_result = MagicMock()
        query_str = str(query)
        if "part_identity_lifecycle" in query_str:
            mock_result.scalars.return_value.first.return_value = verified_pil
        elif "parts" in query_str:
            mock_result.scalars.return_value.first.return_value = demo_part
        elif "risk_assessments" in query_str:
            mock_result.scalars.return_value.first.return_value = None
        return mock_result

    mock_db.execute = AsyncMock(side_effect=mock_execute)
    mock_db.add = MagicMock()
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    assessment = await calculate_bom_item_risk(item, mock_db)

    # ACTIVE lifecycle should have 0.0 lifecycle risk, not 100.0 from OBSOLETE demo data!
    assert assessment.lifecycle_risk == 0.0
    assert "verified Nexar" in assessment.notes
