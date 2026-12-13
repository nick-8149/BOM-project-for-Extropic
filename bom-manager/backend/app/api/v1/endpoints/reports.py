from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from typing import List

from app.database import get_db
from app.config import settings
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import BOM, BOMItem, Part, PartManufacturer, PartSupplier, RiskAssessment
from app.services.compliance_policy import resolve_compliance_record
from app.services.excel_exporter import create_excel_report
from app.services.identity.manufacturer_parser import ManufacturerParser
from app.services.lifecycle.trust_policy import evaluate_lifecycle_freshness, normalize_provider_name
from app.api.v1.deps import get_authorized_bom, get_current_user

router = APIRouter()

@router.get("/bom/{bom_id}/availability")
async def export_availability_report(
    bom_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Availability Report: Supplier channels sourcing coverage per BOM item (R-16)."""
    await get_authorized_bom(bom_id, current_user, db)
    result = await db.execute(
        select(BOMItem)
        .options(selectinload(BOMItem.matched_part).selectinload(Part.suppliers).selectinload(PartSupplier.supplier))
        .where(BOMItem.bom_id == bom_id)
    )
    items = result.scalars().all()
    
    headers = ["Line Item", "Original PN", "Manufacturer", "Matched PN", "Supplier Name", "Supplier PN", "Authorized Channel?"]
    rows = []
    
    for item in items:
        part = item.matched_part
        if part and part.suppliers:
            for ps in part.suppliers:
                rows.append([
                    item.serial_number,
                    item.original_part_number,
                    item.original_manufacturer or "—",
                    part.part_number,
                    ps.supplier.name,
                    ps.supplier_part_number,
                    "YES" if ps.supplier.is_authorized else "NO"
                ])
        else:
            rows.append([
                item.serial_number,
                item.original_part_number,
                item.original_manufacturer or "—",
                item.matched_part.part_number if part else "UNMATCHED",
                "NO SUPPLIERS FOUND",
                "—",
                "NO"
            ])
            
    file_data = create_excel_report(
        title=f"BOM Sourcing & Availability Report",
        headers=headers,
        rows=rows,
        summary_data={"Total Line Items": len(items), "Supplier Channels Exported": len(rows)}
    )
    
    return Response(
        content=file_data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=BOM_Availability_Report.xlsx"}
    )

@router.get("/bom/{bom_id}/lifecycle")
async def export_lifecycle_report(
    bom_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Life Cycle Report: EOL predictions per matched BOM item (R-17)."""
    await get_authorized_bom(bom_id, current_user, db)
    result = await db.execute(
        select(BOMItem)
        .options(selectinload(BOMItem.matched_part).selectinload(Part.lifecycle_info))
        .where(BOMItem.bom_id == bom_id)
    )
    items = result.scalars().all()
    ipns = list({i.original_part_number for i in items if i.original_part_number})
    pil_by_ipn = {}
    if ipns:
        pil_res = await db.execute(
            select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number.in_(ipns))
        )
        pil_by_ipn = {row.internal_part_number: row for row in pil_res.scalars().all()}
    cache_ttl_days = getattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)
    
    headers = ["Line Item", "Original PN", "Matched PN", "Lifecycle Status", "Source / Provenance", "Est. Years to EOL", "Forecast EOL Date"]
    rows = []
    
    for item in items:
        part = item.matched_part
        pil = pil_by_ipn.get(item.original_part_number)
        status = "Unknown (Unverified)"
        prov = "Unavailable"
        years = "—"
        eol_date = "—"

        if pil and pil.lookup_status == "SUCCESS":
            ev = evaluate_lifecycle_freshness(pil, ttl_days=cache_ttl_days)
            if not ev.retention_expired and ev.risk_evidence_usable:
                status = (pil.lifecycle_status or "UNKNOWN").upper()
                norm_p = normalize_provider_name(pil.provider)
                prov = "Historical Nexar" if norm_p == "nexar" else (norm_p or "Verified Provider")
                eol_date = str(pil.end_of_life_date) if pil.end_of_life_date else "—"
            elif ev.retention_expired:
                status = "Unavailable (Cache Expired)"
                prov = normalize_provider_name(pil.provider) or "digikey"
            
        rows.append([
            item.serial_number,
            item.original_part_number,
            part.part_number if part else "UNMATCHED",
            status,
            prov,
            years,
            eol_date
        ])
        
    file_data = create_excel_report(
        title="BOM Components Lifecycle & EOL Forecast Report",
        headers=headers,
        rows=rows,
        summary_data={"Total BOM Items": len(items)}
    )
    
    return Response(
        content=file_data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=BOM_Lifecycle_Report.xlsx"}
    )

@router.get("/bom/{bom_id}/rohs")
async def export_rohs_report(
    bom_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """RoHS Report: Environmental compliance directives per BOM item (R-20)."""
    await get_authorized_bom(bom_id, current_user, db)
    result = await db.execute(
        select(BOMItem)
        .options(selectinload(BOMItem.matched_part).selectinload(Part.compliance_info))
        .where(BOMItem.bom_id == bom_id)
    )
    items = result.scalars().all()
    
    headers = ["Line Item", "Original PN", "Matched PN", "RoHS Status", "Evidence Source", "Directive Reference", "Certificate Link"]
    rows = []
    
    for item in items:
        part = item.matched_part
        resolved = resolve_compliance_record(part.compliance_info if part else None)
            
        rows.append([
            item.serial_number,
            item.original_part_number,
            part.part_number if part else "UNMATCHED",
            resolved["effective_rohs_status"],
            resolved["evidence_source"],
            resolved["directive_ref"] or "—",
            resolved["certificate_link"] or "—"
        ])
        
    file_data = create_excel_report(
        title="BOM Environmental RoHS Compliance Report",
        headers=headers,
        rows=rows,
        summary_data={"Total Items Analyzed": len(items)}
    )
    
    return Response(
        content=file_data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=BOM_RoHS_Report.xlsx"}
    )

@router.get("/bom/{bom_id}/country-of-origin")
async def export_origin_report(
    bom_id: str,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """Country of Origin Report: Sourcing manufacturing locations (R-22)."""
    await get_authorized_bom(bom_id, current_user, db)
    result = await db.execute(
        select(BOMItem)
        .options(selectinload(BOMItem.matched_part).selectinload(Part.manufacturers).selectinload(PartManufacturer.manufacturer))
        .where(BOMItem.bom_id == bom_id)
    )
    items = result.scalars().all()
    
    headers = ["Line Item", "Original PN", "Matched PN", "Manufacturer Name", "Country of Origin", "Website"]
    rows = []
    
    for item in items:
        part = item.matched_part
        if part and part.manufacturers:
            for pm in part.manufacturers:
                rows.append([
                    item.serial_number,
                    item.original_part_number,
                    part.part_number,
                    pm.manufacturer.name,
                    pm.manufacturer.country_of_origin or "Unknown",
                    pm.manufacturer.website or "—"
                ])
        else:
            parsed_mfrs = ManufacturerParser.parse(item.original_manufacturer or "")
            rows.append([
                item.serial_number,
                item.original_part_number,
                item.matched_part.part_number if part else "UNMATCHED",
                ", ".join(parsed_mfrs) if parsed_mfrs else (item.original_manufacturer or "Unknown"),
                "Parsed from BOM MFR string" if parsed_mfrs else "Unknown",
                "—"
            ])
            
    file_data = create_excel_report(
        title="BOM Country of Origin Sourcing Log",
        headers=headers,
        rows=rows,
        summary_data={"Total Items": len(items)}
    )
    
    return Response(
        content=file_data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=BOM_Country_of_Origin_Report.xlsx"}
    )
