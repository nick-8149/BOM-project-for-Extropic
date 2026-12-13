from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from typing import List, Optional

from app.database import get_db
from app.models.models import BOM, BOMItem, Part, PartManufacturer, PartNumberMapping, PartSupplier, LifecycleInfo, ComplianceInfo
from app.schemas.part import PartOut, PartDetailOut, PartCreate, PartWithStatusOut
from app.api.v1.deps import get_authorized_bom, get_current_user
from app.services.compliance_policy import resolve_compliance_record
from app.services.identity.resolver import IdentityResolver, load_mfr_identity_candidates

router = APIRouter()


def _serialize_part_with_truthful_compliance(part: Part, schema_cls):
    out = schema_cls.model_validate(part)
    if out.compliance_info is not None:
        resolved = resolve_compliance_record(part.compliance_info)
        out.compliance_info.rohs_status = resolved["effective_rohs_status"]
        out.compliance_info.is_verified = resolved["is_verified"]
        out.compliance_info.evidence_source = resolved["evidence_source"]
    return out


@router.get("", response_model=List[PartWithStatusOut])
async def list_parts(
    skip: int = 0,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Retrieve list of parts with lifecycle/compliance summaries and pagination."""
    result = await db.execute(
        select(Part)
        .options(
            selectinload(Part.lifecycle_info),
            selectinload(Part.compliance_info),
        )
        .offset(skip)
        .limit(limit)
    )
    return [_serialize_part_with_truthful_compliance(p, PartWithStatusOut) for p in result.scalars().all()]

@router.get("/compliance-summary")
async def get_compliance_summary(
    bom_id: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    BOM-scoped RoHS compliance summary.
    Never counts missing or evidenceless default compliance records as verified Compliant.
    """
    if bom_id:
        await get_authorized_bom(bom_id, current_user, db)
        stmt = (
            select(BOMItem)
            .options(selectinload(BOMItem.matched_part).selectinload(Part.compliance_info))
            .where(BOMItem.bom_id == bom_id)
            .order_by(BOMItem.serial_number.asc())
        )
    else:
        stmt = (
            select(BOMItem)
            .join(BOM, BOMItem.bom_id == BOM.id)
            .options(selectinload(BOMItem.matched_part).selectinload(Part.compliance_info))
            .where(BOM.uploaded_by == current_user.id)
            .order_by(BOM.uploaded_at.desc(), BOMItem.serial_number.asc())
        )
    bom_items = list((await db.execute(stmt)).scalars().all())

    counts = {
        "total_components": 0,
        "verified_compliant": 0,
        "non_compliant": 0,
        "not_applicable": 0,
        "unknown_unverified": 0,
        "evidenceless_default_count": 0,
    }
    rows = []

    if bom_items:
        counts["total_components"] = len(bom_items)
        for item in bom_items:
            part = item.matched_part
            resolved = resolve_compliance_record(part.compliance_info if part else None)
            eff = resolved["effective_rohs_status"].upper()
            if eff == "COMPLIANT":
                counts["verified_compliant"] += 1
            elif eff == "NON-COMPLIANT":
                counts["non_compliant"] += 1
            elif eff == "NOT APPLICABLE":
                counts["not_applicable"] += 1
            else:
                counts["unknown_unverified"] += 1
            if resolved["evidence_status"] == "UNVERIFIED_DEFAULT":
                counts["evidenceless_default_count"] += 1

            rows.append({
                "id": item.id,
                "serial_number": item.serial_number,
                "part_number": item.original_part_number,
                "description": item.original_description,
                "category": part.category if part else None,
                "matched_part_id": item.matched_part_id,
                "catalog_matched": part is not None,
                "rohs_status": resolved["effective_rohs_status"],
                "raw_rohs_status": resolved["raw_rohs_status"],
                "evidence_status": resolved["evidence_status"],
                "is_verified": resolved["is_verified"],
                "evidence_source": resolved["evidence_source"],
                "rohs_directive_ref": resolved["directive_ref"],
                "certificate_link": resolved["certificate_link"],
                "verified_at": resolved["verified_at"],
            })
    else:
        all_parts = (
            await db.execute(select(Part).options(selectinload(Part.compliance_info)))
        ).scalars().all()
        counts["total_components"] = len(all_parts)
        for part in all_parts:
            resolved = resolve_compliance_record(part.compliance_info)
            eff = resolved["effective_rohs_status"].upper()
            if eff == "COMPLIANT":
                counts["verified_compliant"] += 1
            elif eff == "NON-COMPLIANT":
                counts["non_compliant"] += 1
            elif eff == "NOT APPLICABLE":
                counts["not_applicable"] += 1
            else:
                counts["unknown_unverified"] += 1
            if resolved["evidence_status"] == "UNVERIFIED_DEFAULT":
                counts["evidenceless_default_count"] += 1

            rows.append({
                "id": part.id,
                "serial_number": None,
                "part_number": part.part_number,
                "description": part.description,
                "category": part.category,
                "matched_part_id": part.id,
                "catalog_matched": True,
                "rohs_status": resolved["effective_rohs_status"],
                "raw_rohs_status": resolved["raw_rohs_status"],
                "evidence_status": resolved["evidence_status"],
                "is_verified": resolved["is_verified"],
                "evidence_source": resolved["evidence_source"],
                "rohs_directive_ref": resolved["directive_ref"],
                "certificate_link": resolved["certificate_link"],
                "verified_at": resolved["verified_at"],
            })

    return {"summary": counts, "items": rows}


@router.get("/search", response_model=List[PartWithStatusOut])
async def search_parts(
    q: str = Query(..., min_length=1),
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Search parts by MPN (Part Number) or description (R-10)."""
    query = (
        select(Part)
        .options(selectinload(Part.lifecycle_info), selectinload(Part.compliance_info))
        .where(Part.part_number.ilike(f"%{q}%") | Part.description.ilike(f"%{q}%"))
        .limit(50)
    )
    result = await db.execute(query)
    return [_serialize_part_with_truthful_compliance(p, PartWithStatusOut) for p in result.scalars().all()]


@router.get("/bom-search")
async def search_bom_components(
    q: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Search current user's uploaded BOM items alongside catalog match & identity metadata."""
    stmt = (
        select(BOMItem)
        .join(BOM, BOMItem.bom_id == BOM.id)
        .options(selectinload(BOMItem.bom))
        .where(BOM.uploaded_by == current_user.id)
        .order_by(BOM.uploaded_at.desc(), BOMItem.serial_number.asc())
    )
    q_clean = q.strip()
    if q_clean:
        stmt = stmt.where(
            BOMItem.original_part_number.ilike(f"%{q_clean}%")
            | BOMItem.original_description.ilike(f"%{q_clean}%")
            | BOMItem.original_manufacturer.ilike(f"%{q_clean}%")
        )
    items = (await db.execute(stmt.limit(100))).scalars().all()
    mappings_res = await db.execute(
        select(PartNumberMapping).options(selectinload(PartNumberMapping.manufacturer))
    )
    preloaded_mappings = {m.internal_part_number: m for m in mappings_res.scalars().all()}
    verified_mfr_map = await load_mfr_identity_candidates(db, verified_only=True)

    results = []
    for i in items:
        ident = await IdentityResolver.resolve(
            (i.original_part_number or "").strip(),
            (i.original_manufacturer or "").strip(),
            db,
            preloaded_mappings=preloaded_mappings,
            preloaded_mfr_identities=verified_mfr_map,
            raw_description=(i.original_description or "").strip(),
        )
        results.append(
            {
                "bom_item_id": i.id,
                "bom_id": i.bom_id,
                "bom_name": i.bom.name if getattr(i, "bom", None) else None,
                "part_number": i.original_part_number,
                "description": i.original_description,
                "manufacturer": i.original_manufacturer,
                "quantity": i.quantity,
                "validation_status": i.validation_status,
                "matched_part_id": i.matched_part_id,
                "resolved_mpn": ident.manufacturer_part_number,
                "canonical_manufacturer": ident.manufacturer_canonical,
                "identity_status": ident.resolution_status,
                "identity_lookup_allowed": IdentityResolver.can_lookup_lifecycle(ident),
            }
        )
    return results

@router.get("/{part_id}", response_model=PartDetailOut)
async def get_part(
    part_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Get full details of a part, including related tables (R-03)."""
    result = await db.execute(
        select(Part)
        .options(
            selectinload(Part.manufacturers).selectinload(PartManufacturer.manufacturer),
            selectinload(Part.suppliers).selectinload(PartSupplier.supplier),
            selectinload(Part.lifecycle_info),
            selectinload(Part.compliance_info)
        )
        .where(Part.id == part_id)
    )
    part = result.scalars().first()
    if not part:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Part not found"
        )
    return _serialize_part_with_truthful_compliance(part, PartDetailOut)

@router.post("", response_model=PartOut, status_code=status.HTTP_201_CREATED)
async def create_part(
    part_in: PartCreate,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Create a new part record."""
    # Check if MPN already exists
    existing = await db.execute(select(Part).where(Part.part_number == part_in.part_number))
    if existing.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Part with this part number already exists."
        )
    
    db_part = Part(**part_in.model_dump())
    db.add(db_part)
    await db.commit()
    await db.refresh(db_part)
    return db_part
