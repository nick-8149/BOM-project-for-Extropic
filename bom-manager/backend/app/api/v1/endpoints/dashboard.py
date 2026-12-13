from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from typing import Dict, Any, List
from datetime import datetime, date

from app.database import get_db
from app.models.models import (
    BOM, BOMItem, Part, PartManufacturer, PartNumberMapping, PartSupplier, Supplier,
    LifecycleInfo, ComplianceInfo, RiskAssessment, PCN, ReplacementCandidate
)
from app.models.lifecycle import PartIdentityLifecycle
from app.config import settings
from app.api.v1.deps import get_current_user
from app.services.compliance_policy import resolve_compliance_record
from app.services.identity.resolver import (
    IdentityResolver,
    load_mfr_identity_candidates,
    pil_matches_identity,
)
from app.services.lifecycle.registry import provider_registry
from app.services.lifecycle.trust_policy import (
    FreshnessStatus,
    ensure_utc_datetime,
    evaluate_lifecycle_freshness,
    get_cache_policy_summary,
    get_provider_display_name,
    get_provider_metrics_and_quota,
    is_live_production_provider,
    is_verified_lifecycle_record,
    normalize_provider_name,
)

router = APIRouter()

@router.get("/overview")
async def get_dashboard_overview(
    db: AsyncSession = Depends(get_db),
    current_user = Depends(get_current_user)
):
    # 1. Fetch user's BOMs
    boms_res = await db.execute(
        select(BOM)
        .where(BOM.uploaded_by == current_user.id)
        .order_by(BOM.uploaded_at.desc())
    )
    boms = boms_res.scalars().all()
    total_boms = len(boms)

    # 2. Fetch all Parts in Catalog
    parts_res = await db.execute(
        select(Part)
        .options(
            selectinload(Part.lifecycle_info),
            selectinload(Part.compliance_info),
            selectinload(Part.suppliers).selectinload(PartSupplier.supplier)
        )
    )
    parts = parts_res.scalars().all()
    total_components = len(parts)

    # 2.5 Fetch verified PartIdentityLifecycle records (trusted real providers: Nexar, DigiKey)
    cache_ttl_days = getattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)
    pil_res = await db.execute(select(PartIdentityLifecycle))
    all_pil = pil_res.scalars().all()
    verified_all_pil = [
        p for p in all_pil if is_verified_lifecycle_record(p, ttl_days=cache_ttl_days, allow_stale=True)
    ]
    verified_eval_by_ipn = {
        p.internal_part_number: evaluate_lifecycle_freshness(p, ttl_days=cache_ttl_days)
        for p in verified_all_pil
    }
    freshness_summary = {
        "fresh": 0,
        "stale": 0,
        "historical": 0,
        "expired": 0,
        "unknown": 0,
    }
    for p in all_pil:
        if p.internal_part_number in verified_eval_by_ipn:
            st = verified_eval_by_ipn[p.internal_part_number].freshness_status.value.lower()
            freshness_summary[st] = freshness_summary.get(st, 0) + 1
        elif normalize_provider_name(p.provider) == "digikey" and p.lookup_status == "SUCCESS":
            ev = evaluate_lifecycle_freshness(p, ttl_days=cache_ttl_days)
            st = ev.freshness_status.value.lower()
            freshness_summary[st] = freshness_summary.get(st, 0) + 1
            verified_eval_by_ipn[p.internal_part_number] = ev

    verified_real_pil = [
        p for p in verified_all_pil
        if not verified_eval_by_ipn[p.internal_part_number].retention_expired
    ]
    verified_nexar_pil = [p for p in verified_real_pil if normalize_provider_name(p.provider) == "nexar"]
    verified_digikey_pil = [p for p in verified_real_pil if normalize_provider_name(p.provider) == "digikey"]
    failed_pil_count = sum(1 for p in all_pil if p.lookup_status == "FAILED")
    blocked_pil_count = sum(1 for p in all_pil if p.lookup_status == "BLOCKED")
    pil_by_ipn = {p.internal_part_number: p for p in all_pil}

    # 3. Fetch user's BOM items first so dashboard reflects real BOM scope
    user_bom_ids = [b.id for b in boms]
    matched_components = 0
    match_quality = {
        "matched": 0,
        "review": 0,
        "unmatched": 0
    }
    high_risk_components_count = 0
    risk_distribution = {
        "Low": 0,
        "Medium": 0,
        "High": 0,
        "Critical": 0
    }

    lifecycle_distribution = {
        "Active": 0,
        "NRND": 0,
        "Obsolete": 0,
        "Deprecated": 0,
        "Unknown": 0
    }
    compliance_overview = {
        "compliant": 0,
        "non_compliant": 0,
        "unknown": 0,
        "not_applicable": 0,
    }
    obsolete_count = 0
    compliance_issues_count = 0
    verified_manufacturer_identities = 0
    unresolved_identities = 0
    verified_lifecycle_coverage = 0
    unique_pn_set = set()
    session_sync_items: List[Dict[str, Any]] = []

    all_bom_items = []
    if user_bom_ids:
        items_res = await db.execute(
            select(BOMItem)
            .options(
                selectinload(BOMItem.risk_assessment),
                selectinload(BOMItem.matched_part).selectinload(Part.lifecycle_info),
                selectinload(BOMItem.matched_part).selectinload(Part.compliance_info),
                selectinload(BOMItem.matched_part).selectinload(Part.suppliers).selectinload(PartSupplier.supplier),
                selectinload(BOMItem.bom)
            )
            .where(BOMItem.bom_id.in_(user_bom_ids))
        )
        all_bom_items = items_res.scalars().all()

        mappings_res = await db.execute(
            select(PartNumberMapping).options(selectinload(PartNumberMapping.manufacturer))
        )
        preloaded_mappings = {m.internal_part_number: m for m in mappings_res.scalars().all()}
        verified_mfr_map = await load_mfr_identity_candidates(db, verified_only=True)

        for item in all_bom_items:
            pn_clean = (item.original_part_number or "").strip()
            if pn_clean:
                unique_pn_set.add(pn_clean.upper())

            v_status = item.validation_status or "Unmatched"
            if v_status == "Matched":
                match_quality["matched"] += 1
                matched_components += 1
            elif v_status == "Unmatched":
                match_quality["unmatched"] += 1
            else:
                match_quality["review"] += 1

            # Identity Verification Coverage (strictly separated from catalog matching)
            ident = await IdentityResolver.resolve(
                pn_clean,
                (item.original_manufacturer or "").strip(),
                db,
                preloaded_mappings=preloaded_mappings,
                preloaded_mfr_identities=verified_mfr_map,
                raw_description=(item.original_description or "").strip(),
            )
            if IdentityResolver.can_lookup_lifecycle(ident) or len(ident.verified_identities) > 0:
                verified_manufacturer_identities += 1
            else:
                unresolved_identities += 1

            # Verified Lifecycle Distribution (never assume missing/seed/expired is Active; isolate by OEM)
            pil = pil_by_ipn.get(item.original_part_number)
            if pil and not pil_matches_identity(pil, ident):
                pil = None
            pil_ev = verified_eval_by_ipn.get(item.original_part_number) if pil else None
            sync_lc_status = "Unknown"
            sync_lc_provider = None
            sync_lc_usable = False
            if pil and pil_ev and pil_ev.risk_evidence_usable and pil.lifecycle_status:
                verified_lifecycle_coverage += 1
                sync_lc_usable = True
                sync_lc_provider = normalize_provider_name(pil.provider)
                lc_title = pil.lifecycle_status.strip().upper()
                if lc_title == "ACTIVE":
                    lifecycle_distribution["Active"] += 1
                    sync_lc_status = "Active"
                elif lc_title == "NRND":
                    lifecycle_distribution["NRND"] += 1
                    sync_lc_status = "NRND"
                elif lc_title == "OBSOLETE":
                    lifecycle_distribution["Obsolete"] += 1
                    obsolete_count += 1
                    sync_lc_status = "Obsolete"
                elif lc_title in {"DEPRECATED", "EOL"}:
                    lifecycle_distribution["Deprecated"] += 1
                    sync_lc_status = "Deprecated"
                else:
                    lifecycle_distribution["Unknown"] += 1
                    sync_lc_status = "Unknown"
            else:
                lifecycle_distribution["Unknown"] += 1

            # Verified Compliance Distribution (evidenceless default entries stay Unknown)
            comp_resolved = resolve_compliance_record(
                item.matched_part.compliance_info if item.matched_part else None
            )
            eff_rohs = comp_resolved["effective_rohs_status"].upper()
            if eff_rohs == "NON-COMPLIANT":
                compliance_overview["non_compliant"] += 1
                compliance_issues_count += 1
            elif eff_rohs == "COMPLIANT":
                compliance_overview["compliant"] += 1
            elif eff_rohs == "NOT APPLICABLE":
                compliance_overview["not_applicable"] += 1
            else:
                compliance_overview["unknown"] += 1

            # Risk Assessment distribution
            sync_risk_level = "Medium"
            sync_high_risk = False
            if item.risk_assessment:
                score = item.risk_assessment.overall_risk_score or 0.0
                if score >= 85.0:
                    risk_distribution["Critical"] += 1
                    high_risk_components_count += 1
                    sync_risk_level = "Critical"
                    sync_high_risk = True
                elif score >= 70.0:
                    risk_distribution["High"] += 1
                    high_risk_components_count += 1
                    sync_risk_level = "High"
                    sync_high_risk = True
                elif score >= 40.0:
                    risk_distribution["Medium"] += 1
                    sync_risk_level = "Medium"
                else:
                    risk_distribution["Low"] += 1
                    sync_risk_level = "Low"
            else:
                risk_distribution["Medium"] += 1

            session_sync_items.append({
                "bom_item_id": item.id,
                "part_number": pn_clean,
                "resolved_mpn": ident.manufacturer_part_number,
                "canonical_manufacturer": ident.manufacturer_canonical,
                "effective_lifecycle_status": sync_lc_status,
                "lifecycle_usable": sync_lc_usable,
                "lifecycle_provider": sync_lc_provider,
                "freshness_status": pil_ev.freshness_status.value if pil_ev else "UNKNOWN",
                "rohs_status": eff_rohs,
                "risk_level": sync_risk_level,
                "high_risk": sync_high_risk,
            })
    else:
        # Fallback to catalog metrics only when user has uploaded 0 BOMs
        for p in parts:
            lifecycle_distribution["Unknown"] += 1
            comp_resolved = resolve_compliance_record(p.compliance_info)
            eff_rohs = comp_resolved["effective_rohs_status"].upper()
            if eff_rohs == "NON-COMPLIANT":
                compliance_overview["non_compliant"] += 1
                compliance_issues_count += 1
            elif eff_rohs == "COMPLIANT":
                compliance_overview["compliant"] += 1
            elif eff_rohs == "NOT APPLICABLE":
                compliance_overview["not_applicable"] += 1
            else:
                compliance_overview["unknown"] += 1

    total_bom_items = len(all_bom_items)
    unique_components_count = len(unique_pn_set)
    effective_total_components = total_bom_items if total_bom_items > 0 else total_components

    # 6. EOL Timeline
    eol_list = []
    for p in parts:
        if p.lifecycle_info and p.lifecycle_info.eol_date:
            eol_date_val = p.lifecycle_info.eol_date
            years_rem = p.lifecycle_info.years_to_eol
            
            # Simple risk mapping
            risk = "Low"
            if years_rem is not None:
                if years_rem <= 1.0:
                    risk = "Critical"
                elif years_rem <= 2.0:
                    risk = "High"
                elif years_rem <= 5.0:
                    risk = "Medium"

            eol_list.append({
                "part_number": p.part_number,
                "eol_date": eol_date_val.isoformat(),
                "years_remaining": round(years_rem, 2) if years_rem is not None else 0.0,
                "risk": risk
            })
    eol_list.sort(key=lambda x: x["years_remaining"])
    
    # 7. Components requiring attention (sort by risk score or priority conditions)
    attention_list = []
    for item in all_bom_items:
        score = item.risk_assessment.overall_risk_score if item.risk_assessment else 0.0
        level = item.risk_assessment.risk_level if item.risk_assessment else "Low"
        
        issue = None
        priority = "Low"

        # Determine issue, priority, and lifecycle with provenance & freshness
        pil = pil_by_ipn.get(item.original_part_number)
        pil_ev = verified_eval_by_ipn.get(item.original_part_number)
        item_freshness = pil_ev.freshness_status.value if pil_ev else FreshnessStatus.UNKNOWN.value
        item_refresh_required = pil_ev.refresh_required if pil_ev else True
        item_retrieved_at = ensure_utc_datetime(pil.retrieved_at).isoformat() if (pil and pil.retrieved_at) else None

        if pil and pil_ev and pil_ev.risk_evidence_usable:
            item_lifecycle = pil.lifecycle_status or "Unknown"
            item_provenance = normalize_provider_name(pil.provider) or "unknown"
            is_obsolete = bool(pil.is_obsolete or (pil.lifecycle_status and pil.lifecycle_status.upper() == "OBSOLETE"))
        elif pil and pil_ev and pil_ev.retention_expired:
            item_lifecycle = "Unavailable (Expired)"
            item_provenance = normalize_provider_name(pil.provider) or "unknown"
            is_obsolete = False
        elif item.matched_part and item.matched_part.lifecycle_info:
            item_lifecycle = item.matched_part.lifecycle_info.lifecycle_status or "Unknown"
            item_provenance = item.matched_part.lifecycle_info.provider or "unresolved"
            is_obsolete = bool(item_lifecycle and item_lifecycle.upper() == "OBSOLETE")
        else:
            item_lifecycle = "Unknown"
            item_provenance = normalize_provider_name(pil.provider) if (pil and pil.provider) else "unknown"
            is_obsolete = False

        if is_obsolete:
            issue = "Obsolete Part"
            priority = "Critical"
        elif pil_ev and pil_ev.retention_expired:
            issue = "Lifecycle Cache Expired (Refresh Required)"
            priority = "High"
        elif item.matched_part and item.matched_part.lifecycle_info and item.matched_part.lifecycle_info.years_to_eol is not None and item.matched_part.lifecycle_info.years_to_eol <= 1.0:
            issue = "EOL Approaching"
            priority = "High"
        elif (
            item.matched_part
            and resolve_compliance_record(item.matched_part.compliance_info)["effective_rohs_status"] == "Non-Compliant"
        ):
            issue = "Compliance Issue"
            priority = "High"
        elif item.confidence_score < 70.0:
            issue = "Low Match Confidence"
            priority = "Medium"
        elif item.validation_status == "Unmatched":
            issue = "Unmatched Part"
            priority = "High"

        # If it has a high overall risk score but no specific issue matched, label generic
        if not issue and score >= 40.0:
            issue = "High Sourcing/Lifecycle Risk"
            priority = "High" if score >= 70.0 else "Medium"

        if issue:
            attention_list.append({
                "id": item.id,
                "part_number": item.original_part_number,
                "issue": issue,
                "risk_score": score,
                "priority": priority,
                "lifecycle": item_lifecycle,
                "provenance": item_provenance,
                "freshness_status": item_freshness,
                "refresh_required": item_refresh_required,
                "retrieved_at": item_retrieved_at,
                "is_cached": bool(pil and pil.lookup_status == "SUCCESS"),
                "bom_id": item.bom_id,
                "bom_name": item.bom.name
            })
    
    attention_list.sort(key=lambda x: (-x["risk_score"] if x["risk_score"] else 0.0, x["priority"] == "Critical", x["priority"] == "High"))

    # 8. Supplier sourcing risk (BOM-scoped when BOM items exist)
    supplier_risk = {
        "multi_source": 0,
        "limited_source": 0,
        "single_source": 0,
        "single_source_parts": []
    }
    if all_bom_items:
        for item in all_bom_items:
            p = item.matched_part
            approved_suppliers = [ps for ps in (p.suppliers if p else []) if ps.is_approved]
            count = len(approved_suppliers)
            if count >= 3:
                supplier_risk["multi_source"] += 1
            elif count == 2:
                supplier_risk["limited_source"] += 1
            else:
                supplier_risk["single_source"] += 1
                if count == 1 and p:
                    supplier_risk["single_source_parts"].append({
                        "id": p.id,
                        "part_number": p.part_number,
                        "supplier_name": approved_suppliers[0].supplier.name,
                        "supplier_part_number": approved_suppliers[0].supplier_part_number,
                    })
    else:
        for p in parts:
            approved_suppliers = [ps for ps in p.suppliers if ps.is_approved]
            count = len(approved_suppliers)
            if count >= 3:
                supplier_risk["multi_source"] += 1
            elif count == 2:
                supplier_risk["limited_source"] += 1
            elif count == 1:
                supplier_risk["single_source"] += 1
                supplier_risk["single_source_parts"].append({
                    "id": p.id,
                    "part_number": p.part_number,
                    "supplier_name": approved_suppliers[0].supplier.name,
                    "supplier_part_number": approved_suppliers[0].supplier_part_number
                })
            else:
                supplier_risk["single_source"] += 1 # 0 suppliers is also a risk

    # 9. Replacement opportunities
    rep_res = await db.execute(
        select(ReplacementCandidate)
        .options(
            selectinload(ReplacementCandidate.original_part),
            selectinload(ReplacementCandidate.replacement_part)
        )
        .order_by(ReplacementCandidate.created_at.desc())
        .limit(10)
    )
    reps = rep_res.scalars().all()
    replacements_list = []
    for r in reps:
        replacements_list.append({
            "original_part_number": r.original_part.part_number,
            "original_lifecycle": r.original_part.lifecycle_info.lifecycle_status if r.original_part.lifecycle_info else "Unknown",
            "replacement_part_number": r.replacement_part.part_number,
            "confidence_score": r.confidence_score,
            "review_status": r.action_taken or "Suggested"
        })

    # 10. PCN Alerts
    pcn_res = await db.execute(
        select(PCN)
        .options(selectinload(PCN.part))
        .order_by(PCN.created_at.desc())
        .limit(10)
    )
    pcns = pcn_res.scalars().all()
    alerts_list = []
    for p in pcns:
        severity = "Medium"
        if "eol" in p.change_type.lower() or "end of life" in p.change_type.lower():
            severity = "High"
        
        alerts_list.append({
            "id": p.id,
            "severity": severity,
            "title": f"{p.change_type}: {p.part.part_number}",
            "timestamp": p.created_at.isoformat() if p.created_at else datetime.utcnow().isoformat(),
            "description": p.description
        })

    # 11. Recent BOM activity (computed from already-loaded BOM items to avoid N+1 SQL queries)
    scores_by_bom: Dict[str, List[float]] = {}
    for item in all_bom_items:
        if item.risk_assessment is not None:
            scores_by_bom.setdefault(str(item.bom_id), []).append(item.risk_assessment.overall_risk_score)

    recent_boms_list = []
    for b in boms[:5]:
        match_rate = (b.matched_items / b.total_items * 100) if b.total_items > 0 else 0.0
        item_scores = scores_by_bom.get(str(b.id), [])
        avg_risk = round(sum(item_scores) / len(item_scores), 2) if item_scores else 0.0

        recent_boms_list.append({
            "id": b.id,
            "name": b.name,
            "uploaded_at": b.uploaded_at.isoformat(),
            "total_items": b.total_items,
            "match_rate": round(match_rate, 2),
            "risk_score": avg_risk,
            "status": b.status
        })

    # Scope provenance counts to user's BOM IPNs when uploaded BOMs exist (do not mix global admin tables)
    user_ipns = {(i.original_part_number or "").strip() for i in all_bom_items if (i.original_part_number or "").strip()}
    scoped_all_pil = [p for p in all_pil if p.internal_part_number in user_ipns] if all_bom_items else all_pil
    scoped_verified_real = [p for p in verified_real_pil if p.internal_part_number in user_ipns] if all_bom_items else verified_real_pil
    scoped_verified_nexar = [p for p in verified_nexar_pil if p.internal_part_number in user_ipns] if all_bom_items else verified_nexar_pil
    scoped_verified_digikey = [p for p in verified_digikey_pil if p.internal_part_number in user_ipns] if all_bom_items else verified_digikey_pil
    scoped_failed = sum(1 for p in scoped_all_pil if p.lookup_status == "FAILED")
    scoped_blocked = sum(1 for p in scoped_all_pil if p.lookup_status == "BLOCKED")
    scoped_freshness = {"fresh": 0, "stale": 0, "historical": 0, "expired": 0, "unknown": 0}
    for p in scoped_all_pil:
        ev_s = verified_eval_by_ipn.get(p.internal_part_number)
        if ev_s:
            st = ev_s.freshness_status.value.lower()
            scoped_freshness[st] = scoped_freshness.get(st, 0) + 1

    active_norm = normalize_provider_name(settings.LIFECYCLE_PROVIDER)
    instantiated_provider = (
        provider_registry.get_provider(active_norm)
        if active_norm in provider_registry.list_providers()
        else None
    )
    telemetry = get_provider_metrics_and_quota(instantiated_provider)

    return {
        "summary": {
            "total_components": effective_total_components,
            "total_bom_items": total_bom_items,
            "unique_components": unique_components_count,
            "catalog_parts_count": total_components,
            "matched_components": matched_components,
            "catalog_matches": match_quality["matched"],
            "unmatched_components": match_quality["unmatched"],
            "verified_manufacturer_identities": verified_manufacturer_identities,
            "unresolved_identities": unresolved_identities,
            "verified_lifecycle_coverage": verified_lifecycle_coverage,
            "verified_lifecycle_pct": round((verified_lifecycle_coverage / total_bom_items) * 100, 1) if total_bom_items > 0 else 0.0,
            "high_risk_components": high_risk_components_count,
            "obsolete_components": obsolete_count,
            "compliance_issues": compliance_issues_count,
            "unverified_compliance_count": compliance_overview["unknown"],
            "total_boms": total_boms
        },
        "provenance": {
            "verified_real_records": len(scoped_verified_real),
            "verified_nexar_records": len(scoped_verified_nexar),
            "verified_digikey_records": len(scoped_verified_digikey),
            "failed_lookup_records": scoped_failed,
            "blocked_lookup_records": scoped_blocked,
            "demo_catalog_records": sum(1 for p in parts if p.lifecycle_info and p.lifecycle_info.lifecycle_status),
            "active_provider": settings.LIFECYCLE_PROVIDER,
            "provider_display_name": get_provider_display_name(active_norm),
            "is_live_provider_active": is_live_production_provider(active_norm),
            "is_nexar_active": False,
            "is_digikey_active": active_norm == "digikey",
            "counter_scope": telemetry["counter_scope"],
            "provider_metrics": telemetry["metrics"],
            "rate_limit": telemetry["rate_limit"],
            "outbound_guard": telemetry.get("outbound_guard"),
            "freshness_summary": scoped_freshness,
            "cache_policy": get_cache_policy_summary(settings),
        },
        "lifecycle_distribution": lifecycle_distribution,
        "risk_distribution": risk_distribution,
        "components_requiring_attention": attention_list[:10],
        "compliance_overview": compliance_overview,
        "eol_timeline": eol_list[:10],
        "recent_boms": recent_boms_list,
        "match_quality": match_quality,
        "supplier_risk": supplier_risk,
        "replacement_opportunities": replacements_list,
        "recent_alerts": alerts_list,
        "session_sync_items": session_sync_items,
    }
