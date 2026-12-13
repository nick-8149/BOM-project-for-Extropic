from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List

from app.database import get_db
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import RiskAssessment, ReplacementCandidate, BOMItem
from app.schemas.risk import RiskAssessmentOut, ReplacementCandidateOut
from app.services.lifecycle.trust_policy import ensure_utc_datetime, normalize_provider_name
from app.services.replacement_engine import find_replacement_candidates
from app.services.risk_engine import _load_part_and_pil, evaluate_risk_components
from app.api.v1.deps import get_authorized_bom_item, get_current_user

router = APIRouter()

@router.get("/bom-item/{item_id}", response_model=RiskAssessmentOut)
async def get_item_risk(
    item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Retrieve risk breakdown score for a particular BOM line item (R-13)."""
    item = await get_authorized_bom_item(item_id, current_user, db)
    result = await db.execute(
        select(RiskAssessment).where(RiskAssessment.bom_item_id == item_id)
    )
    assessment = result.scalars().first()
    if not assessment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Risk assessment report not found for this item."
        )
    out = RiskAssessmentOut.model_validate(assessment)
    pil_record, part, id_resolved, id_status = await _load_part_and_pil(item, db)
    breakdown = evaluate_risk_components(
        item,
        part,
        pil_record,
        identity_resolved=id_resolved,
        identity_status=id_status,
    )
    out.catalog_confidence = breakdown.catalog_confidence
    out.identity_status = breakdown.identity_status
    out.compliance_evidence_status = breakdown.compliance_evidence_status
    out.risk_contributions = breakdown.risk_contributions
    if item.original_part_number:
        pil = pil_record
        if pil and pil.lookup_status == "SUCCESS" and pil.verification_status == "VERIFIED":
            prov = normalize_provider_name(pil.provider)
            out.evidence_provider = prov
            out.evidence_retrieved_at = ensure_utc_datetime(pil.retrieved_at)
            if prov == "nexar":
                out.risk_basis = "HISTORICAL_NEXAR_BASELINE"
                out.is_historical_evidence = True
            else:
                out.risk_basis = "CURRENT_VERIFIED"
                out.is_historical_evidence = False
        else:
            out.risk_basis = "UNVERIFIED_UNCERTAINTY"
            out.is_historical_evidence = False
    return out

@router.get("/replacements/{part_id}", response_model=List[ReplacementCandidateOut])
async def list_replacements(
    part_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Find pin-compatible, RoHS-compliant alternatives for a part (R-05)."""
    candidates = await find_replacement_candidates(part_id, db)
    
    # Map raw candidates dict to schemas
    results = []
    for c in candidates:
        results.append(ReplacementCandidateOut(
            id=f"rep-{c['replacement_part_id']}",
            original_part_id=part_id,
            replacement_part_id=c["replacement_part_id"],
            replacement_part_number=c["replacement_part_number"],
            replacement_description=c["replacement_description"],
            replacement_manufacturer=c["replacement_manufacturer"],
            reason=c["reason"],
            confidence_score=c["confidence_score"],
            action_taken="Suggested"
        ))
    return results
