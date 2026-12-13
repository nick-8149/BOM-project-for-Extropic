"""
Phase 9 Verified AI Component Replacement & Deterministic Compatibility Service.

Orchestrates the end-to-end offline/authorized replacement workflow:
1. Extracts baseline specs from the customer's local catalog Part (plus optional
   Engineer-specified explicit specs).
2. Sends ONLY sanitized customer/local catalog metadata to Gemini (`digikey_data_sent_to_gemini=False`).
3. Rejects invalid, duplicate, empty, or self-referencing AI MPN suggestions.
4. Enforces strict identity verification + DigiKey Lookup V4 on every AI candidate
   and optionally on the original part AFTER Gemini generation (never creating
   auto-verified PartNumberMapping or PartNumberAlias entries).
5. Evaluates Phase 8C stock/MOQ/pricing & Phase 8D EOL/OBSOLETE/LTB/PCN status transiently.
6. Runs the deterministic, SI-unit-normalized CompatibilityEngine across all
   supported component families without trusting AI compatibility scores.
7. Ranks conservatively so Incompatible / Obsolete / Unverified candidates never
   outrank compatible active parts, and missing price is never treated as $0.00.
8. Enforces DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False (zero SQLite persistence
   of DigiKey product/pricing/compatibility data; human reviews go to AuditLog only).
"""

from __future__ import annotations

import inspect
import logging
import math
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.models.models import (
    AuditLog,
    Part,
    PartManufacturer,
    PartNumberAlias,
    ReplacementCandidate,
)
from app.services.compatibility.engine import (
    CompatibilityClassification,
    CompatibilityEvaluationResult,
    ParameterStatus,
    detect_component_category,
    evaluate_component_compatibility,
    extract_specs_from_part_data,
)
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from app.services.identity.resolver import IdentityResolver
from app.services.lifecycle.digikey_client import (
    DigiKeyClientError,
    DigiKeyErrorCategory,
    DigiKeyProductData,
    _sanitize_text,
)
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import MatchClassification, NormalizedLifecycle
from app.services.lifecycle.product_pricing import (
    StockAvailabilityStatus,
    evaluate_product_for_quantity,
)
from app.services.lifecycle.registry import (
    ProviderNotConfiguredError,
    UnknownProviderError,
    provider_registry,
)
from app.services.lifecycle.trust_policy import is_trusted_real_provider

from .prompts import build_candidate_generation_prompt, sanitize_prompt_input
from .providers import AIProvider, AIProviderError, get_ai_provider
from .schemas import (
    AIGeneratedCandidateBatchSchema,
    AISuggestedCandidateSchema,
    CandidateLifecycleOut,
    CandidateProcurementOut,
    HumanReplacementReviewRequest,
    HumanReplacementReviewResponse,
    OriginalPartVerifiedSummaryOut,
    ParameterComparisonOut,
    VerifiedReplacementCandidateOut,
    VerifyReplaceRequest,
    VerifyReplaceResponse,
)

logger = logging.getLogger(__name__)

_PLACEHOLDER_MPNS = {
    "",
    "N/A",
    "NA",
    "NONE",
    "NULL",
    "UNKNOWN",
    "TBD",
    "TBA",
    "TEST",
    "PLACEHOLDER",
}


def _norm_mpn_key(mpn: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", (mpn or "").strip().upper())


def _is_plausible_mpn(mpn: Optional[str]) -> bool:
    if not mpn or not isinstance(mpn, str):
        return False
    cleaned = mpn.strip()
    if len(cleaned) < 2 or len(cleaned) > 80:
        return False
    if cleaned.upper() in _PLACEHOLDER_MPNS:
        return False
    if any(ord(ch) < 32 for ch in cleaned):
        return False
    # Reject multi-word prose masquerading as an MPN
    if len(cleaned.split()) > 2:
        return False
    alnum = re.sub(r"[^A-Za-z0-9]", "", cleaned)
    return len(alnum) >= 2


def _iso_or_none(dt: Any) -> Optional[str]:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc).isoformat()
        return dt.astimezone(timezone.utc).isoformat()
    return str(dt)


def _to_decimal_cost(value: Optional[str]) -> Optional[Decimal]:
    if not value:
        return None
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError, TypeError):
        return None


def _pick_primary_manufacturer(part: Part) -> Optional[str]:
    if not getattr(part, "manufacturers", None):
        return None
    primary = [pm for pm in part.manufacturers if pm.is_primary and pm.manufacturer]
    if primary:
        return primary[0].manufacturer.name
    for pm in part.manufacturers:
        if pm.manufacturer and pm.manufacturer.name:
            return pm.manufacturer.name
    return None


def _get_authorized_digikey_provider(
    explicit_provider: Optional[Any] = None,
) -> Optional[Any]:
    if explicit_provider is not None:
        return explicit_provider
    try:
        provider = provider_registry.get_provider("digikey")
        if is_trusted_real_provider(getattr(provider, "source_name", None)):
            return provider
        return None
    except (ProviderNotConfiguredError, UnknownProviderError, Exception) as exc:
        logger.info("DigiKey provider unavailable for Phase 9 verification: %s", exc)
        return None


async def _load_verified_aliases_for_mpn(
    db: Optional[AsyncSession],
    mpns: Iterable[str],
) -> List[Dict[str, str]]:
    if db is None:
        return []
    cleaned_mpns = list({m.strip() for m in mpns if m and m.strip()})
    if not cleaned_mpns:
        return []
    res = await db.execute(
        select(PartNumberAlias).where(
            PartNumberAlias.verification_status == "VERIFIED",
            PartNumberAlias.variant_type != "QUALIFICATION_VARIANT",
            PartNumberAlias.requested_mpn.in_(cleaned_mpns),
        )
    )
    scalars = res.scalars() if res is not None else None
    rows = scalars.all() if scalars is not None and hasattr(scalars, "all") else []
    aliases: List[Dict[str, str]] = []
    for row in rows:
        ret_mpn = (getattr(row, "returned_mpn", "") or "").strip()
        ret_mfr = (getattr(row, "returned_manufacturer", "") or "").strip()
        req_mfr = (getattr(row, "requested_manufacturer", "") or "").strip()
        if ret_mpn:
            aliases.append(
                {
                    "returned_mpn": ret_mpn,
                    "returned_manufacturer": ret_mfr,
                    "requested_manufacturer": req_mfr,
                }
            )
    return aliases


def _match_verified_aliases_for_mfr(
    alias_rows: List[Dict[str, str]],
    target_manufacturer: str,
) -> List[str]:
    if not alias_rows:
        return []
    canon_target = ManufacturerCanonicalizer.canonicalize(target_manufacturer)
    target_key = (canon_target.canonical_name or target_manufacturer).strip().lower()
    matched: List[str] = []
    for row in alias_rows:
        req_mfr = row.get("requested_manufacturer") or ""
        if not req_mfr:
            matched.append(row["returned_mpn"])
            continue
        req_key = (
            ManufacturerCanonicalizer.canonicalize(req_mfr).canonical_name or req_mfr
        ).strip().lower()
        if req_key == target_key:
            matched.append(row["returned_mpn"])
    return matched


async def _lookup_and_verify_digikey_product(
    *,
    digikey_provider: Optional[Any],
    identity_resolver: IdentityResolver,
    mpn: str,
    manufacturer: Optional[str],
    db: Optional[AsyncSession],
) -> Tuple[str, Optional[DigiKeyProductData], Optional[str], str]:
    """
    Strictly verify component identity via IdentityResolver + DigiKey lookup.

    Returns:
      (identity_status, product_data, match_classification, message)
    """
    cleaned_mpn = (mpn or "").strip()
    cleaned_mfr = (manufacturer or "").strip()
    if not cleaned_mpn or not cleaned_mfr:
        return (
            "AI_GENERATED_UNVERIFIED",
            None,
            None,
            "AI candidate omitted manufacturer or MPN; cannot verify identity safely.",
        )

    identity = await identity_resolver.resolve(cleaned_mpn, cleaned_mfr, db)
    if not identity_resolver.can_lookup_lifecycle(identity):
        return (
            "AI_GENERATED_UNVERIFIED",
            None,
            None,
            f"Identity gatekeeper blocked lookup ({identity.resolution_status}): requires verified MPN/manufacturer.",
        )

    if digikey_provider is None:
        return (
            "VERIFICATION_UNAVAILABLE",
            None,
            None,
            "DigiKey provider is not initialized or offline; identity verification unavailable.",
        )

    target_mpn = identity.manufacturer_part_number or cleaned_mpn
    target_mfr = (
        identity.manufacturer_canonical or identity.manufacturer_raw or cleaned_mfr
    )
    alias_rows = await _load_verified_aliases_for_mpn(db, [cleaned_mpn, target_mpn])
    verified_aliases = _match_verified_aliases_for_mfr(alias_rows, target_mfr)

    try:
        lookup_detailed_fn = getattr(digikey_provider, "lookup_detailed", None)
        if callable(lookup_detailed_fn):
            sig = inspect.signature(lookup_detailed_fn)
            if "verified_aliases" in sig.parameters:
                product = await lookup_detailed_fn(
                    manufacturer=target_mfr,
                    manufacturer_part_number=target_mpn,
                    verified_aliases=verified_aliases,
                )
            else:
                product = await lookup_detailed_fn(
                    manufacturer=target_mfr,
                    manufacturer_part_number=target_mpn,
                )
        else:
            product = None
    except DigiKeyClientError as exc:
        if exc.category in {
            DigiKeyErrorCategory.NETWORK,
            DigiKeyErrorCategory.TIMEOUT,
            DigiKeyErrorCategory.AUTHENTICATION,
            DigiKeyErrorCategory.RATE_LIMIT,
            DigiKeyErrorCategory.QUOTA_EXHAUSTED,
            DigiKeyErrorCategory.SERVER_ERROR,
            DigiKeyErrorCategory.CONFIGURATION,
        }:
            return (
                "VERIFICATION_UNAVAILABLE",
                None,
                None,
                f"DigiKey verification unavailable ({exc.category.value}): {_sanitize_text(str(exc))}",
            )
        return (
            "VERIFICATION_FAILED",
            None,
            None,
            f"DigiKey rejected lookup ({exc.category.value}): {_sanitize_text(str(exc))}",
        )
    except Exception as exc:
        return (
            "VERIFICATION_UNAVAILABLE",
            None,
            None,
            f"DigiKey lookup failed unexpectedly: {_sanitize_text(str(exc))}",
        )

    if product is None:
        return (
            "VERIFICATION_FAILED",
            None,
            MatchClassification.NO_MATCH.value,
            (
                f"No verified exact match or pre-approved alias found on DigiKey for "
                f"{target_mfr} / {target_mpn}; unverified, close, or mismatched candidates rejected."
            ),
        )

    if product.match_classification not in (
        MatchClassification.EXACT_MATCH,
        MatchClassification.VERIFIED_ALIAS,
    ):
        return (
            "VERIFICATION_FAILED",
            None,
            product.match_classification.value,
            (
                f"DigiKey match classification '{product.match_classification.value}' is not "
                "authorized (requires EXACT_MATCH or VERIFIED_ALIAS)."
            ),
        )

    return (
        "IDENTITY_VERIFIED",
        product,
        product.match_classification.value,
        product.match_reason or f"Verified via DigiKey ({product.match_classification.value}).",
    )


def _extract_product_package(product: DigiKeyProductData) -> Optional[str]:
    for param in product.parameters or []:
        name = (param.parameter_text or "").strip().lower()
        val = (param.value_text or "").strip()
        if not val or val == "-":
            continue
        if any(k in name for k in ("package / case", "supplier device package", "package/case")):
            return val
    return None


def _build_candidate_lifecycle(product: Optional[DigiKeyProductData]) -> CandidateLifecycleOut:
    if product is None:
        return CandidateLifecycleOut(lifecycle_status="UNKNOWN")

    norm = (
        product.normalized_lifecycle.value
        if isinstance(product.normalized_lifecycle, NormalizedLifecycle)
        else str(product.normalized_lifecycle or "UNKNOWN")
    )
    is_obsolete_or_eol = norm in {"OBSOLETE", "EOL"} or bool(product.discontinued_flag)
    return CandidateLifecycleOut(
        lifecycle_status=norm,
        raw_product_status=product.raw_product_status,
        raw_product_status_id=product.raw_product_status_id,
        end_of_life_flag=product.end_of_life_flag,
        is_obsolete=(True if norm == "OBSOLETE" else (False if norm in {"ACTIVE", "NRND", "EOL"} else None)),
        is_discontinued=product.discontinued_flag,
        ncnr=product.ncnr,
        backorder_not_allowed=product.backorder_not_allowed,
        lifecycle_conflict_detected=bool(product.lifecycle_conflict_detected),
        last_time_buy_date=_iso_or_none(product.last_time_buy_date),
        end_of_life_date=_iso_or_none(product.eol_date),
        last_ship_date=_iso_or_none(product.last_ship_date),
        eol_evidence_available=bool(product.eol_evidence_available),
        is_obsolete_or_eol=is_obsolete_or_eol,
    )


def _build_candidate_procurement(
    product: Optional[DigiKeyProductData],
    *,
    required_quantity: float,
    mpn: str,
) -> CandidateProcurementOut:
    req_int = max(1, int(math.ceil(required_quantity)))
    if product is None:
        return CandidateProcurementOut(
            required_quantity=req_int,
            purchase_quantity=req_int,
            stock_status=StockAvailabilityStatus.UNKNOWN.value,
            priced=False,
        )

    evaluated = evaluate_product_for_quantity(
        product,
        group_key=_norm_mpn_key(product.matched_mpn or mpn) or mpn,
        part_number=product.matched_mpn or mpn,
        required_quantity=required_quantity,
        execution_type="ACTUAL_DIGIKEY_REQUEST",
    )
    return CandidateProcurementOut(
        digikey_product_number=evaluated.digikey_product_number,
        stock_status=evaluated.stock_status.value,
        available_stock=evaluated.available_stock,
        required_quantity=evaluated.required_quantity,
        purchase_quantity=evaluated.purchase_quantity,
        minimum_order_quantity=evaluated.minimum_order_quantity,
        order_increment=evaluated.order_increment,
        selected_package_type=evaluated.selected_package_type,
        unit_price=evaluated.unit_price,
        extended_line_cost=evaluated.extended_line_cost,
        currency=evaluated.currency,
        priced=evaluated.priced,
        rohs_status=evaluated.rohs_status,
        datasheet_url=evaluated.datasheet_url,
        product_url=evaluated.product_url,
        source_endpoint=evaluated.response_source_endpoint,
        inventory_freshness_note=evaluated.inventory_freshness_note,
        retrieved_at=evaluated.retrieved_at,
    )


def _assign_rank_tier(candidate: VerifiedReplacementCandidateOut) -> Tuple[int, str, bool]:
    """
    Conservative 8-tier ranking guaranteeing:
    - INCOMPATIBLE never outranks compatible/potentially-compatible/insufficient active parts.
    - OBSOLETE is flagged ineligible and never ranked as recommended.
    - UNVERIFIED_CANDIDATE never masquerades as verified compatible.
    - EOL / NRND remain below ACTIVE equivalents.
    """
    cls = candidate.compatibility_classification
    lc = candidate.lifecycle.lifecycle_status
    stock = candidate.procurement.stock_status

    if cls == CompatibilityClassification.INCOMPATIBLE.value:
        return (8, "Excluded from recommendation: critical specification mismatch.", False)

    if lc == NormalizedLifecycle.OBSOLETE.value:
        return (7, "Ineligible for recommendation: component is OBSOLETE.", False)

    if cls == CompatibilityClassification.UNVERIFIED_CANDIDATE.value:
        return (6, "Unverified candidate: identity could not be confirmed on DigiKey.", False)

    if lc in {NormalizedLifecycle.EOL.value, NormalizedLifecycle.NRND.value}:
        return (5, f"Lifecycle caution ({lc}): limited future production/support.", False)

    if cls == CompatibilityClassification.INSUFFICIENT_INFORMATION.value:
        return (4, "Insufficient verified specifications; engineer datasheet check required.", False)

    if cls == CompatibilityClassification.POTENTIALLY_COMPATIBLE.value:
        return (3, "Potentially compatible (ACTIVE/UNKNOWN lifecycle); missing critical checks remain.", True)

    if cls == CompatibilityClassification.VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS.value:
        if stock == StockAvailabilityStatus.IN_STOCK.value:
            return (1, "Verified identity, matches all evaluated known specs, ACTIVE, IN_STOCK.", True)
        return (2, f"Verified identity and known specs match; stock status is {stock}.", True)

    return (6, "Unclassified candidate.", False)


def _rank_candidates(
    candidates: List[VerifiedReplacementCandidateOut],
) -> Tuple[List[VerifiedReplacementCandidateOut], Optional[str]]:
    stock_order = {
        StockAvailabilityStatus.IN_STOCK.value: 0,
        StockAvailabilityStatus.INSUFFICIENT_STOCK.value: 1,
        StockAvailabilityStatus.UNKNOWN.value: 2,
        StockAvailabilityStatus.OUT_OF_STOCK.value: 3,
    }

    for cand in candidates:
        tier, reason, recommended = _assign_rank_tier(cand)
        cand.rank_tier = tier
        cand.rank_reason = reason
        cand.recommended_for_review = recommended

    def _sort_key(c: VerifiedReplacementCandidateOut):
        score_desc = -(c.technical_compatibility_score if c.technical_compatibility_score is not None else -1.0)
        comp_desc = -c.evidence_completeness_pct
        st_rank = stock_order.get(c.procurement.stock_status, 3)
        cost = _to_decimal_cost(c.procurement.extended_line_cost)
        # Missing price sorts AFTER priced components (never treated as $0.00)
        price_tuple = (0, cost) if cost is not None else (1, Decimal("999999999"))
        return (
            c.rank_tier,
            score_desc,
            comp_desc,
            st_rank,
            price_tuple,
            c.suggested_mpn.upper(),
        )

    candidates.sort(key=_sort_key)
    for idx, cand in enumerate(candidates, 1):
        cand.rank = idx

    top_mpn: Optional[str] = None
    for cand in candidates:
        if cand.recommended_for_review:
            top_mpn = cand.verified_mpn or cand.suggested_mpn
            break
    return candidates, top_mpn


async def verify_and_evaluate_replacements(
    *,
    part_id: str,
    request: VerifyReplaceRequest,
    db: AsyncSession,
    ai_provider: Optional[AIProvider] = None,
    digikey_provider: Optional[Any] = None,
) -> Optional[VerifyReplaceResponse]:
    """
    Execute the Phase 9 end-to-end verified AI replacement & deterministic
    compatibility workflow cleanly without persisting restricted DigiKey data.
    """
    result = await db.execute(
        select(Part)
        .options(
            selectinload(Part.manufacturers).selectinload(PartManufacturer.manufacturer),
            selectinload(Part.lifecycle_info),
            selectinload(Part.compliance_info),
        )
        .where(Part.id == part_id)
    )
    original_part = result.scalars().first()
    if original_part is None:
        return None

    primary_mfr = _pick_primary_manufacturer(original_part)
    orig_rohs_local = (
        original_part.compliance_info.rohs_status
        if original_part.compliance_info
        else None
    )
    orig_lc_local = (
        original_part.lifecycle_info.lifecycle_status
        if original_part.lifecycle_info
        else None
    )

    # 1. Extract local customer-authored specs BEFORE calling AI (zero DigiKey data sent to Gemini)
    local_original_specs = extract_specs_from_part_data(
        category=original_part.category,
        description=original_part.description,
        package_type=original_part.package_type,
        rohs_status=orig_rohs_local,
        explicit_specs=request.explicit_specs,
    )
    detected_category = detect_component_category(
        original_part.category,
        original_part.description,
    )

    # 2. Generate structured candidates via AI provider (strictly customer-authored inputs only)
    ai_warnings: List[str] = []
    ai_summary = ""
    ai_provider_status = "AVAILABLE"
    ai_missing_specs: List[str] = []
    raw_ai_candidates: List[AISuggestedCandidateSchema] = []

    prompt = build_candidate_generation_prompt(
        part_number=original_part.part_number,
        manufacturer=primary_mfr,
        description=original_part.description,
        category=original_part.category,
        package_type=original_part.package_type,
        standard_cert=original_part.standard_cert,
        explicit_specs=request.explicit_specs,
        replacement_goal=request.replacement_goal,
        max_candidates=request.max_candidates,
    )

    try:
        provider = ai_provider or get_ai_provider()
        raw_payload = await provider.generate_structured(prompt)
        try:
            batch = AIGeneratedCandidateBatchSchema.model_validate(raw_payload)
            ai_summary = batch.summary
            ai_missing_specs = list(batch.missing_original_specs)
            ai_warnings.extend(batch.general_engineering_warnings)
            raw_ai_candidates = list(batch.candidates)
            if not raw_ai_candidates:
                ai_provider_status = "EMPTY"
                ai_warnings.append("AI provider returned zero replacement candidates.")
        except ValidationError as exc:
            logger.warning("Malformed AI candidate generation schema: %s", exc)
            ai_provider_status = "MALFORMED_RESPONSE"
            ai_warnings.append(
                "AI returned a malformed JSON response that failed schema validation; all outputs rejected safely."
            )
    except AIProviderError as exc:
        logger.warning("AI provider unavailable during candidate generation: %s", exc)
        ai_provider_status = "UNAVAILABLE"
        ai_warnings.append(f"AI candidate generation unavailable: {_sanitize_text(str(exc))}")

    # 3. Validate, filter, deduplicate AI MPN suggestions
    original_mpn_norm = _norm_mpn_key(original_part.part_number)
    seen_candidates: set[Tuple[str, str]] = set()
    accepted_suggestions: List[AISuggestedCandidateSchema] = []

    for sugg in raw_ai_candidates:
        mpn_clean = (sugg.mpn or "").strip()
        mfr_clean = (sugg.manufacturer or "").strip()
        if not _is_plausible_mpn(mpn_clean):
            ai_warnings.append(f"Rejected invalid/placeholder AI candidate MPN: '{mpn_clean or '<empty>'}'.")
            continue
        mpn_norm = _norm_mpn_key(mpn_clean)
        if mpn_norm == original_mpn_norm:
            ai_warnings.append(f"Excluded self-referencing candidate matching original MPN '{original_part.part_number}'.")
            continue
        mfr_key = (
            ManufacturerCanonicalizer.canonicalize(mfr_clean).canonical_name or mfr_clean
        ).strip().lower()
        dedup_key = (mpn_norm, mfr_key)
        if dedup_key in seen_candidates:
            continue
        seen_candidates.add(dedup_key)
        accepted_suggestions.append(sugg)
        if len(accepted_suggestions) >= request.max_candidates:
            break

    # 4. Initialize IdentityResolver & Authorized DigiKey Provider (AFTER Gemini call completes)
    identity_resolver = IdentityResolver()
    active_dk_provider = _get_authorized_digikey_provider(digikey_provider)

    # Optionally enrich original baseline locally from DigiKey (never sent back to Gemini)
    original_dk_product: Optional[DigiKeyProductData] = None
    original_dk_verified = False
    if primary_mfr and active_dk_provider is not None:
        orig_id_status, original_dk_product, _, _ = await _lookup_and_verify_digikey_product(
            digikey_provider=active_dk_provider,
            identity_resolver=identity_resolver,
            mpn=original_part.part_number,
            manufacturer=primary_mfr,
            db=db,
        )
        original_dk_verified = orig_id_status == "IDENTITY_VERIFIED"

    if original_dk_product is not None:
        dk_orig_specs = extract_specs_from_part_data(
            category=original_part.category,
            description=original_dk_product.product_description or original_part.description,
            package_type=_extract_product_package(original_dk_product) or original_part.package_type,
            rohs_status=original_dk_product.rohs_status or orig_rohs_local,
            parameters=original_dk_product.parameters,
            explicit_specs=request.explicit_specs,
        )
        # Merge local customer baseline where DigiKey lacks explicit fields
        merged_original_specs = dict(local_original_specs)
        for k, v in dk_orig_specs.items():
            if v is not None:
                merged_original_specs[k] = v
        # Explicit request specs always take highest precedence
        for k, v in (request.explicit_specs or {}).items():
            if v:
                merged_original_specs[k] = v
        original_eval_specs = merged_original_specs
        detected_category = detect_component_category(
            original_part.category,
            original_dk_product.product_description or original_part.description,
        )
    else:
        original_eval_specs = local_original_specs

    # Probe baseline self-compatibility once to surface missing critical original specs accurately
    baseline_probe = evaluate_component_compatibility(
        original_eval_specs,
        original_eval_specs,
        identity_verified=True,
        forced_category=detected_category,
    )
    missing_orig_critical = sorted(set(baseline_probe.missing_critical_specs) | set(ai_missing_specs))

    # 5. Verify each AI candidate via DigiKey, enrich Phase 8C/8D, & run deterministic compatibility
    evaluated_candidates: List[VerifiedReplacementCandidateOut] = []
    for idx, sugg in enumerate(accepted_suggestions, 1):
        id_status, dk_product, match_cls, id_msg = await _lookup_and_verify_digikey_product(
            digikey_provider=active_dk_provider,
            identity_resolver=identity_resolver,
            mpn=sugg.mpn,
            manufacturer=sugg.manufacturer,
            db=db,
        )

        is_verified = id_status == "IDENTITY_VERIFIED" and dk_product is not None

        if is_verified and dk_product is not None:
            cand_pkg = _extract_product_package(dk_product)
            cand_specs = extract_specs_from_part_data(
                category=original_part.category,
                description=dk_product.product_description or dk_product.detailed_description,
                package_type=cand_pkg,
                rohs_status=dk_product.rohs_status,
                parameters=dk_product.parameters,
            )
            lifecycle_out = _build_candidate_lifecycle(dk_product)

            if request.include_pcn and dk_product.digikey_product_number and active_dk_provider is not None:
                lookup_pcns_fn = getattr(active_dk_provider, "lookup_pcns", None)
                if callable(lookup_pcns_fn):
                    try:
                        pcn_res = await lookup_pcns_fn(
                            product_number=dk_product.digikey_product_number,
                            expected_mpn=dk_product.matched_mpn or sugg.mpn,
                            expected_manufacturer=dk_product.canonical_manufacturer or sugg.manufacturer,
                            require_confirmed_subscription=True,
                        )
                        lifecycle_out.pcn_status = pcn_res.status
                        lifecycle_out.pcn_message = pcn_res.message
                    except Exception as pcn_exc:
                        lifecycle_out.pcn_status = "UNAVAILABLE"
                        lifecycle_out.pcn_message = (
                            f"PCN lookup unavailable: {_sanitize_text(str(pcn_exc))}"
                        )

            procurement_out = _build_candidate_procurement(
                dk_product,
                required_quantity=request.required_quantity,
                mpn=sugg.mpn,
            )
        else:
            cand_pkg = None
            cand_specs = {}
            lifecycle_out = CandidateLifecycleOut(lifecycle_status="UNKNOWN")
            procurement_out = _build_candidate_procurement(
                None,
                required_quantity=request.required_quantity,
                mpn=sugg.mpn,
            )

        compat_result: CompatibilityEvaluationResult = evaluate_component_compatibility(
            original_eval_specs,
            cand_specs,
            identity_verified=is_verified,
            forced_category=detected_category,
        )

        limitations = list(compat_result.disadvantages)
        is_drop_in_blocked = not compat_result.drop_in_claimed
        if is_drop_in_blocked:
            drop_in_note = (
                "Automated verification cannot prove drop-in interchangeability; pinout, "
                "transient curves, thermal performance, and PCB footprint must be confirmed manually."
            )
            if drop_in_note not in limitations:
                limitations.append(drop_in_note)

        if lifecycle_out.lifecycle_status == NormalizedLifecycle.OBSOLETE.value:
            limitations.insert(0, "OBSOLETE PART — Ineligible for replacement recommendation.")
        elif lifecycle_out.lifecycle_status == NormalizedLifecycle.EOL.value:
            limitations.insert(
                0,
                "EOL / Last-Time-Buy warning — component is approaching end of production.",
            )
        elif lifecycle_out.lifecycle_status == NormalizedLifecycle.NRND.value:
            limitations.insert(0, "NRND warning — Not Recommended for New Designs.")

        if is_verified and not procurement_out.priced:
            limitations.append("Pricing unavailable from DigiKey; missing price is NOT zero cost.")

        param_rows = [
            ParameterComparisonOut(
                parameter_key=p.parameter,
                display_name=p.label,
                critical=p.critical,
                rule_type="deterministic",
                status=(
                    "PARTIAL_MATCH"
                    if p.status == ParameterStatus.PARTIAL
                    else p.status.value
                ),
                original_value=p.original_value,
                candidate_value=p.candidate_value,
                original_normalized=None,
                candidate_normalized=None,
                explanation=p.reason,
            )
            for p in compat_result.checks
        ]

        generated_checks = [f"Verify missing specification: {m}" for m in compat_result.missing_critical_specs]
        if detected_category.value == "INTEGRATED_CIRCUIT":
            generated_checks.append("Confirm datasheet pinout, timing diagrams, and thermal resistance manually.")
        checks_combined = list(
            dict.fromkeys(generated_checks + [c for c in sugg.validation_checks if c])
        )

        sb = compat_result.score_breakdown
        tech_score = sb.technical_compatibility_score if is_verified else None
        secondary_total = sb.secondary_checks_passed + sb.secondary_checks_failed + sb.secondary_checks_unknown

        candidate_key = f"{_norm_mpn_key(sugg.mpn) or 'cand'}-{idx}"
        cand_out = VerifiedReplacementCandidateOut(
            candidate_key=candidate_key,
            suggested_mpn=sugg.mpn.strip(),
            suggested_manufacturer=sugg.manufacturer,
            verified_mpn=(dk_product.matched_mpn if (is_verified and dk_product) else None),
            verified_manufacturer=(
                (dk_product.canonical_manufacturer or dk_product.manufacturer)
                if (is_verified and dk_product)
                else None
            ),
            product_description=(
                (dk_product.product_description or dk_product.detailed_description)
                if (is_verified and dk_product)
                else None
            ),
            package_type=cand_pkg,
            category=detected_category.value,
            identity_status=id_status,  # type: ignore[arg-type]
            match_classification=match_cls,
            identity_message=id_msg,
            source_provider=("digikey" if is_verified else None),
            compatibility_classification=compat_result.classification.value,  # type: ignore[arg-type]
            technical_compatibility_score=tech_score,
            evidence_completeness_pct=sb.evidence_completeness_pct,
            matched_critical_count=sb.critical_checks_passed,
            total_critical_count=sb.critical_checks_total,
            matched_optional_count=sb.secondary_checks_passed,
            total_optional_count=secondary_total,
            is_drop_in_claim_blocked=is_drop_in_blocked,
            ai_explanation=sanitize_prompt_input(sugg.reason_suggested, max_length=600),
            ai_advantages=[sanitize_prompt_input(a, max_length=200) for a in sugg.key_advantages],
            ai_differences=[sanitize_prompt_input(d, max_length=200) for d in sugg.key_differences],
            critical_mismatches=compat_result.critical_mismatches,
            missing_critical_specs=compat_result.missing_critical_specs,
            non_critical_differences=compat_result.missing_secondary_specs,
            engineering_checks_required=checks_combined,
            limitations=limitations,
            parameter_comparisons=param_rows,
            lifecycle=lifecycle_out,
            procurement=procurement_out,
        )
        evaluated_candidates.append(cand_out)

    ranked_candidates, top_mpn = _rank_candidates(evaluated_candidates)

    storage_confirmed = bool(getattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False))
    storage_mode = "PERSISTENT_CONFIRMED" if storage_confirmed else "TRANSIENT_ONLY_UNCONFIRMED"

    original_summary = OriginalPartVerifiedSummaryOut(
        part_id=original_part.id,
        part_number=original_part.part_number,
        manufacturer=primary_mfr,
        description=original_part.description,
        category=detected_category.value,
        package_type=original_eval_specs.get("package") or original_part.package_type,
        lifecycle_status=orig_lc_local,
        rohs_status=original_eval_specs.get("rohs") or orig_rohs_local,
        extracted_specs=original_eval_specs,
        missing_critical_specs=missing_orig_critical,
        original_digikey_verified=original_dk_verified,
    )

    return VerifyReplaceResponse(
        original_part=original_summary,
        storage_mode=storage_mode,
        persisted_to_database=False,
        persisted_to_browser_storage=False,
        digikey_data_sent_to_gemini=False,
        ai_provider_status=ai_provider_status,
        ai_summary=ai_summary,
        ai_warnings=list(dict.fromkeys(ai_warnings)),
        top_candidate_mpn=top_mpn,
        candidates=ranked_candidates,
    )


async def record_human_replacement_review(
    *,
    request: HumanReplacementReviewRequest,
    user: Any,
    db: AsyncSession,
    ip_address: Optional[str] = None,
) -> HumanReplacementReviewResponse:
    """
    Record an explicit human engineering review decision in AuditLog.

    Safety invariants:
    - 'approved' requires `acknowledged_limitations=True`.
    - Never auto-modifies BOMItem rows or replaces BOM components.
    - Never writes DigiKey-derived product specifications, pricing, stock, or
      compatibility metrics to SQLite while DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False.
    """
    if request.decision == "approved" and not request.acknowledged_limitations:
        raise ValueError(
            "Engineers must explicitly acknowledge compatibility limitations and unverified requirements before approving a candidate."
        )

    part_res = await db.execute(select(Part).where(Part.id == request.original_part_id))
    orig_part = part_res.scalars().first()
    if orig_part is None:
        raise LookupError(f"Original part '{request.original_part_id}' not found.")

    action_map = {
        "approved": "Accept",
        "rejected": "Reject",
        "needs_testing": "Manual Review",
    }
    action_taken = action_map[request.decision]
    review_ts = datetime.now(timezone.utc)

    storage_confirmed = bool(getattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False))
    audit_payload: Dict[str, Any] = {
        "original_part_id": orig_part.id,
        "original_part_number": orig_part.part_number,
        "candidate_mpn": request.candidate_mpn.strip(),
        "candidate_manufacturer": (request.candidate_manufacturer or "").strip() or None,
        "decision": request.decision,
        "action_taken": action_taken,
        "acknowledged_limitations": bool(request.acknowledged_limitations),
        "limitations_acknowledged_count": len(request.limitations_summary),
        "comments": (request.comments or "").strip(),
        "reviewed_by": getattr(user, "username", None),
        "bom_auto_modified": False,
        "digikey_specs_persisted": False,
    }
    if storage_confirmed:
        audit_payload["identity_status"] = request.identity_status
        audit_payload["compatibility_classification"] = request.compatibility_classification
        audit_payload["limitations_summary"] = list(request.limitations_summary[:10])

    audit_row = AuditLog(
        user_id=getattr(user, "id", None),
        action=f"REPLACEMENT_REVIEW_{request.decision.upper()}",
        entity_type="Part",
        entity_id=orig_part.id,
        new_values=audit_payload,
        ip_address=ip_address,
    )
    db.add(audit_row)

    # Optionally update existing local-catalog ReplacementCandidate if explicitly referenced
    if request.candidate_record_id:
        rc_res = await db.execute(
            select(ReplacementCandidate).where(
                ReplacementCandidate.id == request.candidate_record_id,
                ReplacementCandidate.original_part_id == orig_part.id,
            )
        )
        existing_rc = rc_res.scalars().first()
        if existing_rc is not None:
            existing_rc.action_taken = action_taken
            existing_rc.review_comments = request.comments
            existing_rc.reviewed_by = getattr(user, "id", None)
            existing_rc.review_timestamp = datetime.utcnow()

    await db.commit()
    await db.refresh(audit_row)

    return HumanReplacementReviewResponse(
        audit_log_id=audit_row.id,
        original_part_id=orig_part.id,
        candidate_mpn=request.candidate_mpn.strip(),
        candidate_manufacturer=(request.candidate_manufacturer or "").strip() or None,
        decision=request.decision,
        action_taken=action_taken,
        acknowledged_limitations=bool(request.acknowledged_limitations),
        bom_auto_modified=False,
        digikey_specs_persisted=False,
        reviewed_by=getattr(user, "username", None),
        review_timestamp=review_ts,
        comments=(request.comments or "").strip() or None,
    )
