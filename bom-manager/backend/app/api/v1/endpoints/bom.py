from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from typing import List

from app.database import get_db
from app.config import settings
from app.models.models import BOM, BOMItem, PartNumberMapping
from app.models.lifecycle import PartIdentityLifecycle
from app.schemas.bom import BOMOut, BOMItemOut, BOMItemUpdate
from app.services.bom_processor import process_bom_upload
from app.services.identity.manufacturer_parser import ManufacturerParser
from app.services.identity.resolver import (
    IdentityResolver,
    load_mfr_identity_candidates,
    pil_matches_identity,
)
from app.services.lifecycle.trust_policy import (
    FreshnessStatus,
    ensure_utc_datetime,
    evaluate_lifecycle_freshness,
    normalize_provider_name,
)
from app.api.v1.deps import get_authorized_bom, get_current_user

router = APIRouter()

@router.post("/upload", response_model=BOMOut, status_code=status.HTTP_201_CREATED)
async def upload_bom(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Upload Excel/CSV BOM file and trigger validation/parsing pipeline (R-11)."""
    max_bytes = int(getattr(settings, "MAX_UPLOAD_SIZE_MB", 50)) * 1024 * 1024
    file_bytes = await file.read(max_bytes + 1)
    if len(file_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Uploaded BOM exceeds maximum file size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded BOM file is empty.",
        )
    bom = await process_bom_upload(
        file_bytes=file_bytes,
        filename=file.filename or "",
        user_id=current_user.id,
        db=db
    )
    return bom

@router.get("", response_model=List[BOMOut])
async def list_boms(
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Retrieve history of uploaded BOMs."""
    result = await db.execute(
        select(BOM)
        .where(BOM.uploaded_by == current_user.id)
        .order_by(BOM.uploaded_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return result.scalars().all()

@router.get("/{bom_id}", response_model=BOMOut)
async def get_bom(
    bom_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Get single BOM header details."""
    return await get_authorized_bom(bom_id, current_user, db)

@router.get("/{bom_id}/items", response_model=List[BOMItemOut])
async def list_bom_items(
    bom_id: str,
    skip: int = 0,
    limit: int = Query(default=2000, ge=1, le=5000),
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Get rows/items of a parsed BOM enriched with cached lifecycle freshness metadata."""
    await get_authorized_bom(bom_id, current_user, db)
    result = await db.execute(
        select(BOMItem)
        .options(selectinload(BOMItem.risk_assessment))
        .where(BOMItem.bom_id == bom_id)
        .order_by(BOMItem.serial_number.asc())
        .offset(skip)
        .limit(limit)
    )
    items = result.scalars().all()
    if not items:
        return []

    ipns = list({i.original_part_number for i in items if i.original_part_number})
    pil_by_ipn = {}
    if ipns:
        pil_res = await db.execute(
            select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number.in_(ipns))
        )
        pil_by_ipn = {row.internal_part_number: row for row in pil_res.scalars().all()}

    mappings_res = await db.execute(
        select(PartNumberMapping).options(selectinload(PartNumberMapping.manufacturer))
    )
    preloaded_mappings = {m.internal_part_number: m for m in mappings_res.scalars().all()}
    verified_mfr_map = await load_mfr_identity_candidates(db, verified_only=True)

    cache_ttl_days = getattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)
    enriched: List[BOMItemOut] = []
    for item in items:
        out = BOMItemOut.model_validate(item)
        raw_pn = (item.original_part_number or "").strip()
        raw_mfr = (item.original_manufacturer or "").strip()
        raw_desc = (item.original_description or "").strip()
        ident = await IdentityResolver.resolve(
            raw_pn,
            raw_mfr,
            db,
            preloaded_mappings=preloaded_mappings,
            preloaded_mfr_identities=verified_mfr_map,
            raw_description=raw_desc,
        )
        out.parsed_manufacturers = ident.parsed_oems
        out.parsed_distributors = ident.parsed_distributors
        if not out.original_supplier and ident.parsed_distributors:
            out.original_supplier = ", ".join(ident.parsed_distributors)
        out.part_classification = ident.part_number_type
        out.identity_resolution_status = ident.resolution_status
        out.identity_lookup_allowed = IdentityResolver.can_lookup_lifecycle(ident)
        out.resolved_mpn = ident.manufacturer_part_number
        out.canonical_manufacturer = ident.manufacturer_canonical
        out.is_custom_component = ident.is_custom_component
        out.custom_reason = ident.custom_reason
        out.identity_block_reason = ident.block_reason

        pil = pil_by_ipn.get(item.original_part_number)
        if pil and not pil_matches_identity(pil, ident):
            pil = None
        if pil:
            ev = evaluate_lifecycle_freshness(pil, ttl_days=cache_ttl_days)
            out.lifecycle_lookup_status = pil.lookup_status
            out.lifecycle_source = pil.provider
            out.lifecycle_verification_status = pil.verification_status
            out.freshness_status = ev.freshness_status.value
            out.refresh_required = ev.refresh_required
            out.is_cached = pil.lookup_status == "SUCCESS"
            out.retrieved_at = ensure_utc_datetime(pil.retrieved_at)
            # Never expose expired DigiKey lifecycle values as active/usable truth
            out.lifecycle_status = (
                None if (pil.lookup_status != "SUCCESS" or ev.retention_expired) else pil.lifecycle_status
            )
        else:
            out.freshness_status = FreshnessStatus.UNKNOWN.value
            out.refresh_required = True
            out.is_cached = False

        if item.risk_assessment is not None:
            out.risk_score = item.risk_assessment.overall_risk_score
            out.risk_level = item.risk_assessment.risk_level
            out.risk_notes = item.risk_assessment.notes
            if pil and normalize_provider_name(pil.provider) == "nexar" and pil.verification_status == "VERIFIED":
                out.risk_basis = "HISTORICAL_NEXAR_BASELINE"
                out.is_historical_evidence = True
            elif out.freshness_status == FreshnessStatus.FRESH.value:
                out.risk_basis = "CURRENT_VERIFIED"
                out.is_historical_evidence = False
            else:
                out.risk_basis = "UNVERIFIED_UNCERTAINTY"
                out.is_historical_evidence = False
        enriched.append(out)
    return enriched

@router.put("/{bom_id}/items/{item_id}", response_model=BOMItemOut)
async def update_bom_item(
    bom_id: str,
    item_id: str,
    item_in: BOMItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Update details of a BOM item (Action Taken workflow)."""
    await get_authorized_bom(bom_id, current_user, db)
    result = await db.execute(
        select(BOMItem).where(BOMItem.id == item_id, BOMItem.bom_id == bom_id)
    )
    item = result.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="BOM Item not found")
        
    item.action_taken = item_in.action_taken
    item.notes = item_in.notes
    
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{bom_id}/process", response_model=BOMOut)
async def process_bom_matching(
    bom_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Trigger the matching engine on all items of a BOM (R-01)."""
    from app.services.matcher import find_match
    from datetime import datetime

    bom = await get_authorized_bom(bom_id, current_user, db)

    items_result = await db.execute(
        select(BOMItem).where(BOMItem.bom_id == bom_id)
    )
    items = items_result.scalars().all()

    matched = 0
    unmatched = 0
    review = 0

    for item in items:
        matched_id, confidence, status_val = await find_match(
            item.original_part_number,
            item.original_manufacturer or "",
            db
        )
        item.matched_part_id = matched_id
        item.confidence_score = confidence
        item.validation_status = status_val
        item.processed_at = datetime.utcnow()

        if status_val == "Matched":
            matched += 1
        elif status_val == "Unmatched":
            unmatched += 1
        else:
            review += 1
            
        # Trigger risk scoring for item
        from app.services.risk_engine import calculate_bom_item_risk
        await calculate_bom_item_risk(item, db)

    bom.matched_items = matched
    bom.unmatched_items = unmatched
    bom.review_items = review
    bom.status = "Completed"
    bom.processed_at = datetime.utcnow()

    await db.commit()
    await db.refresh(bom)
    return bom

