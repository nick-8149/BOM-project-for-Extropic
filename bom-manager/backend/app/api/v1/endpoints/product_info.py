"""
Transient DigiKey Product Information V4 Endpoints (Phase 8C).

All responses operate strictly in memory without persisting DigiKey product
attributes, stock, pricing, datasheets, specs, or DigiKey-derived risk reductions
to SQLite while DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False.
"""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.v1.deps import get_authorized_bom, get_current_user
from app.config import settings
from app.database import get_db
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import BOM, BOMItem, PartNumberAlias, PartNumberMapping
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from app.services.identity.resolver import (
    IdentityResolver,
    load_mfr_identity_candidates,
    pil_matches_identity,
)
from app.services.lifecycle.digikey_client import (
    DigiKeyClientError,
    DigiKeyErrorCategory,
    DigiKeyProductData,
    _sanitize_text,
)
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import PcnLookupResult
from app.services.lifecycle.product_pricing import (
    StockAvailabilityStatus,
    TransientBOMProductReport,
    TransientProductEvaluation,
    aggregate_bom_cost_report,
    evaluate_product_for_quantity,
)
from app.services.lifecycle.registry import (
    ProviderNotConfiguredError,
    UnknownProviderError,
    provider_registry,
)
from app.services.lifecycle.trust_policy import (
    get_provider_metrics_and_quota,
    normalize_provider_name,
)
from app.services.risk_engine import calculate_transient_bom_item_risk

router = APIRouter()

# Separate process-local single-flight coordinator for detailed DigiKeyProductData calls
_INFLIGHT_PRODUCT_DETAILS: Dict[Tuple[int, int, str], asyncio.Future] = {}


def _canonical_mfr_key(name: Optional[str]) -> str:
    cleaned = (name or "").strip()
    if not cleaned:
        return ""
    mapping = ManufacturerCanonicalizer.canonicalize(cleaned)
    return (mapping.canonical_name or cleaned).strip().lower()


def _norm_mpn_key(mpn: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", (mpn or "").strip().upper())


class ProductInfoBomRequest(BaseModel):
    force_refresh: bool = False
    max_components: int = Field(default=25, ge=1, le=50)
    preferred_variations: Dict[str, str] = Field(default_factory=dict)


class ProductDetailsLookupRequest(BaseModel):
    part_number: str = Field(..., min_length=1, max_length=100)
    manufacturer: str = Field(default="", max_length=150)
    product_number: Optional[str] = Field(default=None, max_length=120)
    required_quantity: Optional[float] = Field(default=None, gt=0, le=1000000)
    quantity_missing: bool = False
    bom_item_id: Optional[str] = None
    preferred_variation: Optional[str] = Field(default=None, max_length=120)
    use_product_details_endpoint: bool = True
    include_pcn: bool = False


async def _load_verified_aliases_for_identity(
    identity: Any,
    db: AsyncSession,
) -> List[Dict[str, str]]:
    candidate_mpns = list(
        {
            m.strip()
            for m in (identity.manufacturer_part_number, identity.original_part_number)
            if m and m.strip()
        }
    )
    if not candidate_mpns:
        return []
    alias_res = await db.execute(
        select(PartNumberAlias).where(
            PartNumberAlias.verification_status == "VERIFIED",
            PartNumberAlias.variant_type != "QUALIFICATION_VARIANT",
            PartNumberAlias.requested_mpn.in_(candidate_mpns),
        )
    )
    expected_mfr_keys = {
        _canonical_mfr_key(m)
        for m in (identity.manufacturer_canonical, identity.manufacturer_raw)
        if m and m.strip()
    }
    verified: List[Dict[str, str]] = []
    for row in alias_res.scalars().all():
        req_mfr_key = _canonical_mfr_key(getattr(row, "requested_manufacturer", None))
        if expected_mfr_keys and req_mfr_key not in expected_mfr_keys:
            continue
        verified.append(
            {
                "returned_mpn": row.returned_mpn,
                "returned_manufacturer": row.returned_manufacturer,
                "variant_type": row.variant_type,
                "verification_status": row.verification_status,
            }
        )
    return verified


async def _singleflight_product_lookup(
    provider: DigiKeyLifecycleProvider,
    *,
    mode: str,
    manufacturer: str,
    target_mpn: str,
    product_number: Optional[str] = None,
    verified_aliases: Optional[List[Dict[str, str]]] = None,
) -> Tuple[Optional[DigiKeyProductData], bool]:
    loop = asyncio.get_running_loop()
    alias_sig = ",".join(
        sorted(_norm_mpn_key(a.get("returned_mpn")) for a in (verified_aliases or []) if a.get("returned_mpn"))
    )
    coord_key = (
        id(loop),
        id(provider),
        f"{mode}::{_canonical_mfr_key(manufacturer)}::{_norm_mpn_key(target_mpn)}::{_norm_mpn_key(product_number)}::{alias_sig}",
    )
    existing = _INFLIGHT_PRODUCT_DETAILS.get(coord_key)
    if existing is not None and not existing.done():
        res, err = await asyncio.shield(existing)
        if err is not None:
            raise err
        return res, True

    leader = loop.create_future()
    _INFLIGHT_PRODUCT_DETAILS[coord_key] = leader
    try:
        if mode == "product_details" and product_number:
            res = await provider.lookup_product_details(
                product_number=product_number,
                manufacturer=manufacturer,
                target_mpn=target_mpn,
                verified_aliases=verified_aliases,
            )
        else:
            res = await provider.lookup_detailed(
                manufacturer=manufacturer,
                manufacturer_part_number=target_mpn,
                verified_aliases=verified_aliases,
            )
        if not leader.done():
            leader.set_result((res, None))
        return res, False
    except Exception as exc:
        if not leader.done():
            leader.set_result((None, exc))
        raise
    finally:
        if _INFLIGHT_PRODUCT_DETAILS.get(coord_key) is leader:
            _INFLIGHT_PRODUCT_DETAILS.pop(coord_key, None)


@router.post("/bom/{bom_id}", response_model=TransientBOMProductReport)
async def fetch_bom_product_information(
    bom_id: str,
    body: Optional[ProductInfoBomRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    On-demand transient DigiKey Product Information V4 evaluation for a BOM:
    aggregates duplicate verified parts, checks stock/MOQ/pricing via Decimal,
    computes transient risk, and never writes DigiKey data to SQLite.
    """
    req = body or ProductInfoBomRequest()
    bom = await get_authorized_bom(bom_id, current_user, db)

    try:
        provider = provider_registry.get_default_provider()
    except (ProviderNotConfiguredError, UnknownProviderError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))

    if not isinstance(provider, DigiKeyLifecycleProvider):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active lifecycle provider must be DigiKey to fetch transient product stock and pricing.",
        )

    items_res = await db.execute(
        select(BOMItem)
        .where(BOMItem.bom_id == bom_id)
        .order_by(BOMItem.serial_number.asc())
    )
    bom_items = items_res.scalars().all()

    # Load read-only historical Nexar provenance map (never overwritten)
    ipns = list({str(i.original_part_number).strip() for i in bom_items if i.original_part_number})
    nexar_pils_by_ipn: Dict[str, PartIdentityLifecycle] = {}
    nexar_ipns = set()
    if ipns:
        pil_res = await db.execute(
            select(PartIdentityLifecycle).where(
                PartIdentityLifecycle.internal_part_number.in_(ipns)
            )
        )
        for pil in pil_res.scalars().all():
            if normalize_provider_name(pil.provider) == "nexar" and pil.verification_status == "VERIFIED":
                nexar_pils_by_ipn[pil.internal_part_number] = pil

    mappings_res = await db.execute(
        select(PartNumberMapping).options(selectinload(PartNumberMapping.manufacturer))
    )
    preloaded_mappings = {m.internal_part_number: m for m in mappings_res.scalars().all()}
    verified_mfr_map = await load_mfr_identity_candidates(db, verified_only=True)

    # Deduplicate verified items cleanly so duplicate BOM rows pool quantity & share 1 API lookup
    grouped: Dict[str, Dict[str, Any]] = {}
    group_order: List[str] = []

    for item in bom_items:
        ipn = str(item.original_part_number or "").strip()
        if not ipn:
            continue
        raw_mfr = str(item.original_manufacturer or "").strip()
        raw_desc = str(item.original_description or "").strip()
        identity = await IdentityResolver.resolve(
            ipn,
            raw_mfr,
            db,
            preloaded_mappings=preloaded_mappings,
            preloaded_mfr_identities=verified_mfr_map,
            raw_description=raw_desc,
        )
        allowed = IdentityResolver.can_lookup_lifecycle(identity)
        item_has_nexar = pil_matches_identity(nexar_pils_by_ipn.get(ipn), identity)
        if item_has_nexar:
            nexar_ipns.add(ipn)

        if allowed and identity.manufacturer_part_number and identity.manufacturer_canonical:
            group_key = f"VERIFIED::{_canonical_mfr_key(identity.manufacturer_canonical)}::{_norm_mpn_key(identity.manufacturer_part_number)}"
        else:
            group_key = f"BLOCKED::{ipn.upper()}::{raw_mfr.upper()}"

        if group_key not in grouped:
            grouped[group_key] = {
                "group_key": group_key,
                "part_number": identity.manufacturer_part_number or ipn,
                "original_ipn": ipn,
                "manufacturer": identity.manufacturer_canonical or raw_mfr,
                "identity": identity,
                "allowed": allowed,
                "required_quantity": 0.0,
                "has_missing_quantity": False,
                "line_items": [],
                "has_historical_nexar": item_has_nexar,
            }
            group_order.append(group_key)

        if item.quantity is None:
            grouped[group_key]["has_missing_quantity"] = True
        else:
            grouped[group_key]["required_quantity"] += float(item.quantity)
        grouped[group_key]["line_items"].append(item)
        if item_has_nexar:
            grouped[group_key]["has_historical_nexar"] = True

    evaluations: List[TransientProductEvaluation] = []
    blocked_identities = 0
    failed_requests = 0
    actual_digikey_requests = 0
    verified_fetched_count = 0
    quota_exhausted_reason: Optional[str] = None

    if getattr(provider.client.rate_limit_state, "daily_quota_exhausted", False):
        quota_exhausted_reason = (
            "DigiKey daily API quota exhausted (remaining requests = 0); skipping outbound calls."
        )

    for gkey in group_order:
        grp = grouped[gkey]
        line_items: List[BOMItem] = grp["line_items"]
        line_ids = [str(li.id) for li in line_items if getattr(li, "id", None)]
        rep_item = line_items[0]
        missing_qty = bool(grp.get("has_missing_quantity", False))
        req_qty_int = 0 if missing_qty else (max(0, int(round(grp["required_quantity"]))) if grp["required_quantity"] else 0)

        if not grp["allowed"]:
            blocked_identities += 1
            t_risk = await calculate_transient_bom_item_risk(rep_item, db, transient_lifecycle_data=None)
            evaluations.append(
                TransientProductEvaluation(
                    group_key=gkey,
                    part_number=grp["original_ipn"],
                    manufacturer=grp["manufacturer"] or None,
                    bom_line_ids=line_ids,
                    line_count=len(line_items),
                    required_quantity=req_qty_int,
                    purchase_quantity=req_qty_int,
                    quantity_missing=missing_qty,
                    stock_status=StockAvailabilityStatus.UNKNOWN,
                    priced=False,
                    source="blocked",
                    execution_type="BLOCKED_BY_GATEKEEPER",
                    reason=(
                        "A verified IPN → MPN mapping and canonical manufacturer are required before DigiKey lookup. | BOM quantity missing — cost cannot be estimated."
                        if missing_qty
                        else "A verified IPN → MPN mapping and canonical manufacturer are required before DigiKey lookup."
                    ),
                    transient_risk=t_risk,
                )
            )
            continue

        if verified_fetched_count >= req.max_components:
            failed_requests += 1
            t_risk = await calculate_transient_bom_item_risk(rep_item, db, transient_lifecycle_data=None)
            evaluations.append(
                TransientProductEvaluation(
                    group_key=gkey,
                    part_number=grp["part_number"],
                    manufacturer=grp["manufacturer"],
                    bom_line_ids=line_ids,
                    line_count=len(line_items),
                    required_quantity=req_qty_int,
                    purchase_quantity=req_qty_int,
                    quantity_missing=missing_qty,
                    stock_status=StockAvailabilityStatus.UNKNOWN,
                    priced=False,
                    source="digikey",
                    execution_type="BOUND_LIMIT_SKIPPED",
                    reason=f"Skipped: request bounded to max_components={req.max_components}.",
                    transient_risk=t_risk,
                )
            )
            continue

        if quota_exhausted_reason:
            failed_requests += 1
            t_risk = await calculate_transient_bom_item_risk(rep_item, db, transient_lifecycle_data=None)
            evaluations.append(
                TransientProductEvaluation(
                    group_key=gkey,
                    part_number=grp["part_number"],
                    manufacturer=grp["manufacturer"],
                    bom_line_ids=line_ids,
                    line_count=len(line_items),
                    required_quantity=req_qty_int,
                    purchase_quantity=req_qty_int,
                    quantity_missing=missing_qty,
                    stock_status=StockAvailabilityStatus.UNKNOWN,
                    priced=False,
                    source="digikey",
                    execution_type="FAILED",
                    reason=quota_exhausted_reason,
                    transient_risk=t_risk,
                )
            )
            continue

        verified_fetched_count += 1
        aliases = await _load_verified_aliases_for_identity(grp["identity"], db)
        pref_var = (
            req.preferred_variations.get(grp["original_ipn"])
            or req.preferred_variations.get(grp["part_number"])
        )

        product_data: Optional[DigiKeyProductData] = None
        coalesced = False
        err_msg: Optional[str] = None
        try:
            product_data, coalesced = await _singleflight_product_lookup(
                provider,
                mode="keyword_search",
                manufacturer=grp["identity"].manufacturer_canonical,
                target_mpn=grp["identity"].manufacturer_part_number,
                verified_aliases=aliases,
            )
        except DigiKeyClientError as exc:
            err_msg = _sanitize_text(str(exc))
            if exc.category == DigiKeyErrorCategory.QUOTA_EXHAUSTED:
                quota_exhausted_reason = err_msg
        except Exception as exc:
            err_msg = _sanitize_text(str(exc))

        if product_data is not None:
            if not coalesced:
                actual_digikey_requests += 1
            lc_data = provider._to_lifecycle_data(
                product=product_data,
                fallback_manufacturer=grp["identity"].manufacturer_canonical,
                fallback_mpn=grp["identity"].manufacturer_part_number,
            )
            t_risk = await calculate_transient_bom_item_risk(
                rep_item,
                db,
                transient_lifecycle_data=lc_data,
                transient_rohs_status=product_data.rohs_status,
            )
            ev = evaluate_product_for_quantity(
                product_data,
                group_key=gkey,
                part_number=grp["original_ipn"],
                required_quantity=grp["required_quantity"],
                bom_line_ids=line_ids,
                execution_type="DATABASE_HIT" if coalesced else "ACTUAL_DIGIKEY_REQUEST",
                preferred_variation_dkpn=pref_var,
                transient_risk=t_risk,
                quantity_missing=missing_qty,
            )
            evaluations.append(ev)
        else:
            failed_requests += 1
            t_risk = await calculate_transient_bom_item_risk(rep_item, db, transient_lifecycle_data=None)
            evaluations.append(
                TransientProductEvaluation(
                    group_key=gkey,
                    part_number=grp["original_ipn"],
                    manufacturer=grp["manufacturer"] or None,
                    manufacturer_part_number=grp["identity"].manufacturer_part_number,
                    bom_line_ids=line_ids,
                    line_count=len(line_items),
                    required_quantity=req_qty_int,
                    purchase_quantity=req_qty_int,
                    quantity_missing=missing_qty,
                    stock_status=StockAvailabilityStatus.UNKNOWN,
                    priced=False,
                    source="digikey",
                    execution_type="FAILED",
                    retrieved_at=datetime.now(timezone.utc).isoformat(),
                    reason=err_msg or "No exact verified match returned by DigiKey.",
                    transient_risk=t_risk,
                )
            )

    return aggregate_bom_cost_report(
        bom_id=bom_id,
        bom_name=bom.name,
        provider=provider.source_name,
        total_line_items=len(bom_items),
        evaluations=evaluations,
        blocked_identities=blocked_identities,
        failed_requests=failed_requests,
        actual_digikey_requests=actual_digikey_requests,
        historical_nexar_preserved_count=len(nexar_ipns),
        provider_telemetry=get_provider_metrics_and_quota(provider),
    )


@router.post("/part/details", response_model=TransientProductEvaluation)
async def fetch_single_part_product_details(
    body: ProductDetailsLookupRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """
    Explicit on-demand single-component DigiKey Product Details (or Keyword Search) lookup.
    Requires authenticated user + strict identity verification. Strictly non-persistent.
    """
    bom_item_obj: Optional[BOMItem] = None
    raw_desc: Optional[str] = None
    if body.bom_item_id:
        bom_item_res = await db.execute(select(BOMItem).where(BOMItem.id == body.bom_item_id))
        bom_item_obj = bom_item_res.scalars().first()
        if bom_item_obj is not None:
            await get_authorized_bom(str(bom_item_obj.bom_id), current_user, db)
            raw_desc = (bom_item_obj.original_description or "").strip() or None

    identity = await IdentityResolver.resolve(
        body.part_number.strip(),
        body.manufacturer.strip(),
        db,
        raw_description=raw_desc,
    )
    if not IdentityResolver.can_lookup_lifecycle(identity):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Identity gatekeeper blocked lookup ({identity.resolution_status}): verified MPN and canonical manufacturer required.",
        )

    try:
        provider = provider_registry.get_default_provider()
    except (ProviderNotConfiguredError, UnknownProviderError) as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))

    if not isinstance(provider, DigiKeyLifecycleProvider):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active lifecycle provider must be DigiKey to fetch transient product details.",
        )

    aliases = await _load_verified_aliases_for_identity(identity, db)
    target_pn = (body.product_number or identity.manufacturer_part_number or "").strip()
    mode = "product_details" if body.use_product_details_endpoint and target_pn else "keyword_search"

    try:
        product_data, coalesced = await _singleflight_product_lookup(
            provider,
            mode=mode,
            manufacturer=identity.manufacturer_canonical,
            target_mpn=identity.manufacturer_part_number,
            product_number=target_pn,
            verified_aliases=aliases,
        )
    except DigiKeyClientError as exc:
        code = (
            status.HTTP_429_TOO_MANY_REQUESTS
            if exc.category in (DigiKeyErrorCategory.RATE_LIMIT, DigiKeyErrorCategory.QUOTA_EXHAUSTED)
            else status.HTTP_502_BAD_GATEWAY
        )
        raise HTTPException(status_code=code, detail=_sanitize_text(str(exc)))

    if product_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No verified exact DigiKey match found for this component.",
        )

    pcn_summary: Optional[PcnLookupResult] = None
    pcn_dkpn = (product_data.digikey_product_number or target_pn or "").strip()
    if body.include_pcn:
        try:
            pcn_summary = await provider.lookup_pcns(
                product_number=pcn_dkpn,
                expected_mpn=product_data.matched_mpn or identity.manufacturer_part_number,
                expected_manufacturer=product_data.canonical_manufacturer or identity.manufacturer_canonical,
                require_confirmed_subscription=True,
            )
        except DigiKeyClientError as exc:
            pcn_summary = PcnLookupResult(
                status="UNAVAILABLE",
                message=_sanitize_text(str(exc)),
                subscription_confirmed=bool(getattr(settings, "DIGIKEY_PCN_ENDPOINT_CONFIRMED", False)),
                retrieved_at=datetime.now(timezone.utc),
            )
    else:
        sub_confirmed = bool(getattr(settings, "DIGIKEY_PCN_ENDPOINT_CONFIRMED", False))
        pcn_summary = PcnLookupResult(
            status="UNSUPPORTED_SUBSCRIPTION" if not sub_confirmed else "NOT_REQUESTED",
            message=(
                "DigiKey ProductChangeNotifications endpoint access has not been confirmed for this "
                "application subscription (DIGIKEY_PCN_ENDPOINT_CONFIRMED=False)."
                if not sub_confirmed
                else "PCN lookup not requested; enable Check PCNs to query DigiKey ProductChangeNotifications."
            ),
            subscription_confirmed=sub_confirmed,
            retrieved_at=datetime.now(timezone.utc),
        )

    qty_missing = bool(body.quantity_missing or body.required_quantity is None)
    effective_qty = 0.0 if qty_missing else float(body.required_quantity or 0.0)

    t_risk: Optional[dict] = None
    if body.bom_item_id:
        bom_item_res = await db.execute(select(BOMItem).where(BOMItem.id == body.bom_item_id))
        bom_item_obj = bom_item_res.scalars().first()
        if bom_item_obj is not None:
            await get_authorized_bom(str(bom_item_obj.bom_id), current_user, db)
            if bom_item_obj.quantity is None:
                qty_missing = True
                effective_qty = 0.0
            lc_data = provider._to_lifecycle_data(
                product=product_data,
                fallback_manufacturer=identity.manufacturer_canonical,
                fallback_mpn=identity.manufacturer_part_number,
            )
            t_risk = await calculate_transient_bom_item_risk(
                bom_item_obj,
                db,
                transient_lifecycle_data=lc_data,
                transient_rohs_status=product_data.rohs_status,
                manufacturer_override=identity.manufacturer_canonical,
            )

    return evaluate_product_for_quantity(
        product_data,
        group_key=f"PART::{_canonical_mfr_key(identity.manufacturer_canonical)}::{identity.original_part_number}",
        part_number=identity.original_part_number,
        required_quantity=effective_qty,
        execution_type="DATABASE_HIT" if coalesced else "ACTUAL_DIGIKEY_REQUEST",
        preferred_variation_dkpn=body.preferred_variation,
        pcn_summary=pcn_summary,
        transient_risk=t_risk,
        quantity_missing=qty_missing,
    )
