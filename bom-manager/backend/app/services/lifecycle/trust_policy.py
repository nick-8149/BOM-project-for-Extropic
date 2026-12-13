"""
Centralized trusted lifecycle provider policy.

Defines explicit trust allowlists, provider-aware verification/freshness checks,
provider execution-type mapping, configuration checks, and sanitized
process-local metric/quota inspection without duplicating trust rules
across services and API endpoints.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, FrozenSet, Optional
from pydantic import BaseModel

from app.config import settings
from .models import FreshnessStatus
from .outbound_guard import get_outbound_telemetry_summary
from .retention_policy import (
    FreshnessEvaluation,
    ensure_utc_datetime,
    evaluate_record_freshness,
    get_cache_policy_summary,
    get_category_policies_list,
)

# Configurable live production providers permitted for outbound lifecycle API calls.
LIVE_PRODUCTION_PROVIDERS: FrozenSet[str] = frozenset({"digikey"})
# Decommissioned live providers whose verified historical DB records remain trusted.
HISTORICAL_TRUSTED_PROVIDERS: FrozenSet[str] = frozenset({"nexar"})
# Combined set of verified real data sources trusted for DB-cache hits & risk scoring.
TRUSTED_REAL_PROVIDERS: FrozenSet[str] = LIVE_PRODUCTION_PROVIDERS | HISTORICAL_TRUSTED_PROVIDERS
UNTRUSTED_OR_SYNTHETIC_PROVIDERS: FrozenSet[str] = frozenset(
    {"mock", "seed/demo", "catalog_seed_unverified", "unknown", ""}
)
ALLOWED_VERIFIED_MATCH_TYPES: FrozenSet[str] = frozenset(
    {"EXACT_MATCH", "VERIFIED_ALIAS"}
)

_PROVIDER_DISPLAY_NAMES: Dict[str, str] = {
    "nexar": "Nexar",
    "digikey": "DigiKey",
    "mock": "Mock",
}


def normalize_provider_name(provider: Optional[str]) -> str:
    """Return canonical lowercase provider identifier (empty string if unset)."""
    return (provider or "").strip().lower()


def is_live_production_provider(provider: Optional[str]) -> bool:
    """Return True ONLY for active configurable live production providers."""
    return normalize_provider_name(provider) in LIVE_PRODUCTION_PROVIDERS


def is_trusted_real_provider(provider: Optional[str]) -> bool:
    """Return True ONLY for trusted real sources (active live + historical verified)."""
    return normalize_provider_name(provider) in TRUSTED_REAL_PROVIDERS


def get_provider_display_name(provider: Optional[str]) -> str:
    """Return human-readable label for a provider name."""
    norm = normalize_provider_name(provider)
    if norm in _PROVIDER_DISPLAY_NAMES:
        return _PROVIDER_DISPLAY_NAMES[norm]
    return norm.upper() if norm else "Unknown"


def evaluate_lifecycle_freshness(
    record: Optional[Any],
    *,
    ttl_days: Optional[int] = None,
    now: Optional[datetime] = None,
    app_settings: Any = settings,
) -> FreshnessEvaluation:
    """Evaluate provider-aware freshness and retention eligibility for a lifecycle row."""
    return evaluate_record_freshness(
        record,
        ttl_days=ttl_days,
        now=now,
        app_settings=app_settings,
        live_providers=LIVE_PRODUCTION_PROVIDERS,
        trusted_providers=TRUSTED_REAL_PROVIDERS,
    )


def is_record_fresh(
    record: Any,
    ttl_days: Optional[int] = None,
    now: Optional[datetime] = None,
    *,
    allow_stale: bool = False,
) -> bool:
    """
    Evaluate cache freshness of a PartIdentityLifecycle record using the
    provider-aware retention policy.

    - Requires FRESH (or STALE only when allow_stale=True)
    - Rejects EXPIRED records and timestamp-UNKNOWN live-provider records
    - Preserves historical Nexar behavior when ttl_days is None
    """
    evaluation = evaluate_lifecycle_freshness(record, ttl_days=ttl_days, now=now)
    if allow_stale:
        return evaluation.risk_evidence_usable
    return evaluation.cache_eligible


def is_verified_lifecycle_record(
    record: Optional[Any],
    *,
    require_match_type: bool = False,
    ttl_days: Optional[int] = None,
    now: Optional[datetime] = None,
    allow_stale: bool = False,
) -> bool:
    """
    Validate whether a persisted PartIdentityLifecycle row is from a trusted
    real provider, explicitly VERIFIED, successful, safe on match_type, and
    compliant with freshness/retention policy.
    """
    if record is None:
        return False

    if not is_trusted_real_provider(getattr(record, "provider", None)):
        return False

    if getattr(record, "lookup_status", None) != "SUCCESS":
        return False

    if getattr(record, "verification_status", None) != "VERIFIED":
        return False

    match_type = getattr(record, "match_type", None)
    if require_match_type:
        if match_type not in ALLOWED_VERIFIED_MATCH_TYPES:
            return False
    elif match_type is not None and match_type not in ALLOWED_VERIFIED_MATCH_TYPES:
        return False

    return is_record_fresh(record, ttl_days=ttl_days, now=now, allow_stale=allow_stale)


def get_provider_execution_type(provider_name: Optional[str]) -> str:
    """
    Map provider source_name to execution_type for diagnostics & API compatibility.
    Preserves ACTUAL_NEXAR_REQUEST for Nexar and emits ACTUAL_DIGIKEY_REQUEST for DigiKey.
    """
    norm = normalize_provider_name(provider_name)
    if norm == "nexar":
        return "ACTUAL_NEXAR_REQUEST"
    if norm == "digikey":
        return "ACTUAL_DIGIKEY_REQUEST"
    if norm in TRUSTED_REAL_PROVIDERS:
        return "ACTUAL_PROVIDER_REQUEST"
    return "MOCK_RESULT"


def is_live_provider_execution(execution_type: Optional[str]) -> bool:
    """Return True if execution_type represents an outbound live provider lookup."""
    return execution_type in {
        "ACTUAL_NEXAR_REQUEST",
        "ACTUAL_DIGIKEY_REQUEST",
        "ACTUAL_PROVIDER_REQUEST",
    }


def is_provider_configured(provider_name: Optional[str], app_settings: Any) -> bool:
    """Determine if required credentials are configured for a supported live provider."""
    norm = normalize_provider_name(provider_name)
    if norm == "digikey":
        return bool(
            getattr(app_settings, "DIGIKEY_CLIENT_ID", "")
            and getattr(app_settings, "DIGIKEY_CLIENT_SECRET", "")
        )
    if norm == "mock":
        return True
    return False


def get_provider_metrics_and_quota(provider: Optional[Any]) -> Dict[str, Any]:
    """
    Safely read process-local API counters and rate-limit state from an instantiated
    provider without performing I/O, fabricating quota values, or exposing secrets.
    """
    if provider is None:
        return {
            "counter_scope": "process_local",
            "metrics": None,
            "rate_limit": None,
            "outbound_guard": get_outbound_telemetry_summary(),
        }

    client = getattr(provider, "client", None)
    if client is None:
        return {
            "counter_scope": "process_local",
            "metrics": None,
            "rate_limit": None,
            "outbound_guard": get_outbound_telemetry_summary(),
        }

    metrics_obj = getattr(client, "metrics", None)
    rate_obj = getattr(client, "rate_limit_state", None)

    metrics_data = metrics_obj.model_dump() if isinstance(metrics_obj, BaseModel) else None
    rate_data = None
    if isinstance(rate_obj, BaseModel):
        raw_rate = rate_obj.model_dump()
        last_updated = raw_rate.get("last_updated_at")
        if isinstance(last_updated, datetime):
            raw_rate["last_updated_at"] = last_updated.isoformat()
        rate_data = raw_rate

    return {
        "counter_scope": "process_local",
        "metrics": metrics_data,
        "rate_limit": rate_data,
        "outbound_guard": get_outbound_telemetry_summary(),
    }


__all__ = [
    "LIVE_PRODUCTION_PROVIDERS",
    "HISTORICAL_TRUSTED_PROVIDERS",
    "TRUSTED_REAL_PROVIDERS",
    "UNTRUSTED_OR_SYNTHETIC_PROVIDERS",
    "ALLOWED_VERIFIED_MATCH_TYPES",
    "FreshnessStatus",
    "FreshnessEvaluation",
    "ensure_utc_datetime",
    "evaluate_lifecycle_freshness",
    "get_cache_policy_summary",
    "get_category_policies_list",
    "normalize_provider_name",
    "is_live_production_provider",
    "is_trusted_real_provider",
    "get_provider_display_name",
    "is_record_fresh",
    "is_verified_lifecycle_record",
    "get_provider_execution_type",
    "is_live_provider_execution",
    "is_provider_configured",
    "get_provider_metrics_and_quota",
]
