from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from datetime import datetime

from app.database import get_db
from app.api.v1.deps import get_current_user
from app.models.models import ReplacementCandidate
from app.services.ai.schemas import (
    AIAnalyzeRequest,
    AIExplainRequest,
    AIExplainResponse,
    AIReviewRequest,
    AIReviewResponse,
    HumanReplacementReviewRequest,
    HumanReplacementReviewResponse,
    VerifyReplaceRequest,
    VerifyReplaceResponse,
)
from app.services.ai.replacement_service import analyze_replacement, explain_replacement
from app.services.ai.verified_replacement_service import (
    record_human_replacement_review,
    verify_and_evaluate_replacements,
)

router = APIRouter()

@router.post("/ai-analyze/{part_id}")
async def run_ai_analysis(
    part_id: str,
    request: AIAnalyzeRequest,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """
    Trigger AI analysis for a specific part.
    This fetches candidates, sends real data to the AI, and persists the structured result.
    """
    result = await analyze_replacement(
        part_id=part_id,
        replacement_goal=request.replacement_goal,
        db=db
    )
    
    if result["error"]:
        # We might still have partial data, so we don't throw an HTTP error unless it's a hard fail
        pass
        
    return result


@router.post("/ai-explain", response_model=AIExplainResponse)
async def run_ai_explanation(
    request: AIExplainRequest,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """
    Ask the AI a specific question about the replacement analysis.
    Grounds the response in the actual part and candidate data.
    """
    result = await explain_replacement(
        part_id=request.part_id,
        question=request.question,
        analysis_context=request.analysis_context,
        db=db
    )
    return result


@router.post("/ai-review/{candidate_id}", response_model=AIReviewResponse)
async def submit_ai_review(
    candidate_id: str,
    request: AIReviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """
    Human-in-the-loop: Submit an engineering review decision for an AI candidate.
    """
    # Fetch the candidate
    result = await db.execute(
        select(ReplacementCandidate).where(ReplacementCandidate.id == candidate_id)
    )
    candidate = result.scalars().first()
    
    if not candidate:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Replacement candidate not found."
        )
        
    # Map API choices to DB action strings
    action_map = {
        "approved": "Accept",
        "rejected": "Reject",
        "needs_testing": "Manual Review",
    }
    
    candidate.action_taken = action_map.get(request.decision, request.decision)
    candidate.review_comments = request.comments
    candidate.reviewed_by = current_user.id
    candidate.review_timestamp = datetime.utcnow()
    
    await db.commit()
    await db.refresh(candidate)
    
    return candidate


@router.post("/ai-verify-replace/{part_id}", response_model=VerifyReplaceResponse)
async def run_verified_ai_replacement(
    part_id: str,
    request: VerifyReplaceRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Phase 9 explicit engineer-triggered workflow:
    - Generates candidate MPNs from sanitized customer-only catalog specs (never sends DigiKey data to Gemini).
    - Enforces strict IdentityResolver + DigiKey verification for every candidate.
    - Runs deterministic, SI-unit-normalized compatibility evaluation across component categories.
    - Enriches lifecycle/EOL/stock/cost transiently without persisting restricted DigiKey data.
    """
    result = await verify_and_evaluate_replacements(
        part_id=part_id,
        request=request,
        db=db,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Original component not found.",
        )
    return result


@router.post("/human-review", response_model=HumanReplacementReviewResponse)
async def submit_human_replacement_review(
    request: HumanReplacementReviewRequest,
    http_request: Request,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Record an explicit human engineering review decision in AuditLog.
    Requires explicit limitation acknowledgment before 'approved'.
    Never auto-modifies BOM items or persists restricted DigiKey specifications.
    """
    ip_addr = http_request.client.host if http_request.client else None
    try:
        return await record_human_replacement_review(
            request=request,
            user=current_user,
            db=db,
            ip_address=ip_addr,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
