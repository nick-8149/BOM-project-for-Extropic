"""
Lifecycle package handling normalized retrieval of lifecycle and obsolescence data 
via a provider-independent interface. 
Enforces IdentityResolution gatekeeping constraints.
"""

from .provider import LifecycleProvider
from .models import FreshnessStatus, LifecycleData, MatchClassification, NormalizedLifecycle
from .mock_provider import MockLifecycleProvider
from .digikey_provider import DigiKeyLifecycleProvider
from .registry import (
    LifecycleProviderRegistry,
    provider_registry,
    UnknownProviderError,
    ProviderNotConfiguredError,
)
from .service import LifecycleService
from .trust_policy import (
    LIVE_PRODUCTION_PROVIDERS,
    HISTORICAL_TRUSTED_PROVIDERS,
    TRUSTED_REAL_PROVIDERS,
    ALLOWED_VERIFIED_MATCH_TYPES,
    normalize_provider_name,
    is_live_production_provider,
    is_trusted_real_provider,
    is_verified_lifecycle_record,
    get_provider_display_name,
    get_provider_execution_type,
    is_live_provider_execution,
    is_provider_configured,
)

__all__ = [
    "LifecycleProvider",
    "LifecycleData",
    "FreshnessStatus",
    "MatchClassification",
    "NormalizedLifecycle",
    "MockLifecycleProvider",
    "DigiKeyLifecycleProvider",
    "LifecycleProviderRegistry",
    "provider_registry",
    "UnknownProviderError",
    "ProviderNotConfiguredError",
    "LifecycleService",
    "LIVE_PRODUCTION_PROVIDERS",
    "HISTORICAL_TRUSTED_PROVIDERS",
    "TRUSTED_REAL_PROVIDERS",
    "ALLOWED_VERIFIED_MATCH_TYPES",
    "normalize_provider_name",
    "is_live_production_provider",
    "is_trusted_real_provider",
    "is_verified_lifecycle_record",
    "get_provider_display_name",
    "get_provider_execution_type",
    "is_live_provider_execution",
    "is_provider_configured",
]
