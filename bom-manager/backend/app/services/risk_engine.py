from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.config import settings
from app.models.lifecycle import PartIdentityLifecycle
from app.models.models import BOMItem, Part, PartNumberMapping, PartSupplier, RiskAssessment
from app.services.compliance_policy import resolve_compliance_record
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from app.services.identity.manufacturer_parser import ManufacturerParser
from app.services.identity.part_classifier import PartClassifier
from app.services.identity.resolver import (
    IdentityResolver,
    _deduplicate_oems,
    load_mfr_identity_candidates,
    pil_matches_identity,
)
from app.services.lifecycle.trust_policy import (
    FreshnessStatus,
    ensure_utc_datetime,
    evaluate_lifecycle_freshness,
    get_provider_display_name,
    is_verified_lifecycle_record,
    normalize_provider_name,
)

# ── PHASE 8C RISK ENGINE ─────────────────────────────────────────────────────
# Weighted scoring formula (0.25 Lifecycle + 0.20 EOL + 0.15 Supplier +
# 0.20 Compliance + 0.20 Match Confidence) is strictly preserved.
# - Persisted assessments use historical Nexar baseline or uncertainty baseline
#   while DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False (no DigiKey DB persistence).
# - Transient assessments accept in-memory DigiKey lifecycle data without DB writes.
# ──────────────────────────────────────────────────────────────────────────────


@dataclass
class ComputedRiskBreakdown:
    overall_risk_score: float
    risk_level: str
    lifecycle_risk: float
    eol_risk: float
    supplier_risk: float
    compliance_risk: float
    match_confidence_risk: float
    notes: str
    risk_basis: str  # HISTORICAL_NEXAR_BASELINE | CURRENT_VERIFIED | TRANSIENT_DIGIKEY | UNVERIFIED_UNCERTAINTY
    is_historical_evidence: bool
    evidence_provider: Optional[str] = None
    evidence_retrieved_at: Optional[datetime] = None
    catalog_confidence: float = 0.0
    identity_status: str = "UNKNOWN"
    compliance_evidence_status: str = "MISSING"
    risk_contributions: Dict[str, Any] = field(default_factory=dict)


def _fallback_identity_check(item: BOMItem) -> tuple[bool, str]:
    """Consistent offline identity fallback honoring custom components, distributors, and same-OEM dedup."""
    pn = (item.original_part_number or "").strip()
    mfr = (item.original_manufacturer or "").strip()
    desc = (item.original_description or "").strip()
    if not pn:
        return False, "MISSING_DATA"

    pn_cls = PartClassifier.classify(pn, description=desc, manufacturer=mfr)
    oems, dists = ManufacturerParser.parse_with_distributors(mfr)
    if not oems:
        return False, ("REQUIRES_MANUFACTURER_REVIEW" if dists else "MISSING_DATA")

    unique_oems, _ = _deduplicate_oems(oems)
    if len(unique_oems) > 1:
        return False, "AMBIGUOUS"

    _, mapping = unique_oems[0]
    if mapping.mapping_status == "POSSIBLE_ALIAS":
        return False, "REQUIRES_MANUFACTURER_REVIEW"
    if pn_cls in {"IPN", "CUSTOM"}:
        return False, "REQUIRES_MPN_MAPPING"
    if pn_cls == "AMBIGUOUS":
        return False, "AMBIGUOUS"
    return True, "RESOLVED"


def evaluate_risk_components(
    item: BOMItem,
    part: Optional[Part],
    pil_record: Optional[PartIdentityLifecycle],
    *,
    transient_lifecycle_data: Optional[Any] = None,
    transient_rohs_status: Optional[str] = None,
    allow_persistent_digikey: Optional[bool] = None,
    identity_resolved: Optional[bool] = None,
    identity_status: Optional[str] = None,
) -> ComputedRiskBreakdown:
    """
    Pure risk calculation preserving exact weights and scoring rules.
    Separates catalog PN matching from verified identity & compliance evidence.
    """
    catalog_confidence = float(item.confidence_score or 0.0)
    catalog_match_risk = max(0.0, 100.0 - catalog_confidence)

    lifecycle_source = "unknown"
    lifecycle_status: Optional[str] = None
    years_to_eol: Optional[float] = None
    has_real_lifecycle = False
    pil_freshness = FreshnessStatus.UNKNOWN
    pil_retention_expired = False
    risk_basis = "UNVERIFIED_UNCERTAINTY"
    is_historical = False
    evidence_provider: Optional[str] = None
    evidence_retrieved_at: Optional[datetime] = None

    if allow_persistent_digikey is None:
        allow_persistent_digikey = bool(getattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False))

    cache_ttl_days = getattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)

    if transient_lifecycle_data is not None:
        t_source = normalize_provider_name(getattr(transient_lifecycle_data, "source", None))
        if t_source in {"digikey", "nexar"}:
            lifecycle_source = t_source
            lifecycle_status = getattr(transient_lifecycle_data, "lifecycle_status", None)
            eol_dt = getattr(transient_lifecycle_data, "end_of_life_date", None)
            if eol_dt:
                eol_date_val = eol_dt.date() if isinstance(eol_dt, datetime) else eol_dt
                years_to_eol = (eol_date_val - date.today()).days / 365.25
            has_real_lifecycle = True
            pil_freshness = FreshnessStatus.FRESH
            risk_basis = "TRANSIENT_DIGIKEY" if t_source == "digikey" else "HISTORICAL_NEXAR_BASELINE"
            is_historical = t_source == "nexar"
            evidence_provider = t_source
            evidence_retrieved_at = ensure_utc_datetime(getattr(transient_lifecycle_data, "retrieved_at", None))
    elif pil_record is not None:
        pil_provider = normalize_provider_name(getattr(pil_record, "provider", None))
        if pil_provider == "digikey" and not allow_persistent_digikey:
            # Phase 8C safeguard: unconfirmed persisted DigiKey rows must not reduce risk or persist
            pil_retention_expired = True
            pil_freshness = FreshnessStatus.EXPIRED
            has_real_lifecycle = False
        elif is_verified_lifecycle_record(pil_record, ttl_days=cache_ttl_days, allow_stale=True):
            pil_eval = evaluate_lifecycle_freshness(pil_record, ttl_days=cache_ttl_days)
            pil_freshness = pil_eval.freshness_status
            lifecycle_source = pil_provider
            lifecycle_status = pil_record.lifecycle_status
            has_real_lifecycle = True
            evidence_provider = pil_provider
            evidence_retrieved_at = ensure_utc_datetime(getattr(pil_record, "retrieved_at", None))
            if pil_provider == "nexar":
                risk_basis = "HISTORICAL_NEXAR_BASELINE"
                is_historical = True
            else:
                risk_basis = "CURRENT_VERIFIED"
                is_historical = False
            if pil_record.end_of_life_date:
                years_to_eol = (pil_record.end_of_life_date.date() - date.today()).days / 365.25
        elif getattr(pil_record, "lookup_status", None) == "SUCCESS":
            pil_eval = evaluate_lifecycle_freshness(pil_record, ttl_days=cache_ttl_days)
            pil_freshness = pil_eval.freshness_status
            pil_retention_expired = pil_eval.retention_expired
            has_real_lifecycle = False

    if not has_real_lifecycle and part and part.lifecycle_info and part.lifecycle_info.lifecycle_status:
        # STEP 49 INTEGRITY ENFORCEMENT: ignore seed/demo lifecycle evidence
        lifecycle_source = "catalog_seed_unverified"
        lifecycle_status = None
        years_to_eol = None

    # 2. Lifecycle Status & EOL Risk (unchanged weights and thresholds)
    if lifecycle_status and has_real_lifecycle:
        status = lifecycle_status.upper()
        if status == "OBSOLETE":
            lifecycle_risk = 100.0
        elif status in {"EOL", "DEPRECATED"}:
            lifecycle_risk = 80.0
        elif status == "NRND":
            lifecycle_risk = 60.0
        elif status == "ACTIVE":
            lifecycle_risk = 0.0
        else:
            lifecycle_risk = 50.0

        if years_to_eol is not None:
            if years_to_eol <= 0:
                eol_risk = 100.0
            elif years_to_eol <= settings.EOL_ALERT_THRESHOLD_YEARS:
                eol_risk = 50.0 + (50.0 * (1.0 - (years_to_eol / settings.EOL_ALERT_THRESHOLD_YEARS)))
            else:
                eol_risk = 0.0
        else:
            eol_risk = 0.0 if status == "ACTIVE" else 50.0
    else:
        lifecycle_risk = 50.0
        eol_risk = 50.0

    # 3. Compliance and Supplier Risk
    comp_resolved = resolve_compliance_record(part.compliance_info if part else None)
    eff_rohs = comp_resolved["effective_rohs_status"].upper()
    if eff_rohs not in {"COMPLIANT", "NON-COMPLIANT", "NOT APPLICABLE"} and transient_rohs_status:
        t_rohs_low = transient_rohs_status.strip().lower()
        if "non" in t_rohs_low and "compliant" in t_rohs_low:
            eff_rohs = "NON-COMPLIANT"
            comp_resolved = {
                **comp_resolved,
                "effective_rohs_status": "Non-Compliant",
                "evidence_status": "TRANSIENT_DIGIKEY",
                "evidence_source": "DigiKey V4 (transient)",
            }
        elif "compliant" in t_rohs_low:
            eff_rohs = "COMPLIANT"
            comp_resolved = {
                **comp_resolved,
                "effective_rohs_status": "Compliant",
                "evidence_status": "TRANSIENT_DIGIKEY",
                "evidence_source": "DigiKey V4 (transient)",
            }
        elif "exempt" in t_rohs_low or "not applicable" in t_rohs_low:
            eff_rohs = "NOT APPLICABLE"
            comp_resolved = {
                **comp_resolved,
                "effective_rohs_status": "Not Applicable",
                "evidence_status": "TRANSIENT_DIGIKEY",
                "evidence_source": "DigiKey V4 (transient)",
            }
    if eff_rohs == "NON-COMPLIANT":
        compliance_risk = 100.0
    elif eff_rohs in {"COMPLIANT", "NOT APPLICABLE"}:
        compliance_risk = 0.0
    else:
        # Missing, unverified default, or Unknown compliance carries uncertainty risk
        compliance_risk = 50.0

    if part:
        if part.suppliers:
            unauthorized_count = sum(1 for ps in part.suppliers if ps.supplier and not ps.supplier.is_authorized)
            total_suppliers = len(part.suppliers)
            if unauthorized_count == total_suppliers:
                supplier_risk = 90.0
            elif unauthorized_count > 0:
                supplier_risk = 50.0
            else:
                supplier_risk = 0.0
        else:
            supplier_risk = 100.0
    else:
        supplier_risk = 100.0

    # Separate catalog string match confidence from verified manufacturer/MPN identity confidence
    resolved_id_flag = identity_resolved
    resolved_id_status = identity_status
    if resolved_id_flag is None:
        if has_real_lifecycle:
            resolved_id_flag = True
            resolved_id_status = "RESOLVED"
        else:
            resolved_id_flag, resolved_id_status = _fallback_identity_check(item)

    if not resolved_id_flag:
        match_confidence_risk = max(catalog_match_risk, 50.0)
    else:
        match_confidence_risk = catalog_match_risk

    # Weighted Overall Score Formula (strictly preserved: 0.25/0.20/0.15/0.20/0.20)
    overall_score = (
        lifecycle_risk * 0.25
        + eol_risk * 0.20
        + supplier_risk * 0.15
        + compliance_risk * 0.20
        + match_confidence_risk * 0.20
    )

    risk_level = "Low"
    if overall_score >= 70.0:
        risk_level = "High"
    elif overall_score >= 40.0:
        risk_level = "Medium"

    explanation_parts = []
    if has_real_lifecycle:
        provider_label = get_provider_display_name(lifecycle_source)
        if risk_basis == "TRANSIENT_DIGIKEY":
            explanation_parts.append(f"Transient live risk evaluated using {provider_label} lifecycle data (not persisted).")
        elif risk_basis == "HISTORICAL_NEXAR_BASELINE":
            explanation_parts.append(
                f"Risk evaluated using verified {provider_label} lifecycle data (historical baseline — not recently verified)."
            )
        elif pil_freshness == FreshnessStatus.STALE:
            explanation_parts.append(f"Risk evaluated using stale verified {provider_label} lifecycle data (refresh recommended).")
        else:
            explanation_parts.append(f"Risk evaluated using verified {provider_label} lifecycle data.")
    elif pil_freshness == FreshnessStatus.EXPIRED or pil_retention_expired:
        explanation_parts.append(
            "Cached lifecycle evidence expired or unconfirmed for local storage; scored with baseline uncertainty (refresh required)."
        )
    elif lifecycle_source == "seed/demo":
        explanation_parts.append("Real lifecycle data unavailable; using uncertainty baseline (seed/demo ignored).")
    else:
        explanation_parts.append("Real lifecycle data unavailable for this component (unknown status scored at baseline uncertainty).")

    if not resolved_id_flag:
        explanation_parts.append(f"Identity unresolved ({resolved_id_status}): catalog confidence ({catalog_confidence:.0f}%) separated from identity confidence.")
    if comp_resolved["evidence_status"] == "UNVERIFIED_DEFAULT":
        explanation_parts.append("Compliance unverified (default catalog entry lacks directive/certificate evidence).")
    if getattr(item, "quantity", None) is None:
        explanation_parts.append("BOM quantity missing (excluded from cost estimation; risk weights unchanged).")

    notes = " ".join(explanation_parts)
    contributions = {
        "lifecycle": {"weight": 0.25, "raw": round(lifecycle_risk, 2), "weighted": round(lifecycle_risk * 0.25, 2), "basis": "Verified lifecycle" if has_real_lifecycle else "Missing/unknown lifecycle baseline"},
        "eol": {"weight": 0.20, "raw": round(eol_risk, 2), "weighted": round(eol_risk * 0.20, 2), "basis": "Forecast EOL horizon" if years_to_eol is not None else "Missing/unavailable EOL date"},
        "supplier": {
            "weight": 0.15,
            "raw": round(supplier_risk, 2),
            "weighted": round(supplier_risk * 0.15, 2),
            "basis": (
                "Approved distributor channels"
                if (part and part.suppliers)
                else (
                    "No approved local catalog supplier links (DigiKey availability evaluated transiently)"
                    if risk_basis == "TRANSIENT_DIGIKEY"
                    else "No approved local catalog supplier links"
                )
            ),
        },
        "compliance": {"weight": 0.20, "raw": round(compliance_risk, 2), "weighted": round(compliance_risk * 0.20, 2), "basis": comp_resolved["evidence_source"]},
        "match_identity": {"weight": 0.20, "raw": round(match_confidence_risk, 2), "weighted": round(match_confidence_risk * 0.20, 2), "basis": f"Catalog {catalog_confidence:.0f}% / Identity {resolved_id_status}"},
    }

    return ComputedRiskBreakdown(
        overall_risk_score=round(overall_score, 2),
        risk_level=risk_level,
        lifecycle_risk=round(lifecycle_risk, 2),
        eol_risk=round(eol_risk, 2),
        supplier_risk=round(supplier_risk, 2),
        compliance_risk=round(compliance_risk, 2),
        match_confidence_risk=round(match_confidence_risk, 2),
        notes=notes,
        risk_basis=risk_basis,
        is_historical_evidence=is_historical,
        evidence_provider=evidence_provider,
        evidence_retrieved_at=evidence_retrieved_at,
        catalog_confidence=round(catalog_confidence, 2),
        identity_status=resolved_id_status or "UNKNOWN",
        compliance_evidence_status=comp_resolved["evidence_status"],
        risk_contributions=contributions,
    )


async def _load_part_and_pil(
    item: BOMItem,
    db: AsyncSession,
    *,
    manufacturer_override: Optional[str] = None,
) -> tuple[Optional[PartIdentityLifecycle], Optional[Part], bool, str]:
    pil_record = None
    if item.original_part_number:
        pil_res = await db.execute(
            select(PartIdentityLifecycle).where(
                PartIdentityLifecycle.internal_part_number == item.original_part_number
            )
        )
        pil_record = pil_res.scalars().first()

    part = None
    if item.matched_part_id:
        result = await db.execute(
            select(Part)
            .options(
                selectinload(Part.lifecycle_info),
                selectinload(Part.compliance_info),
                selectinload(Part.suppliers).selectinload(PartSupplier.supplier),
            )
            .where(Part.id == item.matched_part_id)
        )
        part = result.scalars().first()

    pn = (item.original_part_number or "").strip()
    mfr = (manufacturer_override or item.original_manufacturer or "").strip()
    desc = (item.original_description or "").strip()
    identity_resolved = True
    identity_status = "RESOLVED"
    ident = None

    if isinstance(db, AsyncSession) and pn:
        verified_mfr_map = await load_mfr_identity_candidates(db, verified_only=True)
        ident = await IdentityResolver.resolve(
            pn,
            mfr,
            db,
            preloaded_mfr_identities=verified_mfr_map,
            raw_description=desc,
        )
        if pil_record is not None:
            # Enforce strict OEM isolation whenever a manufacturer is present on the BOM line
            # or multiple conflicting/ambiguous OEMs exist. Preserve legacy single-part
            # pre-verified pil records only when mfr is absent and no OEM conflict exists.
            if (mfr or ident.resolution_status == "AMBIGUOUS") and not pil_matches_identity(pil_record, ident):
                pil_record = None

    has_verified_pil = (
        pil_record is not None
        and isinstance(getattr(pil_record, "verification_status", None), str)
        and pil_record.verification_status == "VERIFIED"
        and getattr(pil_record, "lookup_status", None) == "SUCCESS"
        and normalize_provider_name(getattr(pil_record, "provider", None)) in {"digikey", "nexar"}
    )
    if has_verified_pil:
        identity_resolved = True
        identity_status = "RESOLVED"
    elif ident is not None:
        if ident.resolution_status == "MISSING_DATA" and PartClassifier.classify(pn, description=desc, manufacturer=mfr) == "MPN" and part is not None:
            identity_resolved = True
            identity_status = "RESOLVED"
        else:
            identity_resolved = IdentityResolver.can_lookup_lifecycle(ident)
            identity_status = ident.resolution_status
    else:
        identity_resolved, identity_status = _fallback_identity_check(item)

    return pil_record, part, identity_resolved, identity_status


async def calculate_transient_bom_item_risk(
    item: BOMItem,
    db: AsyncSession,
    *,
    transient_lifecycle_data: Optional[Any] = None,
    transient_rohs_status: Optional[str] = None,
    manufacturer_override: Optional[str] = None,
) -> dict:
    """
    Compute BOM item risk in memory without persisting DigiKey-derived evidence
    into the SQLite database.
    """
    pil_record, part, id_resolved, id_status = await _load_part_and_pil(
        item,
        db,
        manufacturer_override=manufacturer_override,
    )
    computed = evaluate_risk_components(
        item,
        part,
        pil_record,
        transient_lifecycle_data=transient_lifecycle_data,
        transient_rohs_status=transient_rohs_status,
        identity_resolved=id_resolved,
        identity_status=id_status,
    )
    return {
        "bom_item_id": item.id,
        "overall_risk_score": computed.overall_risk_score,
        "risk_level": computed.risk_level,
        "lifecycle_risk": computed.lifecycle_risk,
        "eol_risk": computed.eol_risk,
        "supplier_risk": computed.supplier_risk,
        "compliance_risk": computed.compliance_risk,
        "match_confidence_risk": computed.match_confidence_risk,
        "catalog_confidence": computed.catalog_confidence,
        "identity_status": computed.identity_status,
        "compliance_evidence_status": computed.compliance_evidence_status,
        "risk_contributions": computed.risk_contributions,
        "notes": computed.notes,
        "risk_basis": computed.risk_basis,
        "is_historical_evidence": computed.is_historical_evidence,
        "evidence_provider": computed.evidence_provider,
        "evidence_retrieved_at": (
            computed.evidence_retrieved_at.isoformat() if computed.evidence_retrieved_at else None
        ),
        "persisted_to_database": False,
    }


async def calculate_bom_item_risk(
    item: BOMItem,
    db: AsyncSession,
) -> RiskAssessment:
    """
    Compute and persist weighted risk score (0-100) for a BOM item.
    Never persists new DigiKey-derived risk reductions while
    DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False.
    """
    pil_record, part, id_resolved, id_status = await _load_part_and_pil(item, db)
    computed = evaluate_risk_components(
        item,
        part,
        pil_record,
        identity_resolved=id_resolved,
        identity_status=id_status,
    )

    assessment_result = await db.execute(
        select(RiskAssessment).where(RiskAssessment.bom_item_id == item.id)
    )
    db_assessment = assessment_result.scalars().first()

    if not db_assessment:
        db_assessment = RiskAssessment(
            bom_item_id=item.id,
            part_id=item.matched_part_id,
        )
        db.add(db_assessment)

    db_assessment.overall_risk_score = computed.overall_risk_score
    db_assessment.risk_level = computed.risk_level
    db_assessment.lifecycle_risk = computed.lifecycle_risk
    db_assessment.eol_risk = computed.eol_risk
    db_assessment.supplier_risk = computed.supplier_risk
    db_assessment.compliance_risk = computed.compliance_risk
    db_assessment.match_confidence_risk = computed.match_confidence_risk
    db_assessment.notes = computed.notes
    db_assessment.assessed_at = datetime.utcnow()

    await db.commit()
    await db.refresh(db_assessment)
    return db_assessment
