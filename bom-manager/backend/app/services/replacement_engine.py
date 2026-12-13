from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from typing import List, Dict, Any

from app.models.models import Part, PartManufacturer, ReplacementCandidate, ComplianceInfo, LifecycleInfo
from app.services.compliance_policy import resolve_compliance_record
from rapidfuzz import fuzz, process as rf_process

async def find_replacement_candidates(
    part_id: str,
    db: AsyncSession
) -> List[Dict[str, Any]]:
    """
    Search database for pin-compatible replacement components (R-05).
    Filters replacements by matching the original part's package type,
    ensures they are RoHS compliant, and ranks them by descriptive similarity.
    """
    candidates = []

    # 1. Fetch original part details
    original_result = await db.execute(
        select(Part)
        .options(selectinload(Part.compliance_info))
        .where(Part.id == part_id)
    )
    orig_part = original_result.scalars().first()
    if not orig_part or not orig_part.package_type:
        return []

    # 2. Query potential candidates in same category + package type
    potential_result = await db.execute(
        select(Part)
        .options(
            selectinload(Part.compliance_info),
            selectinload(Part.lifecycle_info),
            selectinload(Part.manufacturers).selectinload(PartManufacturer.manufacturer)
        )
        .where(
            Part.id != part_id,
            Part.category == orig_part.category,
            Part.package_type == orig_part.package_type
        )
    )
    potentials = potential_result.scalars().all()

    for p in potentials:
        # Check verified RoHS compliance (evidenceless defaults cannot qualify)
        comp_resolved = resolve_compliance_record(p.compliance_info)
        is_compliant = comp_resolved["effective_rohs_status"].upper() == "COMPLIANT" and comp_resolved["is_verified"]

        # Check verified Lifecycle (missing/unknown lifecycle NEVER assumed Active)
        lc_status = ((p.lifecycle_info.lifecycle_status if p.lifecycle_info else None) or "").strip().upper()
        lc_provider = ((p.lifecycle_info.provider if p.lifecycle_info else None) or "").strip().lower()
        is_active = (
            p.lifecycle_info is not None
            and lc_status == "ACTIVE"
            and lc_provider in {"digikey", "nexar"}
        )

        if is_compliant and is_active:
            # Calculate descriptive similarity as recommendation score
            score = fuzz.token_sort_ratio(orig_part.description or "", p.description or "")
            
            # Find manufacturer
            mfr_name = "Unknown"
            if p.manufacturers:
                mfr_name = p.manufacturers[0].manufacturer.name

            candidates.append({
                "replacement_part_id": p.id,
                "replacement_part_number": p.part_number,
                "replacement_description": p.description,
                "replacement_manufacturer": mfr_name,
                "confidence_score": float(score),
                "reason": f"Active RoHS Compliant pin-compatible fit in {p.package_type} packaging."
            })

    # Sort candidates by similarity score descending
    candidates.sort(key=lambda x: x["confidence_score"], reverse=True)
    return candidates


async def find_ai_candidates(
    part_id: str,
    db: AsyncSession
) -> List[Dict[str, Any]]:
    """
    Enhanced candidate retrieval for AI analysis.
    Unlike standard retrieval, this does NOT filter out Obsolete or Non-RoHS parts.
    It retrieves similar parts and lets the AI determine the compatibility risks.
    """
    from app.config import settings

    candidates = []

    # 1. Fetch original part details
    original_result = await db.execute(select(Part).where(Part.id == part_id))
    orig_part = original_result.scalars().first()
    if not orig_part:
        return []

    # 2. Query potential candidates in same category (fallback to all if no category)
    query = select(Part).where(Part.id != part_id)
    if orig_part.category:
        query = query.where(Part.category == orig_part.category)
        
    # We don't strictly filter by package type here; we let RapidFuzz rank them
    # and the AI evaluate package differences.
    potential_result = await db.execute(query)
    potentials = potential_result.scalars().all()

    for p in potentials:
        # Calculate descriptive similarity as base confidence score
        desc_score = fuzz.token_sort_ratio(orig_part.description or "", p.description or "")
        pn_score = fuzz.ratio(orig_part.part_number, p.part_number)
        
        # Blended score (description is more important for functionality, PN for series)
        combined_score = (desc_score * 0.7) + (pn_score * 0.3)

        candidates.append({
            "replacement_part_id": p.id,
            "replacement_part_number": p.part_number,
            "confidence_score": float(combined_score),
        })

    # Sort candidates by similarity score descending
    candidates.sort(key=lambda x: x["confidence_score"], reverse=True)
    
    # Return top N candidates (default 10) to avoid overloading AI prompt context
    return candidates[:settings.AI_MAX_CANDIDATES]
