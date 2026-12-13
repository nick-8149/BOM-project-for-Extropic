from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from typing import Dict, List, Optional
from datetime import datetime, timezone
import re

from app.database import get_db
from app.models.models import (
    BOM,
    BOMItem,
    ManufacturerIdentityCandidate,
    PartNumberAlias,
    PartNumberMapping,
    User,
)
from app.api.v1.deps import get_authorized_bom, get_current_user
from app.schemas.identity_resolution import (
    IdentityResolutionSummary,
    IdentityResolutionListResponse,
    IdentityResolutionRecord,
    ManufacturerCandidate,
    ManufacturerDecisionRequest,
    ManufacturerDecisionResponse,
    ManufacturerProviderCandidateItem,
    ManufacturerVerifyRequest,
    ManufacturerVerifyResponse,
    VerifiedManufacturerIdentityOut,
)
from app.services.identity.resolver import (
    IdentityResolver,
    ensure_mfr_identity_table,
    load_mfr_identity_candidates,
)
from app.services.identity.part_classifier import PartClassifier
from app.services.identity.manufacturer_parser import ManufacturerParser
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from app.services.lifecycle.digikey_client import DigiKeyClientError, _manufacturers_match
from app.services.lifecycle.digikey_provider import DigiKeyLifecycleProvider
from app.services.lifecycle.models import MatchClassification
from app.services.lifecycle.registry import provider_registry

router = APIRouter()

_MIL_STANDARD_PN_RE = re.compile(
    r"^(?:M\d{5}/|MS\d{4,6}|JAN[A-Z0-9]*|JANTX|D38999/|MIL-)",
    re.IGNORECASE,
)


_TRIVIAL_EVIDENCE_STRINGS = frozenset(
    {
        "ok",
        "yes",
        "true",
        "test",
        "none",
        "n/a",
        "na",
        "verified",
        "approved",
        "valid",
        "done",
        "digikey",
        "digikey match",
        "found on digikey",
    }
)


def _norm_mpn_token(val: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", (val or "").strip().upper())


def _clue_evidence_requirements(clue_cls: Optional[str]) -> List[str]:
    if not clue_cls or clue_cls == "NO_RELIABLE_CLUE":
        return []
    reqs = [
        "Company ERP material master, PO record, or Approved Manufacturer List (AML) linking this IPN to an exact MPN",
        "Manufacturer datasheet confirming electrical, package, and temperature-grade equivalence",
    ]
    if clue_cls in {"PARTIAL_MPN_CLUE", "PRODUCT_FAMILY_CLUE", "AMBIGUOUS_CLUE"}:
        reqs.append("Complete orderable suffix/grade confirmation (clue omits prefix, package, or qualification suffix)")
    elif clue_cls == "FULL_MPN_CANDIDATE":
        reqs.append("Verify exact package/grade ordering suffix matches the company BOM specification")
    return reqs


def _is_meaningful_evidence(evidence: Optional[str]) -> bool:
    cleaned = (evidence or "").strip()
    if len(cleaned) < 5:
        return False
    if cleaned.lower() in _TRIVIAL_EVIDENCE_STRINGS:
        return False
    return True


def _permitted_mfr_keys(parsed_oems: List[str], verified_identities: Optional[List] = None) -> set[str]:
    keys: set[str] = set()
    for o in parsed_oems or []:
        c = ManufacturerCanonicalizer.canonicalize(o).canonical_name or o
        if c.strip():
            keys.add(c.strip().lower())
        if o.strip():
            keys.add(o.strip().lower())
    for v in verified_identities or []:
        if getattr(v, "canonical_manufacturer", None):
            keys.add(v.canonical_manufacturer.strip().lower())
        if getattr(v, "raw_manufacturer", None):
            keys.add(v.raw_manufacturer.strip().lower())
    return keys


def _describe_candidate_ambiguity(
    raw_pn: str,
    raw_mfr_entry: str,
    mapped_canonical: Optional[str],
    mapped_status: str,
    all_oems: List[str],
    has_verified_mfr: bool,
) -> Optional[str]:
    if has_verified_mfr:
        return None
    cleaned = (raw_mfr_entry or "").strip()
    if mapped_status == "POSSIBLE_ALIAS":
        return "Historical or acquired manufacturer relationship requires verified alias or engineering review."
    if "(" in cleaned and ")" not in cleaned:
        return "Source manufacturer string has truncated/unclosed annotation; verify canonical OEM."
    if "()" in cleaned or cleaned.lower().startswith("smart modulator"):
        return "Source manufacturer entry contains formatting defects requiring manual verification."
    if len(all_oems) > 1:
        for other in all_oems:
            if other == raw_mfr_entry:
                continue
            acq = ManufacturerCanonicalizer.check_acquisition_relationship(cleaned, other)
            if acq:
                return acq
        if _MIL_STANDARD_PN_RE.match((raw_pn or "").strip()):
            return "Standardized military/aerospace specification permits multiple QPL manufacturers; confirm approved OEM."
        return "Multiple distinct manufacturers listed; select and verify the intended OEM without auto-choosing."
    return None


async def _load_user_bom_items(
    db: AsyncSession,
    current_user: User,
    bom_id: Optional[str] = None,
) -> list[BOMItem]:
    """Load real BOM items belonging to the current user (optionally filtered to a BOM)."""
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
    return list((await db.execute(stmt)).scalars().all())


@router.get("/summary", response_model=IdentityResolutionSummary)
async def get_summary(
    bom_id: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    items = await _load_user_bom_items(db, current_user, bom_id=bom_id)
    if not items:
        return IdentityResolutionSummary(
            total_rows=0,
            total_mpns=0,
            total_ipns=0,
            total_custom=0,
            resolved=0,
            requires_mpn_mapping=0,
            ambiguous=0,
            missing_data=0,
            requires_manufacturer_review=0,
        )

    counts = {
        "RESOLVED": 0,
        "REQUIRES_MPN_MAPPING": 0,
        "REQUIRES_MANUFACTURER_REVIEW": 0,
        "AMBIGUOUS": 0,
        "MISSING_DATA": 0,
    }
    mpn_count = 0
    ipn_count = 0
    custom_count = 0

    mappings_result = await db.execute(
        select(PartNumberMapping).options(selectinload(PartNumberMapping.manufacturer))
    )
    mappings = {m.internal_part_number: m for m in mappings_result.scalars().all()}
    verified_mfr_map = await load_mfr_identity_candidates(db, verified_only=True)

    for item in items:
        raw_pn = (item.original_part_number or "").strip()
        raw_mfr = (item.original_manufacturer or "").strip()
        raw_desc = (item.original_description or "").strip()

        identity = await IdentityResolver.resolve(
            raw_pn,
            raw_mfr,
            db,
            preloaded_mappings=mappings,
            preloaded_mfr_identities=verified_mfr_map,
            raw_description=raw_desc,
        )
        counts[identity.resolution_status] = counts.get(identity.resolution_status, 0) + 1

        if identity.part_number_type == "MPN":
            mpn_count += 1
        elif identity.part_number_type == "IPN":
            ipn_count += 1
        elif identity.part_number_type == "CUSTOM":
            custom_count += 1

    return IdentityResolutionSummary(
        total_rows=len(items),
        total_mpns=mpn_count,
        total_ipns=ipn_count,
        total_custom=custom_count,
        resolved=counts["RESOLVED"],
        requires_mpn_mapping=counts["REQUIRES_MPN_MAPPING"],
        ambiguous=counts["AMBIGUOUS"],
        missing_data=counts["MISSING_DATA"],
        requires_manufacturer_review=counts["REQUIRES_MANUFACTURER_REVIEW"],
    )


@router.get("/records", response_model=IdentityResolutionListResponse)
async def get_records(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    bom_id: Optional[str] = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    search: Optional[str] = None,
    resolution_status: Optional[str] = None,
    classification: Optional[str] = None,
    verification_status: Optional[str] = None,
):
    bom_items = await _load_user_bom_items(db, current_user, bom_id=bom_id)
    if not bom_items:
        return IdentityResolutionListResponse(items=[], total=0, page=page, page_size=page_size, has_next=False)

    mappings_result = await db.execute(
        select(PartNumberMapping).options(selectinload(PartNumberMapping.manufacturer))
    )
    mappings = {m.internal_part_number: m for m in mappings_result.scalars().all()}
    all_mfr_map = await load_mfr_identity_candidates(db, verified_only=False)
    verified_mfr_map = {
        pn: [row for row in rows if row.verification_status == "VERIFIED"]
        for pn, rows in all_mfr_map.items()
    }

    records = []
    q_lower = search.strip().lower() if search else None

    for item in bom_items:
        raw_pn = (item.original_part_number or "").strip()
        raw_mfr = (item.original_manufacturer or "").strip()
        raw_desc = (item.original_description or "").strip()

        if q_lower and (
            q_lower not in raw_pn.lower()
            and q_lower not in raw_mfr.lower()
            and q_lower not in raw_desc.lower()
        ):
            continue

        identity = await IdentityResolver.resolve(
            raw_pn,
            raw_mfr,
            db,
            preloaded_mappings=mappings,
            preloaded_mfr_identities=verified_mfr_map,
            raw_description=raw_desc,
        )
        pn_type = identity.part_number_type
        norm_class = pn_type if pn_type in ["IPN", "MPN", "CUSTOM"] else "UNKNOWN"
        if classification and classification.upper() not in {pn_type, norm_class}:
            continue

        oems = identity.parsed_oems if identity.parsed_oems else ManufacturerParser.parse(raw_mfr)
        item_mfr_rows = all_mfr_map.get(raw_pn, [])
        row_by_canon: Dict[str, ManufacturerIdentityCandidate] = {
            (r.canonical_manufacturer or "").strip().lower(): r for r in item_mfr_rows if r.canonical_manufacturer
        }

        mapping = mappings.get(raw_pn)
        primary_canon_lower = (
            mapping.manufacturer.name.strip().lower()
            if mapping and getattr(mapping, "manufacturer", None) and mapping.manufacturer.name
            else ""
        )

        allowed = IdentityResolver.can_lookup_lifecycle(identity)
        clue_info = (
            PartClassifier.extract_mpn_clue_details(raw_desc, manufacturer=raw_mfr, part_number=raw_pn)
            if not allowed
            else None
        )
        has_clue_or_draft = bool(
            (clue_info and clue_info.normalized_clue and clue_info.clue_classification != "NO_RELIABLE_CLUE")
            or (mapping and mapping.manufacturer_part_number)
            or any(r.manufacturer_part_number for r in item_mfr_rows)
        )

        mfr_candidates = []
        eligible_for_check = (
            (pn_type != "CUSTOM")
            and bool(raw_pn)
            and (not identity.is_custom_component)
            and (pn_type == "MPN" or has_clue_or_draft)
        )
        seen_cand_keys: set[str] = set()
        for mfr in (identity.parsed_oems or []):
            mapped = ManufacturerCanonicalizer.canonicalize(mfr)
            canon_name = mapped.canonical_name or mfr
            canon_lower = canon_name.strip().lower()
            cand_row = row_by_canon.get(canon_lower)
            is_primary_verified = bool(
                mapping
                and mapping.verification_status == "VERIFIED"
                and primary_canon_lower
                and primary_canon_lower == canon_lower
            )
            seen_cand_keys.add(canon_lower)

            cand_ver_status = (
                cand_row.verification_status
                if cand_row
                else ("VERIFIED" if is_primary_verified else None)
            )
            cand_mpn = (
                cand_row.manufacturer_part_number
                if cand_row
                else (mapping.manufacturer_part_number if is_primary_verified and mapping else None)
            )
            cand_evidence = (
                cand_row.verification_evidence
                if cand_row
                else (mapping.notes if is_primary_verified and mapping else None)
            )
            amb_reason = _describe_candidate_ambiguity(
                raw_pn,
                mfr,
                mapped.canonical_name,
                mapped.mapping_status,
                identity.parsed_oems or [],
                has_verified_mfr=(cand_ver_status == "VERIFIED"),
            )
            mfr_candidates.append(
                ManufacturerCandidate(
                    raw=mapped.raw_name,
                    canonical=canon_name,
                    status=mapped.mapping_status,
                    ambiguity_reason=amb_reason,
                    candidate_mapping_id=cand_row.id if cand_row else (mapping.id if is_primary_verified and mapping else None),
                    candidate_mpn=cand_mpn,
                    verification_status=cand_ver_status,
                    match_classification=cand_row.match_classification if cand_row else None,
                    verification_evidence=cand_evidence,
                    decision_action=cand_row.decision_action if cand_row else ("ACCEPT" if is_primary_verified else None),
                    eligible_for_provider_check=eligible_for_check,
                )
            )

        # Also surface any verified/reviewed manufacturer entries added separately (e.g. multi-OEM approvals)
        for cand_row in item_mfr_rows:
            c_lower = (cand_row.canonical_manufacturer or "").strip().lower()
            if c_lower and c_lower not in seen_cand_keys:
                seen_cand_keys.add(c_lower)
                mfr_candidates.append(
                    ManufacturerCandidate(
                        raw=cand_row.raw_manufacturer or cand_row.canonical_manufacturer,
                        canonical=cand_row.canonical_manufacturer,
                        status="DISTINCT",
                        ambiguity_reason=None,
                        candidate_mapping_id=cand_row.id,
                        candidate_mpn=cand_row.manufacturer_part_number,
                        verification_status=cand_row.verification_status,
                        match_classification=cand_row.match_classification,
                        verification_evidence=cand_row.verification_evidence,
                        decision_action=cand_row.decision_action,
                        eligible_for_provider_check=eligible_for_check,
                    )
                )

        res_status = identity.resolution_status

        if resolution_status and res_status != resolution_status.upper():
            continue

        map_verif_status = mapping.verification_status if mapping else None
        if verification_status and map_verif_status != verification_status.upper():
            continue

        mpn = identity.manufacturer_part_number
        reason = identity.block_reason
        if not allowed and not reason:
            if res_status == "AMBIGUOUS":
                reason = "AMBIGUOUS_MANUFACTURER" if len(oems) > 1 else "AMBIGUOUS_PART_NUMBER"
            elif res_status == "MISSING_DATA":
                reason = "MISSING_DATA"
            elif res_status == "REQUIRES_MPN_MAPPING":
                reason = "CUSTOM_DOCUMENTATION_REQUIRED" if identity.is_custom_component else "IDENTITY_NOT_VERIFIED"
            elif res_status == "REQUIRES_MANUFACTURER_REVIEW":
                reason = "IDENTITY_NOT_RESOLVED"
            else:
                reason = "A verified IPN-to-MPN mapping is required before lifecycle lookup."

        mpn_clue = clue_info.normalized_clue if (clue_info and clue_info.clue_classification != "NO_RELIABLE_CLUE") else None

        records.append(
            IdentityResolutionRecord(
                id=str(item.id),
                internal_part_number=raw_pn if raw_pn else None,
                manufacturer_raw=raw_mfr if raw_mfr else None,
                manufacturers=mfr_candidates,
                distributors=identity.parsed_distributors,
                part_classification=norm_class,
                manufacturer_part_number=mpn,
                resolution_status=res_status,
                verification_status=map_verif_status,
                mapping_id=mapping.id if mapping else None,
                proposed_mpn=mapping.manufacturer_part_number if mapping else None,
                mapping_notes=mapping.notes if mapping else None,
                mapping_source=mapping.mapping_source if mapping else None,
                description=raw_desc or None,
                suggested_mpn_clue=mpn_clue,
                clue_raw=clue_info.raw_clue if clue_info and mpn_clue else None,
                clue_classification=clue_info.clue_classification if clue_info and mpn_clue else None,
                clue_extraction_reason=clue_info.extraction_reason if clue_info and mpn_clue else None,
                clue_requires_suffix_review=bool(clue_info.requires_suffix_or_grade_verification) if clue_info and mpn_clue else False,
                clue_evidence_requirements=_clue_evidence_requirements(clue_info.clue_classification if clue_info and mpn_clue else None),
                canonical_manufacturer=identity.manufacturer_canonical,
                bom_id=str(item.bom_id),
                bom_name=item.bom.name if getattr(item, "bom", None) else None,
                verified_manufacturer_count=len(identity.verified_identities),
                verified_identities=[
                    VerifiedManufacturerIdentityOut(
                        mapping_id=v.mapping_id,
                        canonical_manufacturer=v.canonical_manufacturer,
                        raw_manufacturer=v.raw_manufacturer,
                        manufacturer_part_number=v.manufacturer_part_number,
                        verification_status=v.verification_status,
                        verification_evidence=v.verification_evidence,
                        mapping_source=v.mapping_source,
                    )
                    for v in identity.verified_identities
                ],
                lifecycle_lookup_allowed=allowed,
                lifecycle_block_reason=reason,
            )
        )

    total = len(records)
    start = (page - 1) * page_size
    end = start + page_size
    items = records[start:end]

    return IdentityResolutionListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=end < total,
    )


async def _load_authorized_bom_item(
    bom_item_id: str,
    current_user: User,
    db: AsyncSession,
) -> BOMItem:
    item = (
        await db.execute(
            select(BOMItem).options(selectinload(BOMItem.bom)).where(BOMItem.id == bom_item_id)
        )
    ).scalar_one_or_none()
    if not item or not item.bom:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="BOM item not found.")
    await get_authorized_bom(item.bom_id, current_user, db)
    return item


@router.post("/records/{bom_item_id}/verify-manufacturer", response_model=ManufacturerVerifyResponse)
async def verify_manufacturer_candidate(
    bom_item_id: str,
    payload: ManufacturerVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Explicitly trigger a read-only, non-persisted provider candidate lookup for ONE specific
    manufacturer candidate on a BOM item. Never auto-approves uncertain identities or overwrites
    existing verified mappings.
    """
    item = await _load_authorized_bom_item(bom_item_id, current_user, db)
    raw_pn = (item.original_part_number or "").strip()
    raw_mfr = (item.original_manufacturer or "").strip()
    raw_desc = (item.original_description or "").strip()

    mappings_res = await db.execute(
        select(PartNumberMapping)
        .options(selectinload(PartNumberMapping.manufacturer))
        .where(PartNumberMapping.internal_part_number == raw_pn)
    )
    primary_mapping = mappings_res.scalar_one_or_none()
    mappings_dict = {primary_mapping.internal_part_number: primary_mapping} if primary_mapping else {}
    verified_mfr_map = await load_mfr_identity_candidates(db, verified_only=True)

    identity = await IdentityResolver.resolve(
        raw_pn,
        raw_mfr,
        db,
        preloaded_mappings=mappings_dict,
        preloaded_mfr_identities=verified_mfr_map,
        raw_description=raw_desc,
    )

    if identity.is_custom_component or identity.part_number_type == "CUSTOM":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Custom PCB/drawing identifiers cannot be automatically verified via commercial catalog lookup.",
        )

    sel_mfr = (payload.raw_manufacturer or "").strip()
    if not sel_mfr:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A manufacturer candidate must be selected for verification.",
        )

    mapped_sel = ManufacturerCanonicalizer.canonicalize(sel_mfr)
    canonical_sel = (payload.canonical_manufacturer or mapped_sel.canonical_name or sel_mfr).strip()
    canon_sel_key = (ManufacturerCanonicalizer.canonicalize(canonical_sel).canonical_name or canonical_sel).strip().lower()
    sel_mfr_key = (ManufacturerCanonicalizer.canonicalize(sel_mfr).canonical_name or sel_mfr).strip().lower()

    permitted_keys = _permitted_mfr_keys(identity.parsed_oems or [], identity.verified_identities)
    if permitted_keys and canon_sel_key not in permitted_keys and sel_mfr_key not in permitted_keys:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected manufacturer is not in the permitted candidate set for this BOM item.",
        )

    clue_info = PartClassifier.extract_mpn_clue_details(raw_desc, manufacturer=raw_mfr, part_number=raw_pn)
    existing_for_mfr = next(
        (
            r
            for r in (await load_mfr_identity_candidates(db, verified_only=False)).get(raw_pn, [])
            if (r.canonical_manufacturer or "").strip().lower() == canonical_sel.lower()
        ),
        None,
    )
    existing_status: Optional[str] = None
    if existing_for_mfr:
        existing_status = existing_for_mfr.verification_status
    elif (
        primary_mapping
        and getattr(primary_mapping, "manufacturer", None)
        and primary_mapping.manufacturer.name.strip().lower() == canonical_sel.lower()
    ):
        existing_status = primary_mapping.verification_status

    # Enforce strict query-origin gate: never allow arbitrary user search strings to bypass the gatekeeper
    permitted_query_tokens: set[str] = set()
    if identity.part_number_type == "MPN":
        permitted_query_tokens.add(_norm_mpn_token(raw_pn))
    if identity.manufacturer_part_number:
        permitted_query_tokens.add(_norm_mpn_token(identity.manufacturer_part_number))
    if primary_mapping and primary_mapping.manufacturer_part_number:
        permitted_query_tokens.add(_norm_mpn_token(primary_mapping.manufacturer_part_number))
    if existing_for_mfr and existing_for_mfr.manufacturer_part_number:
        permitted_query_tokens.add(_norm_mpn_token(existing_for_mfr.manufacturer_part_number))
    if clue_info.clue_classification != "NO_RELIABLE_CLUE" and clue_info.normalized_clue:
        permitted_query_tokens.add(_norm_mpn_token(clue_info.normalized_clue))
        if clue_info.raw_clue:
            permitted_query_tokens.add(_norm_mpn_token(clue_info.raw_clue))

    default_fallback_mpn = (
        (identity.manufacturer_part_number or "").strip()
        or (existing_for_mfr.manufacturer_part_number if existing_for_mfr else "")
        or (primary_mapping.manufacturer_part_number if primary_mapping else "")
        or (clue_info.normalized_clue if clue_info.clue_classification != "NO_RELIABLE_CLUE" else "")
        or (raw_pn if identity.part_number_type == "MPN" else "")
    )
    queried_mpn = (payload.proposed_mpn or "").strip() or default_fallback_mpn
    if not queried_mpn:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No verified MPN, saved draft MPN, or reliable description clue available for this IPN.",
        )
    if _norm_mpn_token(queried_mpn) not in permitted_query_tokens:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Arbitrary search strings are blocked by the identity gatekeeper: "
                "queried MPN must match the item's MPN, saved draft/verified mapping, or extracted description clue."
            ),
        )

    is_clue_discovery = bool(
        identity.part_number_type != "MPN"
        and not (identity.resolution_status == "RESOLVED" and existing_status == "VERIFIED")
        and clue_info.clue_classification != "NO_RELIABLE_CLUE"
        and clue_info.normalized_clue
        and _norm_mpn_token(queried_mpn) in {_norm_mpn_token(clue_info.normalized_clue), _norm_mpn_token(clue_info.raw_clue)}
    )
    clue_note = (
        f"Unverified description clue ({clue_info.clue_classification}): matches identify candidate families/parts for '{queried_mpn}', NOT confirmed equivalence for IPN '{raw_pn}'."
        if is_clue_discovery
        else None
    )

    # Scoped verified aliases ONLY for this IPN/MPN and target manufacturer
    candidate_mpns = list({m for m in (raw_pn, queried_mpn) if m})
    alias_rows = (
        await db.execute(
            select(PartNumberAlias).where(
                PartNumberAlias.verification_status == "VERIFIED",
                PartNumberAlias.variant_type != "QUALIFICATION_VARIANT",
                PartNumberAlias.requested_mpn.in_(candidate_mpns),
            )
        )
    ).scalars().all()
    canon_sel_key = (ManufacturerCanonicalizer.canonicalize(canonical_sel).canonical_name or canonical_sel).strip().lower()
    sel_mfr_key = (ManufacturerCanonicalizer.canonicalize(sel_mfr).canonical_name or sel_mfr).strip().lower()
    scoped_aliases = [
        {
            "returned_mpn": a.returned_mpn,
            "returned_manufacturer": a.returned_manufacturer,
            "verification_status": a.verification_status,
            "variant_type": a.variant_type,
        }
        for a in alias_rows
        if not getattr(a, "requested_manufacturer", None)
        or (ManufacturerCanonicalizer.canonicalize(a.requested_manufacturer).canonical_name or a.requested_manufacturer).strip().lower()
        in {canon_sel_key, sel_mfr_key}
    ]

    provider = provider_registry.get_default_provider()
    if not isinstance(provider, DigiKeyLifecycleProvider):
        return ManufacturerVerifyResponse(
            bom_item_id=str(item.id),
            original_part_number=raw_pn,
            selected_manufacturer=sel_mfr,
            canonical_manufacturer=canonical_sel,
            queried_mpn=queried_mpn,
            verification_outcome="PROVIDER_ERROR",
            auto_approved=False,
            persisted_to_database=False,
            existing_mapping_status=existing_status,
            reason=f"Active provider '{provider.source_name}' does not support candidate inspection.",
            candidates=[],
        )

    try:
        raw_candidates = await provider.lookup_candidates(
            manufacturer=canonical_sel,
            manufacturer_part_number=queried_mpn,
            verified_aliases=scoped_aliases,
            limit=10,
        )
    except DigiKeyClientError as exc:
        err_msg = str(exc)
        outcome = (
            "BLOCKED_OFFLINE"
            if "offline guard" in err_msg.lower() or "outbound" in err_msg.lower()
            else "PROVIDER_ERROR"
        )
        return ManufacturerVerifyResponse(
            bom_item_id=str(item.id),
            original_part_number=raw_pn,
            selected_manufacturer=sel_mfr,
            canonical_manufacturer=canonical_sel,
            queried_mpn=queried_mpn,
            verification_outcome=outcome,
            auto_approved=False,
            persisted_to_database=False,
            existing_mapping_status=existing_status,
            is_clue_discovery=is_clue_discovery,
            clue_classification=clue_info.clue_classification if is_clue_discovery else None,
            clue_search_note=clue_note,
            reason=err_msg,
            candidates=[],
        )

    items_out: List[ManufacturerProviderCandidateItem] = []
    exact_count = 0
    alias_count = 0
    acq_count = 0
    mfr_mismatch_count = 0
    same_oem_partial_count = 0
    other_oem_partial_count = 0
    same_oem_variant_count = 0
    partial_count = 0

    for c in raw_candidates:
        acq_note = ManufacturerCanonicalizer.check_acquisition_relationship(canonical_sel, c.manufacturer)
        cls_val = c.match_classification.value
        same_oem = _manufacturers_match(canonical_sel, c.manufacturer)
        requires_alias = bool(acq_note) or cls_val == MatchClassification.CLOSE_MATCH.value
        if cls_val == MatchClassification.EXACT_MATCH.value:
            exact_count += 1
        elif cls_val == MatchClassification.VERIFIED_ALIAS.value:
            alias_count += 1
        elif acq_note:
            acq_count += 1
        elif "manufacturer mismatch" in (c.match_reason or "").lower():
            mfr_mismatch_count += 1
        elif "prefix/suffix mismatch" in (c.match_reason or "").lower():
            partial_count += 1
            if same_oem:
                same_oem_partial_count += 1
            else:
                other_oem_partial_count += 1
        elif same_oem:
            same_oem_variant_count += 1

        items_out.append(
            ManufacturerProviderCandidateItem(
                candidate_mpn=c.matched_mpn,
                candidate_manufacturer=c.manufacturer,
                canonical_manufacturer=c.canonical_manufacturer,
                match_classification=cls_val,
                match_reason=c.match_reason,
                digikey_product_number=c.digikey_product_number,
                product_description=c.product_description,
                lifecycle_status=c.normalized_lifecycle.value,
                rohs_status=c.rohs_status,
                requires_alias_review=requires_alias,
            )
        )

    same_oem_total = same_oem_partial_count + same_oem_variant_count

    if not items_out:
        outcome = "NO_MATCH"
        summary_reason = f"No candidates returned for '{queried_mpn}' ({canonical_sel})."
    elif exact_count == 1 and alias_count == 0:
        if is_clue_discovery:
            outcome = "EXACT_CLUE_MATCH_UNVERIFIED"
            summary_reason = (
                f"1 candidate matched the unverified description clue '{queried_mpn}' ({canonical_sel}), "
                f"NOT a confirmed company IPN mapping for '{raw_pn}'. Verify package, grade, and ordering suffix before approval."
            )
        else:
            outcome = "EXACT_MATCH"
            summary_reason = (
                f"1 exact MPN + manufacturer match found for {canonical_sel}. "
                "Human review & approval required before storing identity mapping."
            )
    elif alias_count == 1 and exact_count == 0:
        outcome = "VERIFIED_ALIAS"
        summary_reason = (
            f"1 verified alias match found for {canonical_sel}. "
            "Confirm mapping decision explicitly before storing."
        )
    elif exact_count > 1 or alias_count > 1 or (exact_count + alias_count) > 1:
        outcome = "MULTIPLE_CANDIDATES"
        summary_reason = (
            f"{len(items_out)} candidates returned for '{queried_mpn}' ({canonical_sel}); verify package, temperature grade, and variant suffixes carefully."
        )
    elif acq_count > 0:
        outcome = "ACQUISITION_REVIEW_REQUIRED"
        summary_reason = (
            "Candidate shares a historical acquisition/legacy relationship; requires verified alias or engineering approval."
        )
    elif (
        is_clue_discovery
        and clue_info.clue_classification == "PRODUCT_FAMILY_CLUE"
        and same_oem_total > 0
    ):
        outcome = "PRODUCT_FAMILY_MATCH"
        summary_reason = (
            f"{same_oem_total} product-family candidate(s) matched manufacturer '{canonical_sel}' "
            f"for unverified clue '{queried_mpn}' ({len(items_out)} total returned); verify prefix, package, temperature grade, and ordering suffix."
        )
    elif mfr_mismatch_count > 0 and same_oem_total == 0:
        outcome = "MANUFACTURER_MISMATCH"
        summary_reason = (
            f"Exact clue/MPN candidates belonged to another manufacturer rather than '{canonical_sel}'."
        )
    elif same_oem_partial_count > 0 or (is_clue_discovery and same_oem_variant_count > 0):
        outcome = "PARTIAL_MPN_MATCH_ONLY"
        summary_reason = (
            f"{same_oem_total} partial prefix/suffix candidate(s) matched manufacturer '{canonical_sel}' "
            f"for '{queried_mpn}'; verify full prefix, grade, and ordering suffix before approval."
        )
    elif (not is_clue_discovery) and partial_count > 0:
        outcome = "PARTIAL_MPN_MATCH_ONLY"
        summary_reason = "Only partial prefix/suffix MPN matches were returned; rejected as exact identity."
    elif other_oem_partial_count > 0 and same_oem_total == 0:
        outcome = "MANUFACTURER_MISMATCH"
        summary_reason = f"Returned prefix/suffix candidates belonged to other manufacturers rather than '{canonical_sel}'."
    else:
        outcome = "MANUFACTURER_MISMATCH"
        summary_reason = f"Returned candidates did not match manufacturer '{canonical_sel}'."

    return ManufacturerVerifyResponse(
        bom_item_id=str(item.id),
        original_part_number=raw_pn,
        selected_manufacturer=sel_mfr,
        canonical_manufacturer=canonical_sel,
        queried_mpn=queried_mpn,
        verification_outcome=outcome,
        auto_approved=False,
        persisted_to_database=False,
        existing_mapping_status=existing_status,
        is_clue_discovery=is_clue_discovery,
        clue_classification=clue_info.clue_classification if is_clue_discovery else None,
        clue_search_note=clue_note,
        reason=summary_reason,
        candidates=items_out,
    )


@router.post("/records/{bom_item_id}/manufacturer-decision", response_model=ManufacturerDecisionResponse)
async def submit_manufacturer_decision(
    bom_item_id: str,
    payload: ManufacturerDecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Record an authorized per-manufacturer identity decision in `manufacturer_identity_mappings`.
    Supports multiple distinct verified OEM identities per PN without overwriting primary mappings.
    """
    item = await _load_authorized_bom_item(bom_item_id, current_user, db)
    raw_pn = (item.original_part_number or "").strip()
    raw_mfr = (item.original_manufacturer or "").strip()
    raw_desc = (item.original_description or "").strip()
    if not raw_pn:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="BOM item is missing a part number.")

    sel_mfr = (payload.raw_manufacturer or "").strip()
    if not sel_mfr:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="raw_manufacturer is required.")

    mapped_sel = ManufacturerCanonicalizer.canonicalize(sel_mfr)
    canonical_sel = (payload.canonical_manufacturer or mapped_sel.canonical_name or sel_mfr).strip()
    canon_sel_key = (ManufacturerCanonicalizer.canonicalize(canonical_sel).canonical_name or canonical_sel).strip().lower()
    sel_mfr_key = (ManufacturerCanonicalizer.canonicalize(sel_mfr).canonical_name or sel_mfr).strip().lower()

    oems_for_item, _ = ManufacturerParser.parse_with_distributors(raw_mfr)
    permitted_keys = _permitted_mfr_keys(oems_for_item)
    if permitted_keys and canon_sel_key not in permitted_keys and sel_mfr_key not in permitted_keys:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected manufacturer is not in the permitted candidate set for this BOM item.",
        )

    evidence = (payload.verification_evidence or "").strip() or None
    proposed_mpn = (payload.manufacturer_part_number or "").strip()

    pn_type = PartClassifier.classify(raw_pn, description=raw_desc, manufacturer=sel_mfr)
    is_custom, custom_reason = PartClassifier.assess_custom_component(raw_pn, description=raw_desc, manufacturer=sel_mfr)

    if payload.action == "REJECT" and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only authorized administrators may reject shared manufacturer mappings.",
        )

    if payload.action == "ACCEPT":
        if not payload.save_as_draft and current_user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only authorized administrators may mark a manufacturer identity VERIFIED.",
            )
        if not payload.save_as_draft and not _is_meaningful_evidence(evidence):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Meaningful independent verification_evidence (datasheet, AML, QPL, or OEM reference) is required before verifying a manufacturer identity.",
            )
        if not proposed_mpn:
            if pn_type == "MPN" and not is_custom:
                proposed_mpn = raw_pn
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="An explicit commercial manufacturer_part_number is required for IPN/custom acceptance.",
                )
        if is_custom and not (payload.manufacturer_part_number or "").strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Custom component blocked ({custom_reason}); provide explicit commercial MPN evidence.",
            )

    await ensure_mfr_identity_table(db)

    existing = (
        await db.execute(
            select(ManufacturerIdentityCandidate).where(
                ManufacturerIdentityCandidate.internal_part_number == raw_pn,
                ManufacturerIdentityCandidate.canonical_manufacturer == canonical_sel,
            )
        )
    ).scalar_one_or_none()

    if (
        existing
        and existing.reviewed_by
        and existing.reviewed_by != current_user.id
        and current_user.role != "admin"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Globally shared manufacturer identity record cannot be modified by an unauthorized BOM owner.",
        )

    if (
        existing
        and existing.verification_status == "VERIFIED"
        and (
            payload.action != "ACCEPT"
            or payload.save_as_draft
            or (proposed_mpn and existing.manufacturer_part_number != proposed_mpn)
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Existing VERIFIED manufacturer identity for '{raw_pn}' / '{canonical_sel}' "
                f"({existing.manufacturer_part_number}) cannot be silently overwritten or downgraded."
            ),
        )

    # Primary verified PartNumberMapping for the SAME canonical OEM should also not be overwritten
    primary = (
        await db.execute(
            select(PartNumberMapping)
            .options(selectinload(PartNumberMapping.manufacturer))
            .where(PartNumberMapping.internal_part_number == raw_pn)
        )
    ).scalar_one_or_none()
    if (
        primary
        and primary.verification_status == "VERIFIED"
        and getattr(primary, "manufacturer", None)
        and primary.manufacturer.name.strip().lower() == canonical_sel.lower()
        and proposed_mpn
        and primary.manufacturer_part_number != proposed_mpn
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Primary VERIFIED mapping for '{raw_pn}' / '{canonical_sel}' "
                f"({primary.manufacturer_part_number}) cannot be overwritten."
            ),
        )

    if payload.action == "ACCEPT":
        ver_status = "DRAFT" if payload.save_as_draft else "VERIFIED"
    elif payload.action == "REJECT":
        ver_status = "REJECTED"
    elif payload.action == "REQUEST_COMPANY_DOCS":
        ver_status = "NEEDS_COMPANY_DOCS"
    else:
        ver_status = "DRAFT"

    stored_mpn = proposed_mpn or (raw_pn if pn_type == "MPN" and not is_custom else "")
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)

    if existing:
        existing.raw_manufacturer = sel_mfr
        existing.manufacturer_part_number = stored_mpn or existing.manufacturer_part_number
        existing.match_classification = payload.match_classification or existing.match_classification
        existing.verification_status = ver_status
        existing.decision_action = payload.action
        existing.verification_evidence = evidence or existing.verification_evidence
        existing.reviewed_by = current_user.id
        if ver_status == "VERIFIED":
            existing.verified_by = current_user.id
            existing.verified_at = now_naive
        record = existing
    else:
        record = ManufacturerIdentityCandidate(
            internal_part_number=raw_pn,
            raw_manufacturer=sel_mfr,
            canonical_manufacturer=canonical_sel,
            manufacturer_part_number=stored_mpn,
            match_classification=payload.match_classification,
            verification_status=ver_status,
            decision_action=payload.action,
            verification_evidence=evidence,
            mapping_source="phase5a_manual_review",
            reviewed_by=current_user.id,
            verified_by=current_user.id if ver_status == "VERIFIED" else None,
            verified_at=now_naive if ver_status == "VERIFIED" else None,
        )
        db.add(record)

    await db.commit()
    await db.refresh(record)

    return ManufacturerDecisionResponse(
        mapping_id=record.id,
        internal_part_number=record.internal_part_number,
        canonical_manufacturer=record.canonical_manufacturer,
        manufacturer_part_number=record.manufacturer_part_number,
        verification_status=record.verification_status,
        decision_action=record.decision_action,
        verification_evidence=record.verification_evidence,
        persisted_table="manufacturer_identity_mappings",
        message=f"Saved {record.decision_action} ({record.verification_status}) for {record.canonical_manufacturer}.",
    )
