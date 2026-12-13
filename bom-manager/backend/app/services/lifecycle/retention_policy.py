"""
Provider-aware data retention and cache freshness policy.

Explicitly separates:
1. Legal retention limits (based on verified public DigiKey API User Agreement clauses
   and conservative handling while Developer Portal storage terms remain unconfirmed)
2. Application freshness thresholds (FRESH vs STALE vs EXPIRED vs UNKNOWN)
3. Distinct data category governance (lifecycle status, component identity, stock,
   pricing, datasheet metadata, technical specifications, historical Nexar records,
   and derived risk assessments).
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from app.config import settings
from .models import FreshnessStatus


class CacheCategory(str, Enum):
    LIFECYCLE_STATUS = "lifecycle_status"
    COMPONENT_IDENTITY = "component_identity"
    STOCK_AVAILABILITY = "stock_availability"
    PRICING = "pricing"
    DATASHEET_METADATA = "datasheet_metadata"
    TECHNICAL_SPECIFICATIONS = "technical_specifications"
    HISTORICAL_NEXAR = "historical_nexar"
    DERIVED_RISK_ASSESSMENT = "derived_risk_assessment"


class CategoryRetentionSpec(BaseModel):
    category: CacheCategory
    display_name: str
    legal_retention_mode: str
    persistent_storage_permitted: bool
    stored_in_phase8b: bool
    default_fresh_hours: Optional[int] = None
    default_max_retention_hours: Optional[int] = None
    notes: str


CACHE_CATEGORY_POLICIES: Dict[CacheCategory, CategoryRetentionSpec] = {
    CacheCategory.LIFECYCLE_STATUS: CategoryRetentionSpec(
        category=CacheCategory.LIFECYCLE_STATUS,
        display_name="Lifecycle Status",
        legal_retention_mode="transient_only_unconfirmed",
        persistent_storage_permitted=False,
        stored_in_phase8b=False,
        default_fresh_hours=0,
        default_max_retention_hours=0,
        notes=(
            "DigiKey API User Agreement prohibits building or updating an independent "
            "database; server-side 24h KeywordSearch caching does not grant local "
            "persistence. Must remain transient while DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False."
        ),
    ),
    CacheCategory.COMPONENT_IDENTITY: CategoryRetentionSpec(
        category=CacheCategory.COMPONENT_IDENTITY,
        display_name="Component Identity & Verified Aliases",
        legal_retention_mode="customer_master_data",
        persistent_storage_permitted=True,
        stored_in_phase8b=True,
        default_fresh_hours=None,
        default_max_retention_hours=None,
        notes="Customer-authored IPN-to-MPN mappings and verified human engineering aliases.",
    ),
    CacheCategory.STOCK_AVAILABILITY: CategoryRetentionSpec(
        category=CacheCategory.STOCK_AVAILABILITY,
        display_name="Stock Availability",
        legal_retention_mode="transient_only",
        persistent_storage_permitted=False,
        stored_in_phase8b=False,
        default_fresh_hours=0,
        default_max_retention_hours=0,
        notes="Real-time distributor inventory requires live ProductDetails; not cached persistently in Phase 8B.",
    ),
    CacheCategory.PRICING: CategoryRetentionSpec(
        category=CacheCategory.PRICING,
        display_name="Pricing",
        legal_retention_mode="transient_only",
        persistent_storage_permitted=False,
        stored_in_phase8b=False,
        default_fresh_hours=0,
        default_max_retention_hours=0,
        notes="Real-time pricing changes frequently and is not stored persistently in Phase 8B.",
    ),
    CacheCategory.DATASHEET_METADATA: CategoryRetentionSpec(
        category=CacheCategory.DATASHEET_METADATA,
        display_name="Datasheet & Product URL Metadata",
        legal_retention_mode="unconfirmed_portal_agreement",
        persistent_storage_permitted=False,
        stored_in_phase8b=False,
        default_fresh_hours=0,
        default_max_retention_hours=0,
        notes="External DigiKey URLs/datasheets are deferred outside Phase 8B persistent DB columns.",
    ),
    CacheCategory.TECHNICAL_SPECIFICATIONS: CategoryRetentionSpec(
        category=CacheCategory.TECHNICAL_SPECIFICATIONS,
        display_name="Technical Specifications",
        legal_retention_mode="prohibited_catalog_mirroring",
        persistent_storage_permitted=False,
        stored_in_phase8b=False,
        default_fresh_hours=0,
        default_max_retention_hours=0,
        notes="Prohibited from bulk mirroring or updating an independent component database.",
    ),
    CacheCategory.HISTORICAL_NEXAR: CategoryRetentionSpec(
        category=CacheCategory.HISTORICAL_NEXAR,
        display_name="Historical Verified Nexar Records",
        legal_retention_mode="historical_preserved",
        persistent_storage_permitted=True,
        stored_in_phase8b=True,
        default_fresh_hours=None,
        default_max_retention_hours=None,
        notes="21 pre-existing Nexar records retained as historical attribution (always labeled Nexar).",
    ),
    CacheCategory.DERIVED_RISK_ASSESSMENT: CategoryRetentionSpec(
        category=CacheCategory.DERIVED_RISK_ASSESSMENT,
        display_name="Derived BOM Risk Assessments",
        legal_retention_mode="internal_engineering_analysis",
        persistent_storage_permitted=True,
        stored_in_phase8b=True,
        default_fresh_hours=None,
        default_max_retention_hours=None,
        notes="Application-computed risk scores recalculated cleanly when lifecycle evidence expires.",
    ),
}


class FreshnessEvaluation(BaseModel):
    freshness_status: FreshnessStatus
    refresh_required: bool
    retention_expired: bool
    cache_eligible: bool
    risk_evidence_usable: bool
    age_hours: Optional[float] = None
    retrieved_at: Optional[datetime] = None
    retention_policy: str
    reason: str


def ensure_utc_datetime(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize naive datetimes (stored as UTC via datetime.utcnow) into timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _norm_provider(provider: Optional[str]) -> str:
    return (provider or "").strip().lower()


def get_cache_policy_summary(app_settings: Any = settings) -> Dict[str, Any]:
    """Return non-secret summary of active DigiKey & historical Nexar cache policies."""
    confirmed = bool(getattr(app_settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False))
    fresh_hours = max(0, int(getattr(app_settings, "DIGIKEY_CACHE_FRESH_HOURS", 12) or 0))
    max_hours = max(0, int(getattr(app_settings, "DIGIKEY_CACHE_MAX_AGE_HOURS", 24) or 0))
    configured_ttl = getattr(app_settings, "LIFECYCLE_CACHE_TTL_DAYS", None)
    nexar_stale_days = getattr(app_settings, "HISTORICAL_NEXAR_STALE_DAYS", None)

    return {
        "persistent_storage_confirmed": confirmed,
        "retention_compliance_status": (
            "CONFIRMED_PORTAL_TERMS" if confirmed else "TRANSIENT_ONLY_UNCONFIRMED"
        ),
        "indefinite_caching_enabled": False if not confirmed else (configured_ttl is None and max_hours <= 0),
        "fresh_hours": fresh_hours if confirmed else 0,
        "max_retention_hours": max_hours if confirmed else 0,
        "configured_ttl_days": configured_ttl,
        "historical_nexar_preserved": True,
        "historical_nexar_stale_days": nexar_stale_days,
        "requires_portal_agreement_review": not confirmed,
    }


def get_category_policies_list() -> List[Dict[str, Any]]:
    """Return serializable list of category retention specifications."""
    return [spec.model_dump() for spec in CACHE_CATEGORY_POLICIES.values()]


def evaluate_record_freshness(
    record: Optional[Any],
    *,
    ttl_days: Optional[int] = None,
    now: Optional[datetime] = None,
    app_settings: Any = settings,
    live_providers: frozenset[str] = frozenset({"digikey"}),
    trusted_providers: frozenset[str] = frozenset({"digikey", "nexar"}),
) -> FreshnessEvaluation:
    """
    Evaluate provider-aware freshness and legal retention eligibility of a
    PartIdentityLifecycle record using consistent UTC timestamps.
    """
    if record is None:
        return FreshnessEvaluation(
            freshness_status=FreshnessStatus.UNKNOWN,
            refresh_required=True,
            retention_expired=False,
            cache_eligible=False,
            risk_evidence_usable=False,
            age_hours=None,
            retrieved_at=None,
            retention_policy="UNTRUSTED",
            reason="No cached lifecycle record exists.",
        )

    provider_norm = _norm_provider(getattr(record, "provider", None))
    lookup_status = getattr(record, "lookup_status", None)
    verification_status = getattr(record, "verification_status", None)
    retrieved_at_utc = ensure_utc_datetime(getattr(record, "retrieved_at", None))
    now_utc = ensure_utc_datetime(now) or datetime.now(timezone.utc)

    if provider_norm not in trusted_providers or lookup_status != "SUCCESS" or verification_status != "VERIFIED":
        return FreshnessEvaluation(
            freshness_status=FreshnessStatus.UNKNOWN,
            refresh_required=True,
            retention_expired=False,
            cache_eligible=False,
            risk_evidence_usable=False,
            age_hours=None,
            retrieved_at=retrieved_at_utc,
            retention_policy="UNTRUSTED",
            reason="Record is missing verified trusted real-provider status.",
        )

    age_hours: Optional[float] = None
    if retrieved_at_utc is not None:
        age_hours = max(0.0, (now_utc - retrieved_at_utc).total_seconds() / 3600.0)

    # 1. Historical decommissioned provider records (Nexar)
    if provider_norm not in live_providers:
        if ttl_days is not None and ttl_days > 0:
            if retrieved_at_utc is None:
                return FreshnessEvaluation(
                    freshness_status=FreshnessStatus.UNKNOWN,
                    refresh_required=True,
                    retention_expired=True,
                    cache_eligible=False,
                    risk_evidence_usable=False,
                    age_hours=None,
                    retrieved_at=None,
                    retention_policy="HISTORICAL_PRESERVED",
                    reason="Historical record lacks retrieval timestamp under explicit TTL policy.",
                )
            max_hours = ttl_days * 24.0
            if age_hours > max_hours:
                return FreshnessEvaluation(
                    freshness_status=FreshnessStatus.EXPIRED,
                    refresh_required=True,
                    retention_expired=True,
                    cache_eligible=False,
                    risk_evidence_usable=False,
                    age_hours=round(age_hours, 2),
                    retrieved_at=retrieved_at_utc,
                    retention_policy="HISTORICAL_PRESERVED",
                    reason=f"Historical record exceeded explicit {ttl_days}-day refresh TTL.",
                )
            return FreshnessEvaluation(
                freshness_status=FreshnessStatus.HISTORICAL,
                refresh_required=True,
                retention_expired=False,
                cache_eligible=True,
                risk_evidence_usable=True,
                age_hours=round(age_hours, 2),
                retrieved_at=retrieved_at_utc,
                retention_policy="HISTORICAL_PRESERVED",
                reason="Historical Nexar record — not recently verified; within explicit TTL window.",
            )

        if retrieved_at_utc is None:
            return FreshnessEvaluation(
                freshness_status=FreshnessStatus.HISTORICAL,
                refresh_required=True,
                retention_expired=False,
                cache_eligible=True,
                risk_evidence_usable=True,
                age_hours=None,
                retrieved_at=None,
                retention_policy="HISTORICAL_PRESERVED",
                reason="Historical Nexar record — not recently verified (timestamp unavailable).",
            )
        return FreshnessEvaluation(
            freshness_status=FreshnessStatus.HISTORICAL,
            refresh_required=True,
            retention_expired=False,
            cache_eligible=True,
            risk_evidence_usable=True,
            age_hours=round(age_hours, 2),
            retrieved_at=retrieved_at_utc,
            retention_policy="HISTORICAL_PRESERVED",
            reason="Historical Nexar record — preserved provenance, not recently verified.",
        )

    # 2. Live production provider (DigiKey) — strictly non-persistent while unconfirmed
    confirmed = bool(getattr(app_settings, "DIGIKEY_PERSISTENT_STORAGE_CONFIRMED", False))
    if not confirmed:
        return FreshnessEvaluation(
            freshness_status=FreshnessStatus.EXPIRED if retrieved_at_utc is not None else FreshnessStatus.UNKNOWN,
            refresh_required=True,
            retention_expired=True,
            cache_eligible=False,
            risk_evidence_usable=False,
            age_hours=round(age_hours, 2) if age_hours is not None else None,
            retrieved_at=retrieved_at_utc,
            retention_policy="TRANSIENT_ONLY_UNCONFIRMED",
            reason=(
                "DigiKey persistent storage is unconfirmed; persisted records cannot be treated "
                "as usable local cache (server-side 24h cache does not authorize local storage)."
            ),
        )

    fresh_cfg = max(0, int(getattr(app_settings, "DIGIKEY_CACHE_FRESH_HOURS", 12) or 0))
    max_ret_cfg = max(0, int(getattr(app_settings, "DIGIKEY_CACHE_MAX_AGE_HOURS", 24) or 0))

    if ttl_days is not None and ttl_days > 0:
        ttl_hours = float(ttl_days) * 24.0
        max_hours = ttl_hours
        fresh_hours = min(float(fresh_cfg), max_hours) if fresh_cfg > 0 else max_hours
        ret_policy = "CONFIRMED_TTL"
    else:
        if max_ret_cfg <= 0:
            # Confirmed persistent storage with no hard upper age limit configured
            return FreshnessEvaluation(
                freshness_status=(
                    FreshnessStatus.UNKNOWN if retrieved_at_utc is None
                    else (
                        FreshnessStatus.STALE
                        if (fresh_cfg > 0 and age_hours is not None and age_hours > fresh_cfg)
                        else FreshnessStatus.FRESH
                    )
                ),
                refresh_required=(
                    retrieved_at_utc is None
                    or (fresh_cfg > 0 and age_hours is not None and age_hours > fresh_cfg)
                ),
                retention_expired=False,
                cache_eligible=(
                    retrieved_at_utc is not None
                    and not (fresh_cfg > 0 and age_hours is not None and age_hours > fresh_cfg)
                ),
                risk_evidence_usable=(retrieved_at_utc is not None),
                age_hours=round(age_hours, 2) if age_hours is not None else None,
                retrieved_at=retrieved_at_utc,
                retention_policy="CONFIRMED_TTL",
                reason="Evaluated against confirmed DigiKey application freshness threshold.",
            )
        max_hours = float(max_ret_cfg)
        fresh_hours = min(float(fresh_cfg), max_hours)
        ret_policy = "CONFIRMED_TTL"

    if retrieved_at_utc is None:
        return FreshnessEvaluation(
            freshness_status=FreshnessStatus.UNKNOWN,
            refresh_required=True,
            retention_expired=True,
            cache_eligible=False,
            risk_evidence_usable=False,
            age_hours=None,
            retrieved_at=None,
            retention_policy=ret_policy,
            reason="Missing retrieval timestamp; live verification required.",
        )

    assert age_hours is not None
    if max_hours <= 0 or age_hours > max_hours:
        return FreshnessEvaluation(
            freshness_status=FreshnessStatus.EXPIRED,
            refresh_required=True,
            retention_expired=True,
            cache_eligible=False,
            risk_evidence_usable=False,
            age_hours=round(age_hours, 2),
            retrieved_at=retrieved_at_utc,
            retention_policy=ret_policy,
            reason=(
                f"Cached DigiKey record expired ({round(age_hours, 1)}h old > {int(max_hours)}h "
                f"{'operational cap' if not confirmed else 'TTL'}); refresh required."
            ),
        )

    if fresh_hours <= 0 or age_hours > fresh_hours:
        return FreshnessEvaluation(
            freshness_status=FreshnessStatus.STALE,
            refresh_required=True,
            retention_expired=False,
            cache_eligible=False,
            risk_evidence_usable=True,
            age_hours=round(age_hours, 2),
            retrieved_at=retrieved_at_utc,
            retention_policy=ret_policy,
            reason=(
                f"Cached DigiKey record is stale ({round(age_hours, 1)}h old > {int(fresh_hours)}h "
                "freshness threshold); refresh required."
            ),
        )

    return FreshnessEvaluation(
        freshness_status=FreshnessStatus.FRESH,
        refresh_required=False,
        retention_expired=False,
        cache_eligible=True,
        risk_evidence_usable=True,
        age_hours=round(age_hours, 2),
        retrieved_at=retrieved_at_utc,
        retention_policy=ret_policy,
        reason=f"Cached DigiKey record is fresh ({round(age_hours, 1)}h old <= {int(fresh_hours)}h).",
    )
