from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from typing import Optional
from datetime import datetime, timezone

from app.config import settings
from app.database import get_db
from app.api.v1.deps import get_authorized_bom, get_current_user
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import BOM, BOMItem, PartNumberMapping
from app.services.lifecycle.service import LifecycleService
from app.services.lifecycle.registry import (
    ProviderNotConfiguredError,
    UnknownProviderError,
    provider_registry,
)
from app.services.lifecycle.trust_policy import (
    HISTORICAL_TRUSTED_PROVIDERS,
    LIVE_PRODUCTION_PROVIDERS,
    TRUSTED_REAL_PROVIDERS,
    FreshnessStatus,
    ensure_utc_datetime,
    evaluate_lifecycle_freshness,
    get_cache_policy_summary,
    get_category_policies_list,
    get_provider_display_name,
    get_provider_metrics_and_quota,
    is_live_production_provider,
    is_provider_configured,
    is_trusted_real_provider,
    normalize_provider_name,
)
from app.services.identity.resolver import (
    IdentityResolver,
    load_mfr_identity_candidates,
    pil_matches_identity,
)

router = APIRouter()


def get_lifecycle_service() -> LifecycleService:
    provider = provider_registry.get_default_provider()
    return LifecycleService(provider=provider, identity_resolver=IdentityResolver())


@router.get("/bom-summary")
async def get_bom_lifecycle_summary(
    bom_id: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    BOM-scoped lifecycle & EOL coverage summary using only verified real provider records.
    Never treats missing, unresolved, expired, or seed records as ACTIVE/stable, and never fabricates EOL dates.
    """
    if bom_id:
        await get_authorized_bom(bom_id, current_user, db)
        stmt = (
            select(BOMItem)
            .options(selectinload(BOMItem.bom))
            .where(BOMItem.bom_id == bom_id)
            .order_by(BOMItem.serial_number.asc())
        )
    else:
        stmt = (
            select(BOMItem)
            .join(BOM, BOMItem.bom_id == BOM.id)
            .options(selectinload(BOMItem.bom))
            .where(BOM.uploaded_by == current_user.id)
            .order_by(BOM.uploaded_at.desc(), BOMItem.serial_number.asc())
        )
    bom_items = list((await db.execute(stmt)).scalars().all())
    if not bom_items:
        return {
            "summary": {
                "total_bom_items": 0,
                "verified_count": 0,
                "digikey_count": 0,
                "historical_nexar_count": 0,
                "unknown_unverified_count": 0,
                "blocked_identity_count": 0,
                "obsolete_count": 0,
                "nrnd_count": 0,
                "eol_count": 0,
                "active_count": 0,
                "near_eol_count": 0,
                "coverage_pct": 0.0,
            },
            "items": [],
        }

    ipns = list({(i.original_part_number or "").strip() for i in bom_items if (i.original_part_number or "").strip()})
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
    summary = {
        "total_bom_items": len(bom_items),
        "verified_count": 0,
        "verified_unknown_count": 0,
        "digikey_count": 0,
        "historical_nexar_count": 0,
        "unknown_unverified_count": 0,
        "blocked_identity_count": 0,
        "obsolete_count": 0,
        "nrnd_count": 0,
        "eol_count": 0,
        "active_count": 0,
        "near_eol_count": 0,
        "coverage_pct": 0.0,
    }
    rows = []
    today = datetime.now(timezone.utc).date()

    for item in bom_items:
        pn = (item.original_part_number or "").strip()
        mfr = (item.original_manufacturer or "").strip()
        desc = (item.original_description or "").strip()
        ident = await IdentityResolver.resolve(
            pn,
            mfr,
            db,
            preloaded_mappings=preloaded_mappings,
            preloaded_mfr_identities=verified_mfr_map,
            raw_description=desc,
        )
        allowed = IdentityResolver.can_lookup_lifecycle(ident)
        if not allowed and not ident.verified_identities:
            summary["blocked_identity_count"] += 1

        pil = pil_by_ipn.get(pn)
        if pil and not pil_matches_identity(pil, ident):
            pil = None
        lc_status = "UNKNOWN"
        source = None
        lookup_status = "NOT_AVAILABLE"
        verification_status = "UNVERIFIED"
        freshness_status = FreshnessStatus.UNKNOWN.value
        is_historical = False
        eol_date_iso = None
        years_to_eol = None
        retrieved_at_iso = None

        if pil:
            ev = evaluate_lifecycle_freshness(pil, ttl_days=cache_ttl_days)
            freshness_status = ev.freshness_status.value
            lookup_status = pil.lookup_status
            verification_status = pil.verification_status or "UNVERIFIED"
            source = normalize_provider_name(pil.provider)
            retrieved_at_iso = ensure_utc_datetime(pil.retrieved_at).isoformat() if pil.retrieved_at else None

            if pil.lookup_status == "SUCCESS" and not ev.retention_expired and ev.risk_evidence_usable:
                summary["verified_count"] += 1
                lc_status = (pil.lifecycle_status or "UNKNOWN").upper()
                if source == "nexar":
                    is_historical = True
                    summary["historical_nexar_count"] += 1
                elif source == "digikey":
                    summary["digikey_count"] += 1

                if lc_status == "OBSOLETE":
                    summary["obsolete_count"] += 1
                elif lc_status == "NRND":
                    summary["nrnd_count"] += 1
                elif lc_status in {"EOL", "DEPRECATED"}:
                    summary["eol_count"] += 1
                elif lc_status == "ACTIVE":
                    summary["active_count"] += 1
                else:
                    summary["verified_unknown_count"] += 1

                if pil.end_of_life_date:
                    eol_d = pil.end_of_life_date.date() if isinstance(pil.end_of_life_date, datetime) else pil.end_of_life_date
                    eol_date_iso = eol_d.isoformat()
                    years_to_eol = round((eol_d - today).days / 365.25, 2)
                    if years_to_eol <= 2.0:
                        summary["near_eol_count"] += 1
            else:
                summary["unknown_unverified_count"] += 1
        else:
            summary["unknown_unverified_count"] += 1

        rows.append({
            "bom_item_id": item.id,
            "bom_id": item.bom_id,
            "bom_name": item.bom.name if getattr(item, "bom", None) else None,
            "serial_number": item.serial_number,
            "part_number": pn,
            "resolved_mpn": ident.manufacturer_part_number,
            "canonical_manufacturer": ident.manufacturer_canonical,
            "description": item.original_description,
            "manufacturer": mfr,
            "quantity": item.quantity,
            "matched_part_id": item.matched_part_id,
            "identity_status": ident.resolution_status,
            "identity_lookup_allowed": allowed,
            "lifecycle_status": lc_status,
            "source": source,
            "lookup_status": lookup_status,
            "verification_status": verification_status,
            "freshness_status": freshness_status,
            "is_historical_evidence": is_historical,
            "eol_date": eol_date_iso,
            "years_to_eol": years_to_eol,
            "retrieved_at": retrieved_at_iso,
        })

    summary["coverage_pct"] = round((summary["verified_count"] / len(bom_items)) * 100, 1)
    return {"summary": summary, "items": rows}


@router.get("/provider/info")
async def get_provider_info(current_user = Depends(get_current_user)):
    """
    Returns active lifecycle provider diagnostics, configuration status,
    and process-local telemetry/quota counters when initialized.
    """
    from app.config import settings

    active = getattr(settings, "LIFECYCLE_PROVIDER", "mock")
    active_norm = normalize_provider_name(active)
    digikey_configured = is_provider_configured("digikey", settings)
    active_configured = is_provider_configured(active_norm, settings)

    # Read process-local telemetry only if provider is already instantiated (zero outbound calls)
    instantiated_provider = (
        provider_registry.get_provider(active_norm)
        if active_norm in provider_registry.list_providers()
        else None
    )
    telemetry = get_provider_metrics_and_quota(instantiated_provider)

    return {
        "active_provider": active,
        "provider_display_name": get_provider_display_name(active_norm),
        "is_live_provider_active": is_live_production_provider(active_norm),
        "provider_configured": active_configured,
        "trusted_providers": sorted(LIVE_PRODUCTION_PROVIDERS),
        "historical_trusted_providers": sorted(HISTORICAL_TRUSTED_PROVIDERS),
        "available_providers": provider_registry.list_known_providers(),
        "counter_scope": telemetry["counter_scope"],
        "metrics": telemetry["metrics"],
        "rate_limit": telemetry["rate_limit"],
        "outbound_guard": telemetry.get("outbound_guard"),
        "pcn_subscription_confirmed": bool(getattr(settings, "DIGIKEY_PCN_ENDPOINT_CONFIRMED", False)),
        "block_external_apis": bool(getattr(settings, "BLOCK_EXTERNAL_APIS", False)),
        "cache_policy": get_cache_policy_summary(settings),
        "category_policies": get_category_policies_list(),
        # Legacy compatibility flags (Nexar live execution decommissioned in Phase 7):
        "is_nexar_active": False,
        "nexar_configured": False,
        "is_digikey_active": active_norm == "digikey",
        "digikey_configured": digikey_configured,
    }


@router.get("/{internal_part_number}")
async def get_lifecycle(
    internal_part_number: str,
    manufacturer: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    """
    Retrieve lifecycle data, freshness state, and provenance for a given part number.
    If `manufacturer` is provided, enforces manufacturer-specific isolation.
    """
    result = await db.execute(
        select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number == internal_part_number)
    )
    record = result.scalars().first()
    if record and manufacturer and getattr(record, "manufacturer", None):
        from app.services.lifecycle.digikey_client import _manufacturers_match
        if not _manufacturers_match(manufacturer, record.manufacturer):
            record = None
    
    if not record:
        mapping_result = await db.execute(
            select(PartNumberMapping).where(PartNumberMapping.internal_part_number == internal_part_number)
        )
        mapping = mapping_result.scalars().first()
        if mapping and mapping.verification_status == "VERIFIED":
            active = normalize_provider_name(getattr(settings, "LIFECYCLE_PROVIDER", "mock")) or "unknown"
            return {
                "internal_part_number": internal_part_number,
                "manufacturer": "Unknown",
                "manufacturer_part_number": mapping.manufacturer_part_number or internal_part_number,
                "lookup_status": "NOT_AVAILABLE",
                "lifecycle": None,
                "reason": "Real verified lifecycle data is unavailable for this verified identity.",
                "source": active,
                "active_provider": active,
                "retrieved_at": None,
                "match_type": "EXACT_MATCH",
                "verification_status": "VERIFIED",
                "freshness_status": FreshnessStatus.UNKNOWN.value,
                "freshness_reason": "No cached lifecycle lookup has been stored yet.",
                "refresh_required": True,
                "retention_expired": False,
                "retention_policy": get_cache_policy_summary(settings)["retention_compliance_status"],
                "age_hours": None,
                "is_cached": False,
                "is_live_data": False,
                "data_unavailable": True,
            }
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lifecycle data not found for this part number")
    
    cache_ttl_days = getattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)
    eval_res = evaluate_lifecycle_freshness(record, ttl_days=cache_ttl_days)
    data_unavailable = record.lookup_status != "SUCCESS" or eval_res.retention_expired

    lifecycle_data = None
    if record.lookup_status == "SUCCESS" and not eval_res.retention_expired:
        lifecycle_data = {
            "lifecycle_status": record.lifecycle_status,
            "product_status": record.product_status,
            "is_obsolete": record.is_obsolete,
            "is_discontinued": record.is_discontinued,
            "end_of_life_date": record.end_of_life_date,
            "availability_status": record.availability_status
        }
        
    return {
        "internal_part_number": record.internal_part_number,
        "manufacturer": record.manufacturer,
        "manufacturer_part_number": record.manufacturer_part_number,
        "lookup_status": record.lookup_status,
        "lifecycle": lifecycle_data,
        "reason": eval_res.reason if eval_res.retention_expired else record.error_reason,
        "source": record.provider,
        "retrieved_at": ensure_utc_datetime(record.retrieved_at),
        "match_type": record.match_type,
        "verification_status": record.verification_status,
        "freshness_status": eval_res.freshness_status.value,
        "freshness_reason": eval_res.reason,
        "refresh_required": eval_res.refresh_required,
        "retention_expired": eval_res.retention_expired,
        "retention_policy": eval_res.retention_policy,
        "age_hours": eval_res.age_hours,
        "is_cached": record.lookup_status == "SUCCESS",
        "is_live_data": False,
        "data_unavailable": data_unavailable,
    }


@router.post("/batch/{bom_id}")
async def process_batch_lifecycle(
    bom_id: str,
    force_refresh: bool = False,
    offset: int = Query(default=0, ge=0),
    limit: Optional[int] = Query(default=None, ge=1, le=200),
    refresh_risk: Optional[bool] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user),
):
    """
    Triggers batch lifecycle processing for all or a safe chunked window of distinct items in a BOM.
    Returns detailed diagnostics on database hits, blocked identities,
    mock results, and live/transient trusted-provider requests.
    """
    try:
        lifecycle_service = get_lifecycle_service()
    except (ProviderNotConfiguredError, UnknownProviderError) as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))

    await get_authorized_bom(bom_id, current_user, db)

    try:
        summary = await lifecycle_service.process_bom_lifecycle(
            bom_id,
            db,
            force_refresh=force_refresh,
            offset=offset,
            limit=limit,
            refresh_risk=refresh_risk,
        )
        return summary
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Batch lifecycle processing failed due to an internal error.",
        )
