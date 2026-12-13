from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import selectinload

from app.models.models import ManufacturerIdentityCandidate, PartNumberMapping
from app.services.identity.models import ResolvedPartIdentity, VerifiedManufacturerIdentity
from app.services.identity.manufacturer_parser import ManufacturerParser
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer, ManufacturerMapping
from app.services.identity.part_classifier import PartClassifier


def _deduplicate_oems(oems: List[str]) -> Tuple[List[Tuple[str, ManufacturerMapping]], List[str]]:
    """
    Deduplicate multiple OEM entries ONLY when they share an identical established
    same-entity canonical identity (CONFIRMED_ALIAS or identical normalized name).
    Never collapses corporate acquisitions (POSSIBLE_ALIAS) or distinct manufacturers.
    """
    unique_entries: List[Tuple[str, ManufacturerMapping]] = []
    seen_keys: set[str] = set()
    dedup_names: List[str] = []

    for oem in oems:
        mapped = ManufacturerCanonicalizer.canonicalize(oem)
        if mapped.mapping_status == "CONFIRMED_ALIAS":
            dedup_key = f"CONFIRMED::{mapped.canonical_name.strip().lower()}"
        elif mapped.mapping_status == "DISTINCT":
            dedup_key = f"DISTINCT::{mapped.canonical_name.strip().lower()}"
        else:
            # Keep POSSIBLE_ALIAS (acquisition/legacy uncertainty) distinct per raw string
            dedup_key = f"POSSIBLE::{mapped.raw_name.strip().lower()}"

        if dedup_key not in seen_keys:
            seen_keys.add(dedup_key)
            unique_entries.append((oem, mapped))
            dedup_names.append(mapped.canonical_name or oem)

    return unique_entries, dedup_names


async def load_mfr_identity_candidates(
    db: AsyncSession,
    *,
    verified_only: bool = False,
) -> Dict[str, List[ManufacturerIdentityCandidate]]:
    """Safely batch-load manufacturer-specific identity candidates (tolerates pre-table DBs cleanly)."""
    if not isinstance(db, AsyncSession):
        return {}
    try:
        stmt = select(ManufacturerIdentityCandidate).order_by(ManufacturerIdentityCandidate.created_at.asc())
        if verified_only:
            stmt = stmt.where(ManufacturerIdentityCandidate.verification_status == "VERIFIED")
        res = await db.execute(stmt)
        grouped: Dict[str, List[ManufacturerIdentityCandidate]] = {}
        for row in res.scalars().all():
            grouped.setdefault(row.internal_part_number, []).append(row)
        return grouped
    except OperationalError:
        return {}


async def ensure_mfr_identity_table(db: AsyncSession) -> None:
    """Create manufacturer_identity_mappings non-destructively on the active DB session if absent."""
    if not isinstance(db, AsyncSession):
        return
    conn = await db.connection()
    await conn.run_sync(lambda sync_conn: ManufacturerIdentityCandidate.__table__.create(sync_conn, checkfirst=True))


class IdentityResolver:

    @staticmethod
    async def resolve(
        raw_pn: str,
        raw_mfr: str,
        db: AsyncSession,
        *,
        preloaded_mappings: Optional[Dict[str, PartNumberMapping]] = None,
        preloaded_mfr_identities: Optional[Dict[str, List[ManufacturerIdentityCandidate]]] = None,
        raw_description: Optional[str] = None,
    ) -> ResolvedPartIdentity:
        """
        Resolves part identity from raw strings and verified DB tables.
        Supports:
        1) Primary verified PartNumberMapping overrides (never overwritten)
        2) Supplemental multi-manufacturer Verified identities in ManufacturerIdentityCandidate
        3) Distributor separation, same-entity deduplication, acquisition safeguards, custom blocking
        """
        pn_type = PartClassifier.classify(raw_pn, description=raw_description, manufacturer=raw_mfr)
        is_custom, custom_reason = PartClassifier.assess_custom_component(
            raw_pn, description=raw_description, manufacturer=raw_mfr
        )
        parsed_oems, parsed_distributors = ManufacturerParser.parse_with_distributors(raw_mfr)

        identity = ResolvedPartIdentity(
            original_part_number=str(raw_pn).strip() if raw_pn else "",
            part_number_type=pn_type,
            manufacturer_raw=str(raw_mfr).strip() if raw_mfr else "",
            resolution_status="MISSING_DATA",
            resolution_source="Direct",
            parsed_oems=parsed_oems,
            parsed_distributors=parsed_distributors,
            is_custom_component=is_custom,
            custom_reason=custom_reason,
        )

        if not identity.original_part_number:
            identity.resolution_status = "MISSING_DATA"
            identity.block_reason = "MISSING_PART_NUMBER"
            return identity

        # Precompute OEM deduplication when OEM candidates exist
        unique_oems: List[Tuple[str, ManufacturerMapping]] = []
        if parsed_oems:
            unique_oems, dedup_names = _deduplicate_oems(parsed_oems)
            identity.deduplicated_oems = dedup_names

        # 3A. Load primary PartNumberMapping
        if preloaded_mappings is not None:
            mapping = preloaded_mappings.get(identity.original_part_number)
        else:
            result = await db.execute(
                select(PartNumberMapping)
                .options(selectinload(PartNumberMapping.manufacturer))
                .where(PartNumberMapping.internal_part_number == identity.original_part_number)
            )
            mapping = result.scalar_one_or_none()

        # 3B. Load verified per-manufacturer identities (additive Phase 5A table)
        mfr_rows: List[ManufacturerIdentityCandidate] = []
        if preloaded_mfr_identities is not None:
            mfr_rows = [
                r
                for r in preloaded_mfr_identities.get(identity.original_part_number, [])
                if getattr(r, "verification_status", None) == "VERIFIED"
            ]
        elif isinstance(db, AsyncSession):
            try:
                mfr_res = await db.execute(
                    select(ManufacturerIdentityCandidate).where(
                        ManufacturerIdentityCandidate.internal_part_number == identity.original_part_number,
                        ManufacturerIdentityCandidate.verification_status == "VERIFIED",
                    )
                )
                mfr_rows = list(mfr_res.scalars().all())
            except OperationalError:
                mfr_rows = []

        verified_list: List[VerifiedManufacturerIdentity] = []
        seen_ver_mfrs: set[str] = set()

        if mapping and mapping.verification_status == "VERIFIED":
            mfr_rel = getattr(mapping, "manufacturer", None)
            canon_primary = (
                mfr_rel.name
                if mfr_rel
                else (identity.deduplicated_oems[0] if len(identity.deduplicated_oems) == 1 else None)
            )
            if canon_primary and mapping.manufacturer_part_number:
                seen_ver_mfrs.add(canon_primary.strip().lower())
                verified_list.append(
                    VerifiedManufacturerIdentity(
                        mapping_id=getattr(mapping, "id", None),
                        canonical_manufacturer=canon_primary,
                        raw_manufacturer=identity.manufacturer_raw or None,
                        manufacturer_part_number=mapping.manufacturer_part_number,
                        verification_status="VERIFIED",
                        verification_evidence=getattr(mapping, "notes", None),
                        mapping_source=getattr(mapping, "mapping_source", None) or "part_number_mapping_table",
                    )
                )

        for r in mfr_rows:
            c_key = (r.canonical_manufacturer or "").strip().lower()
            if c_key and c_key not in seen_ver_mfrs:
                seen_ver_mfrs.add(c_key)
                verified_list.append(
                    VerifiedManufacturerIdentity(
                        mapping_id=r.id,
                        canonical_manufacturer=r.canonical_manufacturer,
                        raw_manufacturer=r.raw_manufacturer,
                        manufacturer_part_number=r.manufacturer_part_number,
                        verification_status="VERIFIED",
                        verification_evidence=r.verification_evidence,
                        mapping_source=r.mapping_source or "manufacturer_identity_mappings",
                    )
                )

        identity.verified_identities = verified_list

        # If caller queried a SINGLE specific manufacturer (len(unique_oems) == 1) and that OEM
        # is among the verified identities, select that OEM specifically so multi-OEM verified parts
        # can undergo isolated per-manufacturer lookup/evaluation.
        requested_canon = unique_oems[0][1].canonical_name.strip().lower() if len(unique_oems) == 1 else None
        if requested_canon and verified_list:
            matched_ver = next(
                (v for v in verified_list if v.canonical_manufacturer.strip().lower() == requested_canon),
                None,
            )
            if matched_ver is not None:
                identity.manufacturer_part_number = matched_ver.manufacturer_part_number
                identity.manufacturer_canonical = matched_ver.canonical_manufacturer
                identity.resolution_status = "RESOLVED"
                identity.resolution_confidence = 1.0 if matched_ver.mapping_source == "part_number_mapping_table" else 0.95
                identity.resolution_source = matched_ver.mapping_source
                return identity

        # 3C. Authoritative override from primary verified PartNumberMapping
        if mapping and mapping.verification_status == "VERIFIED":
            identity.manufacturer_part_number = mapping.manufacturer_part_number
            identity.resolution_status = "RESOLVED"
            identity.resolution_confidence = 1.0
            identity.resolution_source = "part_number_mapping_table"
            mfr_rel = getattr(mapping, "manufacturer", None)
            if mfr_rel:
                identity.manufacturer_canonical = mfr_rel.name
                identity.manufacturer_id = mapping.manufacturer_id
            elif len(identity.deduplicated_oems) == 1:
                identity.manufacturer_canonical = identity.deduplicated_oems[0]
            if len(verified_list) > 1:
                # Preserve isolation when additional manufacturer identities also exist:
                # keep individual verified records separated rather than guessing one generic lookup
                identity.block_reason = "MULTIPLE_VERIFIED_OEMS_SEPARATED"
            return identity

        # 3D. Verified per-manufacturer identities from Phase 5A table
        if len(verified_list) == 1:
            v = verified_list[0]
            identity.manufacturer_part_number = v.manufacturer_part_number
            identity.manufacturer_canonical = v.canonical_manufacturer
            identity.resolution_status = "RESOLVED"
            identity.resolution_confidence = 0.95
            identity.resolution_source = "manufacturer_identity_mappings"
            return identity

        if len(verified_list) > 1:
            # Multiple distinct OEMs verified for this PN (e.g. LM2901 under TI, ST, onsemi):
            # Component identity IS resolved cleanly as 1 BOM item while preserving every OEM separately
            # and requiring OEM-specific lifecycle/compliance lookups rather than picking OEM #1 blindly.
            identity.manufacturer_part_number = verified_list[0].manufacturer_part_number
            identity.manufacturer_canonical = None
            identity.resolution_status = "RESOLVED"
            identity.resolution_confidence = 0.95
            identity.resolution_source = "manufacturer_identity_mappings"
            identity.block_reason = "MULTIPLE_VERIFIED_OEMS_USE_PER_OEM_LOOKUP"
            return identity

        # 4. No verified mapping — check if only distributor(s) exist without any OEM
        if not parsed_oems:
            if parsed_distributors:
                identity.resolution_status = "REQUIRES_MANUFACTURER_REVIEW"
                identity.block_reason = "DISTRIBUTOR_ONLY_NO_OEM"
            else:
                identity.resolution_status = "MISSING_DATA"
                identity.block_reason = "MISSING_MANUFACTURER"
            return identity

        # 5. Multiple distinct OEM candidates remain ambiguous until engineering selection/verification
        if len(unique_oems) > 1:
            identity.resolution_status = "AMBIGUOUS"
            identity.block_reason = "AMBIGUOUS_MANUFACTURER"
            return identity

        # Single canonical OEM remaining
        _, mfr_mapping = unique_oems[0]

        if mfr_mapping.mapping_status == "POSSIBLE_ALIAS":
            identity.resolution_status = "REQUIRES_MANUFACTURER_REVIEW"
            identity.manufacturer_canonical = mfr_mapping.canonical_name
            identity.block_reason = "POSSIBLE_MANUFACTURER_ALIAS"
            return identity

        identity.manufacturer_canonical = mfr_mapping.canonical_name

        # 6. Custom component drawings / PCBs without verified mapping remain blocked
        if pn_type == "CUSTOM":
            identity.resolution_status = "REQUIRES_MPN_MAPPING"
            identity.block_reason = "CUSTOM_DOCUMENTATION_REQUIRED"
            return identity

        # 7. Standard MPN vs IPN vs Ambiguous PN
        if pn_type == "MPN":
            identity.manufacturer_part_number = PartClassifier.normalize_mpn_token(identity.original_part_number)
            identity.resolution_status = "RESOLVED"
            identity.resolution_confidence = 0.9
        elif pn_type == "IPN":
            identity.resolution_status = "REQUIRES_MPN_MAPPING"
            identity.block_reason = "IDENTITY_NOT_VERIFIED"
        else:
            identity.resolution_status = "AMBIGUOUS"
            identity.block_reason = "AMBIGUOUS_PART_NUMBER"

        return identity

    @staticmethod
    def can_lookup_lifecycle(identity: ResolvedPartIdentity) -> bool:
        """
        Gatekeeper function. Returns True ONLY if an unambiguous single-OEM
        (or primary verified) MPN+manufacturer identity is resolved for lookup.
        """
        if identity.resolution_status != "RESOLVED":
            return False
        if not identity.manufacturer_part_number:
            return False
        if not identity.manufacturer_canonical:
            return False
        if identity.part_number_type == "CUSTOM" and identity.resolution_source not in {
            "part_number_mapping_table",
            "manufacturer_identity_mappings",
        }:
            return False
        return True


def pil_matches_identity(pil: Any, identity: ResolvedPartIdentity) -> bool:
    """
    Prevent cached/historical PartIdentityLifecycle evidence from leaking across
    different manufacturers or applying to blocked/ambiguous multi-OEM rows.
    """
    if pil is None or identity is None:
        return False
    if not IdentityResolver.can_lookup_lifecycle(identity):
        return False
    target_mfr = (identity.manufacturer_canonical or "").strip()
    pil_mfr = (getattr(pil, "manufacturer", None) or "").strip()
    if target_mfr and pil_mfr:
        from app.services.lifecycle.digikey_client import _manufacturers_match
        if not _manufacturers_match(target_mfr, pil_mfr):
            return False
    return True
