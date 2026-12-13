import asyncio
import inspect
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import NonCallableMock
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.config import settings
from app.models.models import BOMItem, PartNumberAlias, PartNumberMapping
from app.models.lifecycle import PartIdentityLifecycle
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from app.services.identity.resolver import (
    IdentityResolver,
    load_mfr_identity_candidates,
    pil_matches_identity,
)
from app.services.identity.models import ResolvedPartIdentity
from .digikey_client import DigiKeyClientError, DigiKeyErrorCategory, _sanitize_text
from .provider import LifecycleProvider
from .models import FreshnessStatus, LifecycleData
from .trust_policy import (
    ensure_utc_datetime,
    evaluate_lifecycle_freshness,
    get_provider_execution_type,
    get_provider_metrics_and_quota,
    is_live_provider_execution,
    is_trusted_real_provider,
    is_verified_lifecycle_record,
    normalize_provider_name,
)


# Maps resolution_status to a human-readable block reason
_BLOCK_REASONS = {
    "MISSING_DATA": "Part number or manufacturer data is missing.",
    "AMBIGUOUS": "Ambiguous manufacturer identity. Manual review required.",
    "REQUIRES_MPN_MAPPING": "A verified IPN → MPN mapping is required before lifecycle lookup.",
    "REQUIRES_MANUFACTURER_REVIEW": "Manufacturer requires manual review before lifecycle lookup.",
}

# Process-local single-flight coordinator keyed by (event_loop_id, provider_id, identity_key)
# to prevent duplicate concurrent outbound API requests for the same verified identity.
_INFLIGHT_LOOKUPS: Dict[Tuple[int, int, str], asyncio.Future] = {}


def _normalize_mpn_key(mpn: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", (mpn or "").strip().upper())


class LifecycleService:
    def __init__(
        self,
        provider: LifecycleProvider,
        identity_resolver: IdentityResolver,
        secondary_provider: Optional[LifecycleProvider] = None,
    ):
        self.provider = provider
        self.identity_resolver = identity_resolver
        self.secondary_provider = secondary_provider

    def _block_reason(self, identity: ResolvedPartIdentity) -> str:
        """Derives a human-readable block reason from the identity resolution status."""
        return _BLOCK_REASONS.get(
            identity.resolution_status,
            f"Identity not resolved (status: {identity.resolution_status})."
        )

    def _canonical_mfr_key(self, name: Optional[str]) -> str:
        cleaned = (name or "").strip()
        if not cleaned:
            return ""
        mapping = ManufacturerCanonicalizer.canonicalize(cleaned)
        return (mapping.canonical_name or cleaned).strip().lower()

    async def _fetch_verified_aliases(
        self,
        identity: ResolvedPartIdentity,
        db: Optional[AsyncSession],
    ) -> List[Dict[str, str]]:
        """Load human-verified, non-qualification aliases matching this identity."""
        if db is None:
            return []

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
        scalars_obj = alias_res.scalars() if alias_res is not None else None
        rows = scalars_obj.all() if scalars_obj is not None and hasattr(scalars_obj, "all") else []
        if not isinstance(rows, (list, tuple)):
            return []

        expected_mfr_keys = {
            self._canonical_mfr_key(m)
            for m in (identity.manufacturer_canonical, identity.manufacturer_raw)
            if m and m.strip()
        }

        verified: List[Dict[str, str]] = []
        for row in rows:
            req_mfr_key = self._canonical_mfr_key(getattr(row, "requested_manufacturer", None))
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

    async def _call_provider_lookup(
        self,
        provider: LifecycleProvider,
        identity: ResolvedPartIdentity,
        verified_aliases: List[Dict[str, str]],
    ) -> Optional[LifecycleData]:
        kwargs: Dict[str, Any] = {
            "manufacturer": identity.manufacturer_canonical,
            "manufacturer_part_number": identity.manufacturer_part_number,
        }
        if verified_aliases:
            try:
                sig = inspect.signature(provider.lookup)
                if "verified_aliases" in sig.parameters:
                    kwargs["verified_aliases"] = verified_aliases
            except (TypeError, ValueError):
                pass
        return await provider.lookup(**kwargs)

    async def _call_provider_lookup_singleflight(
        self,
        provider: LifecycleProvider,
        identity: ResolvedPartIdentity,
        verified_aliases: List[Dict[str, str]],
    ) -> Tuple[Optional[LifecycleData], bool]:
        """
        Coalesce concurrent outbound lookups for the exact same verified identity on
        the same provider instance and event loop, avoiding duplicate API calls.
        Returns (LifecycleData | None, coalesced_from_inflight: bool).
        """
        loop = asyncio.get_running_loop()
        alias_sig = ",".join(
            sorted(
                _normalize_mpn_key(a.get("returned_mpn"))
                for a in verified_aliases
                if a.get("returned_mpn")
            )
        )
        identity_key = (
            f"{normalize_provider_name(getattr(provider, 'source_name', ''))}::"
            f"{self._canonical_mfr_key(identity.manufacturer_canonical)}::"
            f"{_normalize_mpn_key(identity.manufacturer_part_number)}::"
            f"{alias_sig}"
        )
        coord_key = (id(loop), id(provider), identity_key)

        existing_future = _INFLIGHT_LOOKUPS.get(coord_key)
        if existing_future is not None and not existing_future.done():
            result, err = await asyncio.shield(existing_future)
            if err is not None:
                raise err
            if isinstance(result, LifecycleData):
                return result.model_copy(update={"is_cached": True}), True
            return result, True

        leader_future: asyncio.Future = loop.create_future()
        _INFLIGHT_LOOKUPS[coord_key] = leader_future
        try:
            result = await self._call_provider_lookup(provider, identity, verified_aliases)
            if not leader_future.done():
                leader_future.set_result((result, None))
            return result, False
        except Exception as exc:
            if not leader_future.done():
                leader_future.set_result((None, exc))
            raise
        finally:
            if _INFLIGHT_LOOKUPS.get(coord_key) is leader_future:
                _INFLIGHT_LOOKUPS.pop(coord_key, None)

    @staticmethod
    def _build_cached_lifecycle_data(
        record: PartIdentityLifecycle,
        *,
        freshness_status: str,
        refresh_required: bool,
        retention_policy: str,
    ) -> LifecycleData:
        retrieved = ensure_utc_datetime(record.retrieved_at) or datetime.now(timezone.utc)
        return LifecycleData(
            manufacturer=record.manufacturer or "",
            manufacturer_part_number=record.manufacturer_part_number or record.internal_part_number,
            lifecycle_status=record.lifecycle_status,
            product_status=record.product_status,
            is_obsolete=record.is_obsolete,
            is_discontinued=record.is_discontinued,
            end_of_life_date=record.end_of_life_date,
            availability_status=record.availability_status,
            match_type=record.match_type,
            source=record.provider or "unknown",
            retrieved_at=retrieved,
            freshness_status=freshness_status,
            is_cached=True,
            refresh_required=refresh_required,
            retention_policy=retention_policy,
        )

    async def lookup_identity(
        self,
        identity: ResolvedPartIdentity,
        db: AsyncSession = None,
        *,
        skip_live_lookup_reason: Optional[str] = None,
        force_refresh: bool = False,
    ) -> dict:
        """
        Enforces identity gatekeeper, DB-first freshness & retention checks,
        and single-flight safe refresh without fabricating lifecycle statuses.
        """
        # 1. GATEKEEPER CHECK: Non-negotiable.
        allowed = self.identity_resolver.can_lookup_lifecycle(identity)

        if not allowed:
            return {
                "lookup_status": "BLOCKED",
                "reason": self._block_reason(identity),
                "lifecycle_data": None,
                "execution_type": "BLOCKED_BY_GATEKEEPER",
                "freshness_status": FreshnessStatus.UNKNOWN.value,
                "is_cached": False,
                "refresh_required": False,
            }

        # 1.5 Database-First Lookup (Trusted Verified Real Data + Freshness Policy)
        cache_ttl_days = getattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)
        existing_record: Optional[PartIdentityLifecycle] = None
        existing_eval = None

        if db:
            record_query = await db.execute(
                select(PartIdentityLifecycle).where(
                    PartIdentityLifecycle.internal_part_number == identity.original_part_number
                )
            )
            existing_record = record_query.scalars().first()
            if existing_record and not pil_matches_identity(existing_record, identity):
                existing_record = None
            existing_eval = evaluate_lifecycle_freshness(
                existing_record,
                ttl_days=cache_ttl_days,
            )

            bypass_cache_for_refresh = bool(
                force_refresh and is_trusted_real_provider(self.provider.source_name)
            )

            if (
                not bypass_cache_for_refresh
                and is_verified_lifecycle_record(
                    existing_record,
                    require_match_type=True,
                    ttl_days=cache_ttl_days,
                )
                and existing_eval.cache_eligible
            ):
                cached_data = self._build_cached_lifecycle_data(
                    existing_record,
                    freshness_status=existing_eval.freshness_status.value,
                    refresh_required=existing_eval.refresh_required,
                    retention_policy=existing_eval.retention_policy,
                )
                return {
                    "lookup_status": "SUCCESS",
                    "reason": None,
                    "lifecycle_data": cached_data,
                    "execution_type": "DATABASE_HIT",
                    "provider_source": existing_record.provider,
                    "freshness_status": existing_eval.freshness_status.value,
                    "is_cached": True,
                    "is_live_data": False,
                    "refresh_required": existing_eval.refresh_required,
                    "retention_policy": existing_eval.retention_policy,
                    "retrieved_at": existing_eval.retrieved_at,
                }

            # If no fresh usable cache hit exists and no real verified row exists yet,
            # check whether this verified identity is running in mock/untrusted mode.
            if existing_record is None or not is_trusted_real_provider(self.provider.source_name):
                mapping_query = await db.execute(
                    select(PartNumberMapping).where(
                        PartNumberMapping.internal_part_number == identity.original_part_number
                    )
                )
                mapping = mapping_query.scalars().first()
                if mapping and mapping.verification_status == "VERIFIED":
                    if not is_trusted_real_provider(self.provider.source_name):
                        return {
                            "lookup_status": "NOT_AVAILABLE",
                            "reason": "Real verified lifecycle data is unavailable for this verified identity.",
                            "lifecycle_data": None,
                            "execution_type": "NOT_AVAILABLE_IN_DB",
                            "freshness_status": (
                                existing_eval.freshness_status.value
                                if existing_eval is not None
                                else FreshnessStatus.UNKNOWN.value
                            ),
                            "is_cached": False,
                            "refresh_required": True,
                        }

        has_permitted_stale_evidence = bool(
            existing_record is not None
            and existing_eval is not None
            and is_verified_lifecycle_record(
                existing_record,
                require_match_type=True,
                ttl_days=cache_ttl_days,
                allow_stale=True,
            )
            and existing_eval.freshness_status == FreshnessStatus.STALE
            and not existing_eval.retention_expired
        )

        # Short-circuit live calls if batch daily quota is already exhausted
        if skip_live_lookup_reason and is_trusted_real_provider(self.provider.source_name):
            fail_payload: Dict[str, Any] = {
                "lookup_status": "FAILED",
                "reason": skip_live_lookup_reason,
                "lifecycle_data": None,
                "execution_type": "FAILED",
                "error_category": DigiKeyErrorCategory.QUOTA_EXHAUSTED.value,
                "freshness_status": (
                    existing_eval.freshness_status.value
                    if existing_eval is not None
                    else FreshnessStatus.UNKNOWN.value
                ),
                "refresh_required": True,
            }
            if has_permitted_stale_evidence and existing_record is not None and existing_eval is not None:
                fail_payload["stale_evidence_preserved"] = True
                fail_payload["preserved_source"] = existing_record.provider
                fail_payload["preserved_retrieved_at"] = existing_eval.retrieved_at
            return fail_payload

        # 2. Primary Provider Lookup (single-flight protected + verified aliases forwarded)
        verified_aliases = await self._fetch_verified_aliases(identity, db)
        primary_data = None
        coalesced = False
        primary_error: Optional[Exception] = None
        primary_error_category: Optional[str] = None
        try:
            primary_data, coalesced = await self._call_provider_lookup_singleflight(
                self.provider, identity, verified_aliases
            )
        except DigiKeyClientError as e:
            primary_error = e
            primary_error_category = e.category.value
        except Exception as e:
            primary_error = e
            primary_error_category = getattr(getattr(e, "category", None), "value", "provider_error")

        if primary_data:
            if not coalesced:
                primary_data = primary_data.model_copy(
                    update={
                        "freshness_status": FreshnessStatus.FRESH.value,
                        "is_cached": False,
                        "refresh_required": False,
                    }
                )
            else:
                primary_data = primary_data.model_copy(
                    update={
                        "freshness_status": FreshnessStatus.FRESH.value,
                        "is_cached": True,
                        "refresh_required": False,
                    }
                )
            exec_type = (
                "DATABASE_HIT"
                if coalesced
                else get_provider_execution_type(self.provider.source_name)
            )
            return {
                "lookup_status": "SUCCESS",
                "reason": "Coalesced with active concurrent provider lookup (0 extra quota)." if coalesced else None,
                "lifecycle_data": primary_data,
                "execution_type": exec_type,
                "provider_source": primary_data.source,
                "freshness_status": FreshnessStatus.FRESH.value,
                "is_cached": coalesced,
                "is_live_data": not coalesced,
                "refresh_required": False,
                "retrieved_at": ensure_utc_datetime(primary_data.retrieved_at),
            }

        # Never fall back to secondary/mock providers on auth, quota, rate-limit, or server errors.
        if primary_error is not None:
            fail_payload = {
                "lookup_status": "FAILED",
                "reason": _sanitize_text(str(primary_error)),
                "lifecycle_data": None,
                "execution_type": "FAILED",
                "error_category": primary_error_category,
                "freshness_status": (
                    existing_eval.freshness_status.value
                    if existing_eval is not None
                    else FreshnessStatus.UNKNOWN.value
                ),
                "refresh_required": True,
            }
            if has_permitted_stale_evidence and existing_record is not None and existing_eval is not None:
                fail_payload["stale_evidence_preserved"] = True
                fail_payload["preserved_source"] = existing_record.provider
                fail_payload["preserved_retrieved_at"] = existing_eval.retrieved_at
            return fail_payload

        # 3. Fallback to Secondary Provider (only if explicitly wired AND genuine NO_MATCH from primary)
        if self.secondary_provider:
            try:
                secondary_data, sec_coalesced = await self._call_provider_lookup_singleflight(
                    self.secondary_provider, identity, verified_aliases
                )
                if secondary_data:
                    secondary_data = secondary_data.model_copy(
                        update={
                            "freshness_status": FreshnessStatus.FRESH.value,
                            "is_cached": sec_coalesced,
                            "refresh_required": False,
                        }
                    )
                    return {
                        "lookup_status": "SUCCESS",
                        "reason": None,
                        "lifecycle_data": secondary_data,
                        "execution_type": "DATABASE_HIT" if sec_coalesced else "SECONDARY_PROVIDER",
                        "provider_source": secondary_data.source,
                        "freshness_status": FreshnessStatus.FRESH.value,
                        "is_cached": sec_coalesced,
                        "is_live_data": not sec_coalesced,
                        "refresh_required": False,
                        "retrieved_at": ensure_utc_datetime(secondary_data.retrieved_at),
                    }
                return {
                    "lookup_status": "FAILED",
                    "reason": (
                        f"No data returned by primary ({self.provider.source_name}) "
                        f"or secondary ({self.secondary_provider.source_name}) provider."
                    ),
                    "lifecycle_data": None,
                    "execution_type": "FAILED",
                    "error_category": "not_found",
                    "freshness_status": (
                        existing_eval.freshness_status.value
                        if existing_eval is not None
                        else FreshnessStatus.UNKNOWN.value
                    ),
                    "refresh_required": True,
                }
            except Exception as e:
                return {
                    "lookup_status": "FAILED",
                    "reason": (
                        f"Secondary provider ({self.secondary_provider.source_name}) error: "
                        f"{_sanitize_text(str(e))}"
                    ),
                    "lifecycle_data": None,
                    "execution_type": "FAILED",
                    "error_category": getattr(getattr(e, "category", None), "value", "provider_error"),
                    "freshness_status": (
                        existing_eval.freshness_status.value
                        if existing_eval is not None
                        else FreshnessStatus.UNKNOWN.value
                    ),
                    "refresh_required": True,
                }

        not_found_payload: Dict[str, Any] = {
            "lookup_status": "FAILED",
            "reason": "Provider returned no data.",
            "lifecycle_data": None,
            "execution_type": "FAILED",
            "error_category": "not_found",
            "freshness_status": (
                existing_eval.freshness_status.value
                if existing_eval is not None
                else FreshnessStatus.UNKNOWN.value
            ),
            "refresh_required": True,
        }
        if has_permitted_stale_evidence and existing_record is not None and existing_eval is not None:
            not_found_payload["stale_evidence_preserved"] = True
            not_found_payload["preserved_source"] = existing_record.provider
            not_found_payload["preserved_retrieved_at"] = existing_eval.retrieved_at
        return not_found_payload

    async def _preload_verified_aliases_map(
        self,
        db: AsyncSession,
    ) -> Dict[str, List[Any]]:
        """Preload all verified non-qualification PartNumberAlias rows grouped by requested_mpn."""
        alias_res = await db.execute(
            select(PartNumberAlias).where(
                PartNumberAlias.verification_status == "VERIFIED",
                PartNumberAlias.variant_type != "QUALIFICATION_VARIANT",
            )
        )
        by_mpn: Dict[str, List[Any]] = {}
        for row in alias_res.scalars().all():
            req = (getattr(row, "requested_mpn", None) or "").strip()
            if req:
                by_mpn.setdefault(req, []).append(row)
        return by_mpn

    def _filter_verified_aliases_from_map(
        self,
        identity: ResolvedPartIdentity,
        aliases_by_mpn: Dict[str, List[Any]],
    ) -> List[Dict[str, str]]:
        candidate_mpns = {
            m.strip()
            for m in (identity.manufacturer_part_number, identity.original_part_number)
            if m and m.strip()
        }
        expected_mfr_keys = {
            self._canonical_mfr_key(m)
            for m in (identity.manufacturer_canonical, identity.manufacturer_raw)
            if m and m.strip()
        }
        verified: List[Dict[str, str]] = []
        for mpn_key in candidate_mpns:
            for row in aliases_by_mpn.get(mpn_key, []):
                req_mfr_key = self._canonical_mfr_key(getattr(row, "requested_manufacturer", None))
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

    async def _lookup_identity_from_preloaded(
        self,
        identity: ResolvedPartIdentity,
        *,
        pil_by_ipn: Dict[str, PartIdentityLifecycle],
        preloaded_mappings: Dict[str, PartNumberMapping],
        aliases_by_mpn: Dict[str, List[Any]],
        skip_live_lookup_reason: Optional[str] = None,
        force_refresh: bool = False,
        prefetched_live: Optional[Tuple[Optional[LifecycleData], bool, Optional[Exception], Optional[str]]] = None,
    ) -> dict:
        """Pure-memory + preloaded equivalent of lookup_identity avoiding N+1 SQLite queries."""
        allowed = self.identity_resolver.can_lookup_lifecycle(identity)
        if not allowed:
            return {
                "lookup_status": "BLOCKED",
                "reason": self._block_reason(identity),
                "lifecycle_data": None,
                "execution_type": "BLOCKED_BY_GATEKEEPER",
                "freshness_status": FreshnessStatus.UNKNOWN.value,
                "is_cached": False,
                "refresh_required": False,
            }

        cache_ttl_days = getattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)
        existing_record = pil_by_ipn.get(identity.original_part_number)
        if existing_record and not pil_matches_identity(existing_record, identity):
            existing_record = None
        existing_eval = evaluate_lifecycle_freshness(existing_record, ttl_days=cache_ttl_days)
        bypass_cache_for_refresh = bool(
            force_refresh and is_trusted_real_provider(self.provider.source_name)
        )

        if (
            not bypass_cache_for_refresh
            and is_verified_lifecycle_record(
                existing_record,
                require_match_type=True,
                ttl_days=cache_ttl_days,
            )
            and existing_eval.cache_eligible
        ):
            cached_data = self._build_cached_lifecycle_data(
                existing_record,
                freshness_status=existing_eval.freshness_status.value,
                refresh_required=existing_eval.refresh_required,
                retention_policy=existing_eval.retention_policy,
            )
            return {
                "lookup_status": "SUCCESS",
                "reason": None,
                "lifecycle_data": cached_data,
                "execution_type": "DATABASE_HIT",
                "provider_source": existing_record.provider,
                "freshness_status": existing_eval.freshness_status.value,
                "is_cached": True,
                "is_live_data": False,
                "refresh_required": existing_eval.refresh_required,
                "retention_policy": existing_eval.retention_policy,
                "retrieved_at": existing_eval.retrieved_at,
            }

        if existing_record is None or not is_trusted_real_provider(self.provider.source_name):
            mapping = preloaded_mappings.get(identity.original_part_number)
            if mapping and mapping.verification_status == "VERIFIED":
                if not is_trusted_real_provider(self.provider.source_name):
                    return {
                        "lookup_status": "NOT_AVAILABLE",
                        "reason": "Real verified lifecycle data is unavailable for this verified identity.",
                        "lifecycle_data": None,
                        "execution_type": "NOT_AVAILABLE_IN_DB",
                        "freshness_status": (
                            existing_eval.freshness_status.value
                            if existing_eval is not None
                            else FreshnessStatus.UNKNOWN.value
                        ),
                        "is_cached": False,
                        "refresh_required": True,
                    }

        has_permitted_stale_evidence = bool(
            existing_record is not None
            and existing_eval is not None
            and is_verified_lifecycle_record(
                existing_record,
                require_match_type=True,
                ttl_days=cache_ttl_days,
                allow_stale=True,
            )
            and existing_eval.freshness_status == FreshnessStatus.STALE
            and not existing_eval.retention_expired
        )

        if skip_live_lookup_reason and is_trusted_real_provider(self.provider.source_name):
            fail_payload: Dict[str, Any] = {
                "lookup_status": "FAILED",
                "reason": skip_live_lookup_reason,
                "lifecycle_data": None,
                "execution_type": "FAILED",
                "error_category": DigiKeyErrorCategory.QUOTA_EXHAUSTED.value,
                "freshness_status": (
                    existing_eval.freshness_status.value
                    if existing_eval is not None
                    else FreshnessStatus.UNKNOWN.value
                ),
                "refresh_required": True,
            }
            if has_permitted_stale_evidence and existing_record is not None and existing_eval is not None:
                fail_payload["stale_evidence_preserved"] = True
                fail_payload["preserved_source"] = existing_record.provider
                fail_payload["preserved_retrieved_at"] = existing_eval.retrieved_at
            return fail_payload

        verified_aliases = self._filter_verified_aliases_from_map(identity, aliases_by_mpn)
        primary_data = None
        coalesced = False
        primary_error: Optional[Exception] = None
        primary_error_category: Optional[str] = None

        if prefetched_live is not None:
            primary_data, coalesced, primary_error, primary_error_category = prefetched_live
        else:
            try:
                primary_data, coalesced = await self._call_provider_lookup_singleflight(
                    self.provider, identity, verified_aliases
                )
            except DigiKeyClientError as e:
                primary_error = e
                primary_error_category = e.category.value
            except Exception as e:
                primary_error = e
                primary_error_category = getattr(getattr(e, "category", None), "value", "provider_error")

        if primary_data:
            primary_data = primary_data.model_copy(
                update={
                    "freshness_status": FreshnessStatus.FRESH.value,
                    "is_cached": bool(coalesced),
                    "refresh_required": False,
                }
            )
            exec_type = "DATABASE_HIT" if coalesced else get_provider_execution_type(self.provider.source_name)
            return {
                "lookup_status": "SUCCESS",
                "reason": "Coalesced with active concurrent provider lookup (0 extra quota)." if coalesced else None,
                "lifecycle_data": primary_data,
                "execution_type": exec_type,
                "provider_source": primary_data.source,
                "freshness_status": FreshnessStatus.FRESH.value,
                "is_cached": bool(coalesced),
                "is_live_data": not coalesced,
                "refresh_required": False,
                "retrieved_at": ensure_utc_datetime(primary_data.retrieved_at),
            }

        if primary_error is not None:
            fail_payload = {
                "lookup_status": "FAILED",
                "reason": _sanitize_text(str(primary_error)),
                "lifecycle_data": None,
                "execution_type": "FAILED",
                "error_category": primary_error_category,
                "freshness_status": (
                    existing_eval.freshness_status.value
                    if existing_eval is not None
                    else FreshnessStatus.UNKNOWN.value
                ),
                "refresh_required": True,
            }
            if has_permitted_stale_evidence and existing_record is not None and existing_eval is not None:
                fail_payload["stale_evidence_preserved"] = True
                fail_payload["preserved_source"] = existing_record.provider
                fail_payload["preserved_retrieved_at"] = existing_eval.retrieved_at
            return fail_payload

        if self.secondary_provider:
            try:
                secondary_data, sec_coalesced = await self._call_provider_lookup_singleflight(
                    self.secondary_provider, identity, verified_aliases
                )
                if secondary_data:
                    secondary_data = secondary_data.model_copy(
                        update={
                            "freshness_status": FreshnessStatus.FRESH.value,
                            "is_cached": sec_coalesced,
                            "refresh_required": False,
                        }
                    )
                    return {
                        "lookup_status": "SUCCESS",
                        "reason": None,
                        "lifecycle_data": secondary_data,
                        "execution_type": "DATABASE_HIT" if sec_coalesced else "SECONDARY_PROVIDER",
                        "provider_source": secondary_data.source,
                        "freshness_status": FreshnessStatus.FRESH.value,
                        "is_cached": sec_coalesced,
                        "is_live_data": not sec_coalesced,
                        "refresh_required": False,
                        "retrieved_at": ensure_utc_datetime(secondary_data.retrieved_at),
                    }
            except Exception as e:
                return {
                    "lookup_status": "FAILED",
                    "reason": f"Secondary provider ({self.secondary_provider.source_name}) error: {_sanitize_text(str(e))}",
                    "lifecycle_data": None,
                    "execution_type": "FAILED",
                    "error_category": getattr(getattr(e, "category", None), "value", "provider_error"),
                    "freshness_status": (
                        existing_eval.freshness_status.value
                        if existing_eval is not None
                        else FreshnessStatus.UNKNOWN.value
                    ),
                    "refresh_required": True,
                }

        not_found_payload: Dict[str, Any] = {
            "lookup_status": "FAILED",
            "reason": "Provider returned no data.",
            "lifecycle_data": None,
            "execution_type": "FAILED",
            "error_category": "not_found",
            "freshness_status": (
                existing_eval.freshness_status.value
                if existing_eval is not None
                else FreshnessStatus.UNKNOWN.value
            ),
            "refresh_required": True,
        }
        if has_permitted_stale_evidence and existing_record is not None and existing_eval is not None:
            not_found_payload["stale_evidence_preserved"] = True
            not_found_payload["preserved_source"] = existing_record.provider
            not_found_payload["preserved_retrieved_at"] = existing_eval.retrieved_at
        return not_found_payload

    async def process_bom_lifecycle(
        self,
        bom_id: str,
        db: AsyncSession,
        *,
        force_refresh: bool = False,
        offset: int = 0,
        limit: Optional[int] = None,
        refresh_risk: Optional[bool] = None,
    ) -> dict:
        """
        Batch processing function to resolve and fetch lifecycle for all or a chunked slice
        of distinct items in a BOM.
        - Uses preloaded identity/lifecycle caches + bounded concurrent HTTP lookups (Semaphore(4))
          on real SQLAlchemy sessions to avoid O(N) SQLite queries and 60-minute request timeouts.
        - Prevents persistent DigiKey-derived DB writes (PartIdentityLifecycle & RiskAssessment)
          while DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False; returns transient results cleanly.
        """
        result = await db.execute(select(BOMItem).where(BOMItem.bom_id == bom_id))
        bom_items = result.scalars().all()

        seen = set()
        unique_items = []
        line_ids_by_ipn: Dict[str, List[str]] = {}
        for item in bom_items:
            if not item.original_part_number:
                continue
            ipn_clean = str(item.original_part_number).strip()
            if getattr(item, "id", None):
                line_ids_by_ipn.setdefault(ipn_clean, []).append(str(item.id))
            key = (ipn_clean, str(item.original_manufacturer or "").strip())
            if key not in seen:
                seen.add(key)
                unique_items.append(item)

        total_unique_parts = len(unique_items)
        safe_offset = max(0, int(offset or 0))
        if limit is not None:
            safe_limit = max(1, int(limit))
            chunk_items = unique_items[safe_offset : safe_offset + safe_limit]
        else:
            chunk_items = unique_items[safe_offset:]
        chunk_end = safe_offset + len(chunk_items)
        has_more = limit is not None and chunk_end < total_unique_parts
        next_offset = chunk_end if has_more else None
        should_refresh_risk = bool(refresh_risk) if refresh_risk is not None else (not has_more)

        database_hits = 0
        blocked_identities = 0
        mock_results = 0
        actual_provider_requests = 0
        actual_nexar_requests = 0
        actual_digikey_requests = 0
        failed_requests = 0
        not_available_count = 0
        details = []
        transient_data_by_ipn: Dict[str, LifecycleData] = {}

        cache_ttl_days = getattr(settings, "LIFECYCLE_CACHE_TTL_DAYS", None)
        persistent_digikey_allowed = bool(getattr(settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False))
        quota_exhausted_reason: Optional[str] = None
        client_rate_state = getattr(getattr(self.provider, "client", None), "rate_limit_state", None)
        if getattr(client_rate_state, "daily_quota_exhausted", False) is True:
            quota_exhausted_reason = (
                "DigiKey daily API quota exhausted (remaining requests = 0); skipping remaining outbound calls."
            )

        in_batch_results: Dict[str, dict] = {}
        digikey_writes_blocked = 0
        is_real_db = isinstance(db, AsyncSession) and not isinstance(db, NonCallableMock)

        if is_real_db and chunk_items:
            chunk_ipns = list({str(i.original_part_number).strip() for i in chunk_items if i.original_part_number})
            mappings_res = await db.execute(
                select(PartNumberMapping).options(selectinload(PartNumberMapping.manufacturer))
            )
            preloaded_mappings = {m.internal_part_number: m for m in mappings_res.scalars().all()}
            verified_mfr_map = await load_mfr_identity_candidates(db, verified_only=True)
            pil_by_ipn: Dict[str, PartIdentityLifecycle] = {}
            if chunk_ipns:
                pil_res = await db.execute(
                    select(PartIdentityLifecycle).where(PartIdentityLifecycle.internal_part_number.in_(chunk_ipns))
                )
                pil_by_ipn = {row.internal_part_number: row for row in pil_res.scalars().all()}
            aliases_by_mpn = await self._preload_verified_aliases_map(db)

            # Pass 1: Resolve identities & detect DB hits / blocked items sequentially in memory
            resolved_chunk: List[Tuple[BOMItem, str, str, ResolvedPartIdentity, Optional[dict]]] = []
            live_candidates: Dict[str, Tuple[ResolvedPartIdentity, List[Dict[str, str]]]] = {}
            seen_live_ipns = set()

            for item in chunk_items:
                ipn = str(item.original_part_number).strip()
                raw_mfr = str(item.original_manufacturer or "").strip()
                raw_desc = getattr(item, "original_description", None)
                if isinstance(self.identity_resolver, IdentityResolver):
                    identity = await IdentityResolver.resolve(
                        ipn,
                        raw_mfr,
                        db,
                        preloaded_mappings=preloaded_mappings,
                        preloaded_mfr_identities=verified_mfr_map,
                        raw_description=raw_desc,
                    )
                else:
                    identity = await self.identity_resolver.resolve(ipn, raw_mfr, db)

                pre_res = None
                if ipn not in seen_live_ipns:
                    if not self.identity_resolver.can_lookup_lifecycle(identity):
                        pre_res = await self._lookup_identity_from_preloaded(
                            identity,
                            pil_by_ipn=pil_by_ipn,
                            preloaded_mappings=preloaded_mappings,
                            aliases_by_mpn=aliases_by_mpn,
                            force_refresh=force_refresh,
                        )
                    else:
                        # Check preloaded DB hit or untrusted mock shortcut before scheduling network work
                        probe_res = await self._lookup_identity_from_preloaded(
                            identity,
                            pil_by_ipn=pil_by_ipn,
                            preloaded_mappings=preloaded_mappings,
                            aliases_by_mpn=aliases_by_mpn,
                            skip_live_lookup_reason="__NEED_LIVE__",
                            force_refresh=force_refresh,
                        )
                        if probe_res.get("reason") != "__NEED_LIVE__":
                            pre_res = probe_res
                        else:
                            seen_live_ipns.add(ipn)
                            if quota_exhausted_reason is None:
                                v_aliases = self._filter_verified_aliases_from_map(identity, aliases_by_mpn)
                                live_candidates[ipn] = (identity, v_aliases)
                resolved_chunk.append((item, ipn, raw_mfr, identity, pre_res))

            # Pass 2: Execute bounded concurrent HTTP lookups (Semaphore(4)) — zero DB access inside tasks!
            prefetched_live_map: Dict[str, Tuple[Optional[LifecycleData], bool, Optional[Exception], Optional[str]]] = {}
            if live_candidates and quota_exhausted_reason is None:
                sem = asyncio.Semaphore(4)

                async def _fetch_one(ipn_key: str, ident_obj: ResolvedPartIdentity, v_al: List[Dict[str, str]]):
                    if quota_exhausted_reason is not None or getattr(client_rate_state, "daily_quota_exhausted", False):
                        return ipn_key, (
                            None,
                            False,
                            DigiKeyClientError(
                                quota_exhausted_reason
                                or "DigiKey daily API quota exhausted (remaining requests = 0); skipping remaining outbound calls.",
                                category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                                status_code=429,
                            ),
                            DigiKeyErrorCategory.QUOTA_EXHAUSTED.value,
                        )
                    async with sem:
                        if getattr(client_rate_state, "daily_quota_exhausted", False):
                            return ipn_key, (
                                None,
                                False,
                                DigiKeyClientError(
                                    "DigiKey daily API quota exhausted (remaining requests = 0); skipping remaining outbound calls.",
                                    category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                                    status_code=429,
                                ),
                                DigiKeyErrorCategory.QUOTA_EXHAUSTED.value,
                            )
                        try:
                            pdata, coal = await self._call_provider_lookup_singleflight(
                                self.provider, ident_obj, v_al
                            )
                            return ipn_key, (pdata, coal, None, None)
                        except DigiKeyClientError as exc:
                            return ipn_key, (None, False, exc, exc.category.value)
                        except Exception as exc:
                            return ipn_key, (
                                None,
                                False,
                                exc,
                                getattr(getattr(exc, "category", None), "value", "provider_error"),
                            )

                live_results = await asyncio.gather(
                    *[_fetch_one(k, id_o, va) for k, (id_o, va) in live_candidates.items()]
                )
                for ipn_key, tup in live_results:
                    prefetched_live_map[ipn_key] = tup
                    if tup[3] == DigiKeyErrorCategory.QUOTA_EXHAUSTED.value and quota_exhausted_reason is None:
                        quota_exhausted_reason = str(tup[2])

            # Pass 3: Sequential result assembly & protected DB persistence
            for item, ipn, raw_mfr, identity, pre_res in resolved_chunk:
                if ipn in in_batch_results:
                    prior = in_batch_results[ipn]
                    lookup_result = dict(prior)
                    if prior["lookup_status"] == "SUCCESS" and is_live_provider_execution(prior.get("execution_type")):
                        lookup_result["execution_type"] = "DATABASE_HIT"
                        lookup_result["is_cached"] = True
                        lookup_result["is_live_data"] = False
                elif pre_res is not None:
                    lookup_result = pre_res
                    in_batch_results[ipn] = lookup_result
                else:
                    lookup_result = await self._lookup_identity_from_preloaded(
                        identity,
                        pil_by_ipn=pil_by_ipn,
                        preloaded_mappings=preloaded_mappings,
                        aliases_by_mpn=aliases_by_mpn,
                        skip_live_lookup_reason=quota_exhausted_reason if ipn not in prefetched_live_map else None,
                        force_refresh=force_refresh,
                        prefetched_live=prefetched_live_map.get(ipn),
                    )
                    in_batch_results[ipn] = lookup_result

                if (
                    quota_exhausted_reason is None
                    and lookup_result.get("error_category") == DigiKeyErrorCategory.QUOTA_EXHAUSTED.value
                ):
                    quota_exhausted_reason = lookup_result.get("reason") or (
                        "Provider daily API quota exhausted; halting further outbound calls."
                    )

                status = lookup_result["lookup_status"]
                reason = lookup_result.get("reason")
                data: Optional[LifecycleData] = lookup_result.get("lifecycle_data")
                exec_type = lookup_result.get("execution_type", "UNKNOWN")
                provider_source = lookup_result.get("provider_source") or (
                    data.source if data else self.provider.source_name
                )

                if data:
                    transient_data_by_ipn[ipn] = data

                if exec_type == "DATABASE_HIT":
                    database_hits += 1
                elif exec_type == "BLOCKED_BY_GATEKEEPER":
                    blocked_identities += 1
                elif exec_type == "MOCK_RESULT":
                    mock_results += 1
                elif is_live_provider_execution(exec_type):
                    actual_provider_requests += 1
                    if exec_type == "ACTUAL_DIGIKEY_REQUEST":
                        actual_digikey_requests += 1
                elif exec_type == "NOT_AVAILABLE_IN_DB":
                    not_available_count += 1
                    failed_requests += 1
                else:
                    failed_requests += 1

                retrieved_dt = ensure_utc_datetime(
                    data.retrieved_at if data else lookup_result.get("retrieved_at")
                )
                detail_entry: Dict[str, Any] = {
                    "part_number": ipn,
                    "manufacturer": raw_mfr,
                    "lookup_status": status,
                    "execution_type": exec_type,
                    "source": provider_source if status == "SUCCESS" else lookup_result.get("preserved_source"),
                    "reason": reason,
                    "freshness_status": lookup_result.get("freshness_status", FreshnessStatus.UNKNOWN.value),
                    "is_cached": bool(lookup_result.get("is_cached", exec_type == "DATABASE_HIT")),
                    "refresh_required": bool(lookup_result.get("refresh_required", status != "SUCCESS")),
                    "retrieved_at": retrieved_dt.isoformat() if retrieved_dt else None,
                }
                if lookup_result.get("error_category"):
                    detail_entry["error_category"] = lookup_result["error_category"]
                if lookup_result.get("stale_evidence_preserved"):
                    detail_entry["stale_evidence_preserved"] = True
                details.append(detail_entry)

                record = pil_by_ipn.get(ipn)
                existing_eval = evaluate_lifecycle_freshness(record, ttl_days=cache_ttl_days)
                existing_is_verified_real = is_verified_lifecycle_record(record, allow_stale=True)
                existing_is_fresh = existing_is_verified_real and existing_eval.cache_eligible
                existing_is_historical_nexar = (
                    record is not None and normalize_provider_name(record.provider) == "nexar"
                )
                incoming_source_norm = normalize_provider_name(data.source if data else self.provider.source_name)
                digikey_persistence_blocked = (
                    incoming_source_norm == "digikey" and not persistent_digikey_allowed
                )

                if digikey_persistence_blocked:
                    if data:
                        digikey_writes_blocked += 1
                    continue

                if data:
                    incoming_is_real = is_trusted_real_provider(data.source)
                    cross_provider_protected = (
                        (existing_is_fresh or existing_is_historical_nexar)
                        and record is not None
                        and normalize_provider_name(record.provider) != normalize_provider_name(data.source)
                    )
                    if (existing_is_verified_real and not incoming_is_real) or cross_provider_protected or (
                        existing_is_historical_nexar and exec_type == "DATABASE_HIT"
                    ):
                        # Safeguard: never mutate or dirty updated_at on preserved historical Nexar rows
                        continue

                if not record:
                    record = PartIdentityLifecycle(internal_part_number=ipn)
                    db.add(record)
                    pil_by_ipn[ipn] = record

                if data:
                    incoming_is_real = is_trusted_real_provider(data.source)
                    record.lookup_status = status
                    record.error_reason = reason
                    record.manufacturer = data.manufacturer
                    record.manufacturer_part_number = data.manufacturer_part_number
                    record.lifecycle_status = data.lifecycle_status
                    record.product_status = data.product_status
                    record.is_obsolete = data.is_obsolete
                    record.is_discontinued = data.is_discontinued
                    record.end_of_life_date = data.end_of_life_date
                    record.availability_status = data.availability_status
                    record.provider = data.source
                    record.retrieved_at = ensure_utc_datetime(data.retrieved_at) or datetime.now(timezone.utc)
                    if incoming_is_real:
                        record.verification_status = "VERIFIED"
                        record.match_type = data.match_type or "EXACT_MATCH"
                else:
                    if existing_is_verified_real and status in ("FAILED", "NOT_AVAILABLE"):
                        continue
                    record.lookup_status = status
                    record.error_reason = reason
                    if status == "NOT_AVAILABLE":
                        record.lifecycle_status = None
                        record.product_status = None
                        record.is_obsolete = None
                        record.is_discontinued = None
                        record.end_of_life_date = None
                        record.availability_status = None
                record.updated_at = datetime.utcnow()
        else:
            for item in chunk_items:
                ipn = str(item.original_part_number).strip()
                raw_mfr = str(item.original_manufacturer or "").strip()

                identity = await self.identity_resolver.resolve(ipn, raw_mfr, db)

                if ipn in in_batch_results:
                    prior = in_batch_results[ipn]
                    lookup_result = dict(prior)
                    if prior["lookup_status"] == "SUCCESS" and is_live_provider_execution(prior.get("execution_type")):
                        lookup_result["execution_type"] = "DATABASE_HIT"
                        lookup_result["is_cached"] = True
                        lookup_result["is_live_data"] = False
                else:
                    lookup_result = await self.lookup_identity(
                        identity,
                        db,
                        skip_live_lookup_reason=quota_exhausted_reason,
                        force_refresh=force_refresh,
                    )
                    in_batch_results[ipn] = lookup_result

                if (
                    quota_exhausted_reason is None
                    and lookup_result.get("error_category") == DigiKeyErrorCategory.QUOTA_EXHAUSTED.value
                ):
                    quota_exhausted_reason = lookup_result.get("reason") or (
                        "Provider daily API quota exhausted; halting further outbound calls."
                    )

                status = lookup_result["lookup_status"]
                reason = lookup_result.get("reason")
                data: Optional[LifecycleData] = lookup_result.get("lifecycle_data")
                exec_type = lookup_result.get("execution_type", "UNKNOWN")
                provider_source = lookup_result.get("provider_source") or (
                    data.source if data else self.provider.source_name
                )

                if data:
                    transient_data_by_ipn[ipn] = data

                if exec_type == "DATABASE_HIT":
                    database_hits += 1
                elif exec_type == "BLOCKED_BY_GATEKEEPER":
                    blocked_identities += 1
                elif exec_type == "MOCK_RESULT":
                    mock_results += 1
                elif is_live_provider_execution(exec_type):
                    actual_provider_requests += 1
                    if exec_type == "ACTUAL_DIGIKEY_REQUEST":
                        actual_digikey_requests += 1
                elif exec_type == "NOT_AVAILABLE_IN_DB":
                    not_available_count += 1
                    failed_requests += 1
                else:
                    failed_requests += 1

                retrieved_dt = ensure_utc_datetime(
                    data.retrieved_at if data else lookup_result.get("retrieved_at")
                )
                detail_entry: Dict[str, Any] = {
                    "part_number": ipn,
                    "manufacturer": raw_mfr,
                    "lookup_status": status,
                    "execution_type": exec_type,
                    "source": provider_source if status == "SUCCESS" else lookup_result.get("preserved_source"),
                    "reason": reason,
                    "freshness_status": lookup_result.get("freshness_status", FreshnessStatus.UNKNOWN.value),
                    "is_cached": bool(lookup_result.get("is_cached", exec_type == "DATABASE_HIT")),
                    "refresh_required": bool(lookup_result.get("refresh_required", status != "SUCCESS")),
                    "retrieved_at": retrieved_dt.isoformat() if retrieved_dt else None,
                }
                if lookup_result.get("error_category"):
                    detail_entry["error_category"] = lookup_result["error_category"]
                if lookup_result.get("stale_evidence_preserved"):
                    detail_entry["stale_evidence_preserved"] = True
                details.append(detail_entry)

                record_query = await db.execute(
                    select(PartIdentityLifecycle).where(
                        PartIdentityLifecycle.internal_part_number == ipn
                    )
                )
                record = record_query.scalars().first()

                existing_eval = evaluate_lifecycle_freshness(record, ttl_days=cache_ttl_days)
                existing_is_verified_real = is_verified_lifecycle_record(record, allow_stale=True)
                existing_is_fresh = existing_is_verified_real and existing_eval.cache_eligible
                existing_is_historical_nexar = (
                    record is not None and normalize_provider_name(record.provider) == "nexar"
                )

                incoming_source_norm = normalize_provider_name(data.source if data else self.provider.source_name)
                digikey_persistence_blocked = (
                    incoming_source_norm == "digikey" and not persistent_digikey_allowed
                )

                if digikey_persistence_blocked:
                    if data:
                        digikey_writes_blocked += 1
                    continue

                if not record:
                    record = PartIdentityLifecycle(internal_part_number=ipn)
                    db.add(record)

                if data:
                    incoming_is_real = is_trusted_real_provider(data.source)
                    cross_provider_protected = (
                        (existing_is_fresh or existing_is_historical_nexar)
                        and normalize_provider_name(record.provider) != normalize_provider_name(data.source)
                    )
                    if (existing_is_verified_real and not incoming_is_real) or cross_provider_protected:
                        pass
                    else:
                        record.lookup_status = status
                        record.error_reason = reason
                        record.manufacturer = data.manufacturer
                        record.manufacturer_part_number = data.manufacturer_part_number
                        record.lifecycle_status = data.lifecycle_status
                        record.product_status = data.product_status
                        record.is_obsolete = data.is_obsolete
                        record.is_discontinued = data.is_discontinued
                        record.end_of_life_date = data.end_of_life_date
                        record.availability_status = data.availability_status
                        record.provider = data.source
                        record.retrieved_at = ensure_utc_datetime(data.retrieved_at) or datetime.now(timezone.utc)
                        if incoming_is_real:
                            record.verification_status = "VERIFIED"
                            record.match_type = data.match_type or "EXACT_MATCH"
                else:
                    if existing_is_verified_real and status in ("FAILED", "NOT_AVAILABLE"):
                        pass
                    else:
                        record.lookup_status = status
                        record.error_reason = reason
                        if status == "NOT_AVAILABLE":
                            record.lifecycle_status = None
                            record.product_status = None
                            record.is_obsolete = None
                            record.is_discontinued = None
                            record.end_of_life_date = None
                            record.availability_status = None

                record.updated_at = datetime.utcnow()

        await db.commit()

        risk_assessments_refreshed = 0
        transient_risk_assessments: Dict[str, Any] = {}
        target_risk_items = bom_items if should_refresh_risk else []
        persisted_items = [
            item
            for item in target_risk_items
            if isinstance(getattr(item, "id", None), (str, int))
            and not isinstance(getattr(item, "id", None), bool)
            and getattr(item, "id", None)
        ]
        if persisted_items and is_real_db:
            from app.services.risk_engine import (
                calculate_bom_item_risk,
                calculate_transient_bom_item_risk,
            )

            for item in persisted_items:
                ipn_key = str(item.original_part_number or "").strip()
                t_data = transient_data_by_ipn.get(ipn_key)
                if (
                    t_data is not None
                    and normalize_provider_name(t_data.source) == "digikey"
                    and not persistent_digikey_allowed
                ):
                    transient_risk_assessments[str(item.id)] = await calculate_transient_bom_item_risk(
                        item,
                        db,
                        transient_lifecycle_data=t_data,
                    )
                    await calculate_bom_item_risk(item, db)
                else:
                    await calculate_bom_item_risk(item, db)
                risk_assessments_refreshed += 1

        def _iso_dt(val: Any) -> Optional[str]:
            if val is None:
                return None
            dt = ensure_utc_datetime(val) if isinstance(val, datetime) else None
            return dt.isoformat() if dt else str(val)

        return {
            "status": "success",
            "bom_id": bom_id,
            "provider": self.provider.source_name,
            "storage_mode": "CONFIRMED_PERSISTENT" if persistent_digikey_allowed else "TRANSIENT_ONLY_UNCONFIRMED",
            "persisted_to_database": persistent_digikey_allowed,
            "chunk_start": safe_offset,
            "chunk_end": chunk_end,
            "limit": limit,
            "total_unique_parts": total_unique_parts,
            "has_more": has_more,
            "next_offset": next_offset,
            "summary": {
                "total_items": len(bom_items),
                "unique_parts": len(chunk_items),
                "total_unique_parts": total_unique_parts,
                "database_hits": database_hits,
                "blocked_identities": blocked_identities,
                "mock_results": mock_results,
                "actual_provider_requests": actual_provider_requests,
                "actual_nexar_requests": actual_nexar_requests,
                "actual_digikey_requests": actual_digikey_requests,
                "failed_requests": failed_requests,
                "not_available": not_available_count,
                "risk_assessments_refreshed": risk_assessments_refreshed,
                "digikey_writes_blocked": digikey_writes_blocked,
            },
            "provider_telemetry": get_provider_metrics_and_quota(self.provider),
            "transient_risk_assessments": transient_risk_assessments,
            "transient_lifecycles": {
                k: {
                    "source": v.source,
                    "manufacturer": v.manufacturer,
                    "manufacturer_part_number": v.manufacturer_part_number,
                    "match_type": v.match_type,
                    "lifecycle_status": v.lifecycle_status,
                    "product_status": v.product_status,
                    "availability_status": v.availability_status,
                    "is_obsolete": v.is_obsolete,
                    "is_discontinued": v.is_discontinued,
                    "eol_date": _iso_dt(v.end_of_life_date),
                    "last_time_buy_date": _iso_dt(v.last_time_buy_date),
                    "last_ship_date": _iso_dt(v.last_ship_date),
                    "eol_announcement_date": _iso_dt(v.eol_announcement_date),
                    "discontinuation_date": _iso_dt(v.discontinuation_date),
                    "eol_evidence_available": bool(v.eol_evidence_available),
                    "rohs_status": v.rohs_status,
                    "datasheet_url": v.datasheet_url,
                    "product_url": v.product_url,
                    "retrieved_at": (ensure_utc_datetime(v.retrieved_at) or datetime.now(timezone.utc)).isoformat(),
                    "is_cached": bool(v.is_cached),
                    "freshness_status": v.freshness_status,
                    "bom_line_ids": line_ids_by_ipn.get(k, []),
                }
                for k, v in transient_data_by_ipn.items()
            },
            "details": details,
        }
