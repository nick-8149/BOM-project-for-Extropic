"""
DigiKey Product Information V4 API client.

Implements OAuth2 client_credentials token management, keyword search,
optional explicit product details lookup, conservative lifecycle normalization,
strict MPN + manufacturer matching, rate-limit tracking, and sanitized
error/logging handling.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, Field

from app.config import settings
from app.services.identity.manufacturer_canonicalizer import ManufacturerCanonicalizer
from .models import (
    MatchClassification,
    NormalizedLifecycle,
    PcnLookupResult,
    PcnNotificationCategory,
    ProviderChangeNotification,
)
from .outbound_guard import (
    FailClosedOfflineTransport,
    OutboundNetworkBlockedError,
    is_external_blocking_enabled,
    record_outbound_attempted,
    record_outbound_blocked,
    record_outbound_transmitted,
)

logger = logging.getLogger(__name__)

DIGIKEY_TOKEN_URL = "https://api.digikey.com/v1/oauth2/token"
DIGIKEY_KEYWORD_SEARCH_URL = "https://api.digikey.com/products/v4/search/keyword"
DIGIKEY_PRODUCT_DETAILS_URL_TEMPLATE = (
    "https://api.digikey.com/products/v4/search/{product_number}/productdetails"
)
DIGIKEY_PCN_URL_TEMPLATE = (
    "https://api.digikey.com/products/v4/search/{product_number}/productchangenotifications"
)

_TOKEN_EXPIRY_BUFFER_SECONDS = 60.0
_DEFAULT_TIMEOUT_SECONDS = 15.0
_DEFAULT_MAX_CONCURRENT_REQUESTS = 4
_DEFAULT_MAX_TRANSIENT_RETRIES = 1
_DEFAULT_RETRY_BACKOFF_SECONDS = 0.25


class DigiKeyErrorCategory(str, Enum):
    CONFIGURATION = "configuration"
    AUTHENTICATION = "authentication"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXHAUSTED = "quota_exhausted"
    CLIENT_ERROR = "client_error"
    SERVER_ERROR = "server_error"
    TIMEOUT = "timeout"
    NETWORK = "network"
    INVALID_RESPONSE = "invalid_response"


def _sanitize_text(text: str, *sensitive_values: Optional[str]) -> str:
    """Scrub secrets, tokens, and authorization strings from error/log text."""
    sanitized = str(text or "")
    for secret in sensitive_values:
        if secret and len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    sanitized = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._\-+/=]+", r"\1[REDACTED]", sanitized)
    sanitized = re.sub(
        r"(?i)(client_secret|access_token|refresh_token|authorization)=([^&\s\"']+)",
        r"\1=[REDACTED]",
        sanitized,
    )
    sanitized = re.sub(
        r'(?i)"(client_secret|access_token|refresh_token)"\s*:\s*"[^"]*"',
        r'"\1":"[REDACTED]"',
        sanitized,
    )
    return sanitized


class DigiKeyClientError(Exception):
    """Typed, secret-safe exception raised by DigiKeyClient."""

    def __init__(
        self,
        message: str,
        category: DigiKeyErrorCategory = DigiKeyErrorCategory.CLIENT_ERROR,
        status_code: Optional[int] = None,
        retry_after: Optional[int] = None,
        sensitive_values: Iterable[Optional[str]] = (),
    ):
        self.category = category
        self.status_code = status_code
        self.retry_after = retry_after
        self.message = _sanitize_text(message, *sensitive_values)
        super().__init__(self.message)


class DigiKeyPricingTier(BaseModel):
    break_quantity: Optional[int] = None
    unit_price: Optional[float] = None
    total_price: Optional[float] = None


class DigiKeyProductVariation(BaseModel):
    digikey_product_number: Optional[str] = None
    package_type: Optional[str] = None
    package_type_id: Optional[int] = None
    quantity_available_for_package_type: Optional[int] = None
    minimum_order_quantity: Optional[int] = None
    order_increment: Optional[int] = None
    standard_package: Optional[int] = None
    digireel_fee: Optional[float] = None
    standard_pricing: List[DigiKeyPricingTier] = Field(default_factory=list)


class DigiKeyParameter(BaseModel):
    parameter_id: Optional[int] = None
    parameter_text: Optional[str] = None
    parameter_type: Optional[str] = None
    value_id: Optional[str] = None
    value_text: Optional[str] = None


class DigiKeyRateLimitState(BaseModel):
    daily_limit: Optional[int] = None
    daily_remaining: Optional[int] = None
    burst_limit: Optional[int] = None
    burst_remaining: Optional[int] = None
    retry_after_seconds: Optional[int] = None
    daily_quota_exhausted: bool = False
    last_updated_at: Optional[datetime] = None


class DigiKeyRequestMetrics(BaseModel):
    auth_requests: int = 0
    product_requests: int = 0
    keyword_search_requests: int = 0
    product_details_requests: int = 0
    pcn_requests: int = 0
    attempted_requests: int = 0
    blocked_requests: int = 0
    transmitted_requests: int = 0
    retries_attempted: int = 0
    rate_limit_hits: int = 0
    auth_failures: int = 0


class DigiKeyProductData(BaseModel):
    matched_mpn: Optional[str] = None
    manufacturer: Optional[str] = None
    manufacturer_id: Optional[int] = None
    canonical_manufacturer: Optional[str] = None
    digikey_product_number: Optional[str] = None
    product_description: Optional[str] = None
    detailed_description: Optional[str] = None
    raw_product_status: Optional[str] = None
    raw_product_status_id: Optional[int] = None
    end_of_life_flag: Optional[bool] = None
    discontinued_flag: Optional[bool] = None
    ncnr: Optional[bool] = None
    backorder_not_allowed: Optional[bool] = None
    normalized_lifecycle: NormalizedLifecycle = NormalizedLifecycle.UNKNOWN
    lifecycle_conflict_detected: bool = False
    eol_date: Optional[datetime] = None
    last_time_buy_date: Optional[datetime] = None
    last_ship_date: Optional[datetime] = None
    eol_announcement_date: Optional[datetime] = None
    discontinuation_date: Optional[datetime] = None
    eol_evidence_available: bool = False
    stock_quantity: Optional[int] = None
    normally_stocking: Optional[bool] = None
    manufacturer_public_quantity: Optional[int] = None
    unit_price: Optional[float] = None
    currency: Optional[str] = None
    locale_site: Optional[str] = None
    locale_language: Optional[str] = None
    datasheet_url: Optional[str] = None
    product_url: Optional[str] = None
    rohs_status: Optional[str] = None
    moisture_sensitivity_level: Optional[str] = None
    export_control_class_number: Optional[str] = None
    htsus_code: Optional[str] = None
    variations: List[DigiKeyProductVariation] = Field(default_factory=list)
    parameters: List[DigiKeyParameter] = Field(default_factory=list)
    match_classification: MatchClassification = MatchClassification.NO_MATCH
    match_reason: str = ""
    response_source_endpoint: str = "keyword_search"
    is_guaranteed_realtime_inventory: bool = False
    source: str = "digikey"
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def sanitize_external_url(raw_url: Optional[str]) -> Optional[str]:
    """
    Validate external DatasheetUrl / ProductUrl strictly.
    Accepts only HTTP/HTTPS URLs with valid network location and rejects
    javascript:, data:, file:, malformed URLs, or control characters.
    """
    if not raw_url or not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned or any(ord(ch) < 32 for ch in cleaned):
        return None
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    if not parsed.netloc or "." not in parsed.netloc and "localhost" not in parsed.netloc.lower():
        return None
    return cleaned


def _normalize_mpn(mpn: str) -> str:
    """Normalize MPN for strict alphanumeric comparison without altering suffixes."""
    return re.sub(r"[^A-Z0-9]", "", (mpn or "").strip().upper())


_CORP_SUFFIX_RE = re.compile(
    r"\b(?:inc|incorporated|corp|corporation|ltd|limited|llc|gmbh|ag|nv|bv|sa|co|company|lp)\.?\b"
)
_EXACT_MFR_ABBREVIATIONS = {
    "ti": "texas instruments",
}


def _canonicalize_manufacturer(name: Optional[str]) -> Tuple[str, Optional[str]]:
    """
    Canonicalize manufacturer name using ManufacturerCanonicalizer first,
    then normalize punctuation and conservative corporate suffixes.
    Returns (comparison_key, canonical_name_if_confirmed_alias).
    """
    cleaned = (name or "").strip()
    if not cleaned:
        return "", None

    result = ManufacturerCanonicalizer.canonicalize(cleaned)
    canonical = getattr(result, "canonical_name", None)
    mapping_status = getattr(result, "mapping_status", None)
    text_for_key = canonical.strip() if canonical else cleaned

    pre_suffix = re.sub(r"[^a-z0-9]+", " ", text_for_key.lower()).strip()
    pre_suffix = re.sub(r"\s+", " ", pre_suffix)
    stripped = _CORP_SUFFIX_RE.sub("", pre_suffix).strip()
    stripped = re.sub(r"\s+", " ", stripped)
    # Guard: never allow corporate-suffix removal to reduce a name to an empty key
    normalized = stripped if stripped else pre_suffix
    normalized = _EXACT_MFR_ABBREVIATIONS.get(normalized, normalized)

    confirmed_canonical = canonical.strip() if (canonical and mapping_status == "CONFIRMED_ALIAS") else None
    return normalized, confirmed_canonical


def _manufacturers_match(target_manufacturer: Optional[str], candidate_manufacturer: Optional[str]) -> bool:
    """Verify manufacturer equivalence conservatively via canonicalizer + corporate suffix cleanup."""
    if not target_manufacturer or not target_manufacturer.strip():
        return True
    if not candidate_manufacturer or not candidate_manufacturer.strip():
        return False

    target_key, target_canonical = _canonicalize_manufacturer(target_manufacturer)
    cand_key, cand_canonical = _canonicalize_manufacturer(candidate_manufacturer)
    if not target_key or not cand_key:
        return False
    if target_canonical and cand_canonical:
        return target_canonical.lower() == cand_canonical.lower()
    return target_key == cand_key


def normalize_digikey_lifecycle(
    raw_status: Optional[str],
    end_of_life: Optional[bool],
    discontinued: Optional[bool],
    raw_status_id: Optional[int] = None,
) -> Tuple[NormalizedLifecycle, bool]:
    """
    Conservatively normalize DigiKey product lifecycle fields.

    Returns (NormalizedLifecycle, conflict_detected).
    - Zero stock and missing stock never imply obsolescence.
    - 'Discontinued at Digi-Key' is distributor stocking state, not OEM EOL/Obsolete.
    - 'Preliminary' indicates pre-release catalog status -> UNKNOWN.
    - Contradictions (e.g., Active + EndOfLife=True or Discontinued=True, or Obsolete
      with explicit EndOfLife=False and Discontinued=False) yield UNKNOWN cleanly.
    """
    status_norm = (raw_status or "").strip().lower()
    eol_true = end_of_life is True
    disc_true = discontinued is True

    if status_norm == "active":
        if eol_true or disc_true:
            return NormalizedLifecycle.UNKNOWN, True
        return NormalizedLifecycle.ACTIVE, False

    if status_norm in {"not for new designs", "not recommended for new designs", "nrnd"}:
        if eol_true:
            return NormalizedLifecycle.EOL, False
        return NormalizedLifecycle.NRND, False

    if status_norm in {"end of life", "eol", "last time buy", "ltb"}:
        return NormalizedLifecycle.EOL, False

    if status_norm == "obsolete":
        if end_of_life is False and discontinued is False:
            return NormalizedLifecycle.UNKNOWN, True
        return NormalizedLifecycle.OBSOLETE, False

    if "discontinued at digi-key" in status_norm or "discontinued at digikey" in status_norm or status_norm == "discontinued":
        if eol_true:
            return NormalizedLifecycle.EOL, False
        return NormalizedLifecycle.UNKNOWN, False

    if status_norm == "preliminary":
        return NormalizedLifecycle.UNKNOWN, False

    if eol_true and not status_norm:
        return NormalizedLifecycle.EOL, False

    return NormalizedLifecycle.UNKNOWN, False


def _parse_digikey_datetime(raw_value: Any) -> Optional[datetime]:
    """
    Parse documented DigiKey ISO-8601 date/datetime strings conservatively.
    Returns None for missing, malformed, or DigiKey sentinel dates (e.g. 0001-01-01).
    """
    if not raw_value or not isinstance(raw_value, str):
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    normalized_iso = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        parsed = datetime.fromisoformat(normalized_iso)
    except ValueError:
        return None
    if parsed.year < 1990 or parsed.year > 2100:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _normalize_pcn_category(raw_type: Optional[str]) -> PcnNotificationCategory:
    """Normalize DigiKey PCN type descriptions conservatively without inventing categories."""
    txt = (raw_type or "").strip().lower()
    if not txt:
        return PcnNotificationCategory.OTHER
    if "discontinu" in txt or "eol" in txt or "end of life" in txt or "obsolesc" in txt:
        return PcnNotificationCategory.PRODUCT_DISCONTINUATION
    if "packaging" in txt or "pack" in txt or "label" in txt:
        return PcnNotificationCategory.PACKAGING_CHANGE
    if "datasheet" in txt or "specification" in txt:
        return PcnNotificationCategory.DATASHEET_CHANGE
    if "location" in txt or "site" in txt or "facility" in txt or "fab" in txt:
        return PcnNotificationCategory.MANUFACTURING_LOCATION_CHANGE
    if "material" in txt or "rohs" in txt:
        return PcnNotificationCategory.MATERIAL_CHANGE
    if "process" in txt or "manufactur" in txt:
        return PcnNotificationCategory.MANUFACTURING_PROCESS_CHANGE
    if "pcn" in txt or "change" in txt:
        return PcnNotificationCategory.PRODUCT_CHANGE
    return PcnNotificationCategory.OTHER


def _safe_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _safe_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _safe_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    return None


def _parse_variations(raw_variations: Any) -> List[DigiKeyProductVariation]:
    if not isinstance(raw_variations, list):
        return []
    parsed: List[DigiKeyProductVariation] = []
    for var in raw_variations:
        if not isinstance(var, dict):
            continue
        pkg = var.get("PackageType")
        pkg_name = pkg.get("Name") if isinstance(pkg, dict) else None
        pkg_id = _safe_int(pkg.get("Id")) if isinstance(pkg, dict) else None

        tiers: List[DigiKeyPricingTier] = []
        raw_pricing = var.get("StandardPricing")
        if isinstance(raw_pricing, list):
            for tier in raw_pricing:
                if not isinstance(tier, dict):
                    continue
                tiers.append(
                    DigiKeyPricingTier(
                        break_quantity=_safe_int(tier.get("BreakQuantity")),
                        unit_price=_safe_float(tier.get("UnitPrice")),
                        total_price=_safe_float(tier.get("TotalPrice")),
                    )
                )

        parsed.append(
            DigiKeyProductVariation(
                digikey_product_number=var.get("DigiKeyProductNumber"),
                package_type=pkg_name,
                package_type_id=pkg_id,
                quantity_available_for_package_type=_safe_int(var.get("QuantityAvailableforPackageType")),
                minimum_order_quantity=_safe_int(var.get("MinimumOrderQuantity")),
                order_increment=_safe_int(var.get("OrderMultiple") or var.get("OrderIncrement")),
                standard_package=_safe_int(var.get("StandardPackage")),
                digireel_fee=_safe_float(var.get("DigiReelFee")),
                standard_pricing=tiers,
            )
        )
    return parsed


def _parse_parameters(raw_parameters: Any) -> List[DigiKeyParameter]:
    if not isinstance(raw_parameters, list):
        return []
    parsed: List[DigiKeyParameter] = []
    for param in raw_parameters:
        if not isinstance(param, dict):
            continue
        val_id = param.get("ValueId")
        parsed.append(
            DigiKeyParameter(
                parameter_id=_safe_int(param.get("ParameterId")),
                parameter_text=param.get("ParameterText"),
                parameter_type=param.get("ParameterType"),
                value_id=str(val_id) if val_id is not None else None,
                value_text=param.get("ValueText"),
            )
        )
    return parsed


def _extract_product_identity_key(product: Dict[str, Any]) -> Tuple[str, str]:
    mpn = _normalize_mpn(str(product.get("ManufacturerProductNumber") or ""))
    mfr_obj = product.get("Manufacturer")
    mfr_name = mfr_obj.get("Name") if isinstance(mfr_obj, dict) else ""
    mfr_key, _ = _canonicalize_manufacturer(str(mfr_name or ""))
    return mpn, mfr_key


def _is_same_product_record(existing: Dict[str, Any], incoming: Dict[str, Any]) -> bool:
    """Return True if two candidate dicts with same (MPN, Mfr) represent the same item rather than conflicting variants."""
    url_a = (existing.get("ProductUrl") or "").strip()
    url_b = (incoming.get("ProductUrl") or "").strip()
    if url_a and url_b and url_a != url_b:
        return False
    status_a = ((existing.get("ProductStatus") or {}).get("Status") or "").strip().lower()
    status_b = ((incoming.get("ProductStatus") or {}).get("Status") or "").strip().lower()
    if status_a and status_b and status_a != status_b:
        return False
    return True


def _deduplicate_candidates(
    exact_matches: List[Dict[str, Any]],
    products: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Merge ExactMatches[] and Products[] while preserving ExactMatches priority
    and removing duplicate entries representing the same product.
    Conflicting records with differing ProductUrl or ProductStatus are kept distinct
    so ambiguity rejection catches them downstream.
    """
    merged: List[Dict[str, Any]] = []
    indices_by_key: Dict[Tuple[str, str], List[int]] = {}

    for raw in [*exact_matches, *products]:
        if not isinstance(raw, dict):
            continue
        key = _extract_product_identity_key(raw)
        if not key[0]:
            continue

        matched_idx: Optional[int] = None
        for idx in indices_by_key.get(key, []):
            if _is_same_product_record(merged[idx], raw):
                matched_idx = idx
                break

        if matched_idx is None:
            indices_by_key.setdefault(key, []).append(len(merged))
            merged.append(dict(raw))
        else:
            existing = merged[matched_idx]
            existing_vars = existing.get("ProductVariations")
            incoming_vars = raw.get("ProductVariations")
            if isinstance(existing_vars, list) and isinstance(incoming_vars, list):
                seen_dkpns = {
                    v.get("DigiKeyProductNumber")
                    for v in existing_vars
                    if isinstance(v, dict) and v.get("DigiKeyProductNumber")
                }
                combined_vars = list(existing_vars)
                for v in incoming_vars:
                    if isinstance(v, dict):
                        dkpn = v.get("DigiKeyProductNumber")
                        if not dkpn or dkpn not in seen_dkpns:
                            combined_vars.append(v)
                            if dkpn:
                                seen_dkpns.add(dkpn)
                existing["ProductVariations"] = combined_vars

    return merged


def _evaluate_candidate_match(
    target_mpn: str,
    target_manufacturer: Optional[str],
    candidate_mpn: Optional[str],
    candidate_manufacturer: Optional[str],
    verified_aliases: Optional[Iterable[Any]] = None,
) -> Tuple[MatchClassification, str]:
    """Evaluate strict MPN + manufacturer / approved-alias identity safety."""
    if not candidate_mpn or not candidate_mpn.strip():
        return MatchClassification.NO_MATCH, "Candidate missing ManufacturerProductNumber"

    target_norm = _normalize_mpn(target_mpn)
    cand_norm = _normalize_mpn(candidate_mpn)
    mfr_matches = _manufacturers_match(target_manufacturer, candidate_manufacturer)

    if cand_norm == target_norm and mfr_matches:
        return MatchClassification.EXACT_MATCH, "Exact MPN and manufacturer match"

    if verified_aliases:
        for alias in verified_aliases:
            if isinstance(alias, str) and alias.strip():
                if cand_norm == _normalize_mpn(alias) and mfr_matches:
                    return MatchClassification.VERIFIED_ALIAS, f"Matched verified alias '{candidate_mpn}'"
            elif isinstance(alias, dict):
                if alias.get("variant_type") == "QUALIFICATION_VARIANT":
                    continue
                status = alias.get("verification_status")
                if status is not None and status != "VERIFIED":
                    continue
                alias_mpn = str(alias.get("returned_mpn") or alias.get("mpn") or "").strip()
                alias_mfr = str(alias.get("returned_manufacturer") or alias.get("manufacturer") or "").strip()
                if not alias_mpn:
                    continue
                alias_mfr_ok = (
                    _manufacturers_match(alias_mfr, candidate_manufacturer)
                    if alias_mfr
                    else mfr_matches
                )
                if cand_norm == _normalize_mpn(alias_mpn) and alias_mfr_ok:
                    return MatchClassification.VERIFIED_ALIAS, f"Matched verified alias '{candidate_mpn}'"

    if cand_norm == target_norm:
        acq_note = ManufacturerCanonicalizer.check_acquisition_relationship(
            target_manufacturer, candidate_manufacturer
        )
        if acq_note:
            return (
                MatchClassification.CLOSE_MATCH,
                f"MPN matched, but manufacturer requires verified alias ({acq_note}): "
                f"expected '{target_manufacturer}', got '{candidate_manufacturer}'",
            )
        return (
            MatchClassification.CLOSE_MATCH,
            f"MPN matched but manufacturer mismatch: expected '{target_manufacturer}', got '{candidate_manufacturer}'",
        )

    if target_norm and cand_norm and (cand_norm.startswith(target_norm) or target_norm.startswith(cand_norm)):
        return (
            MatchClassification.CLOSE_MATCH,
            f"Close MPN prefix/suffix mismatch: expected '{target_mpn}', got '{candidate_mpn}'",
        )

    return (
        MatchClassification.NO_MATCH,
        f"MPN mismatch: expected '{target_mpn}', got '{candidate_mpn}'",
    )


class DigiKeyClient:
    """
    Async client for DigiKey Product Information V4 API.

    Note: Rate-limit state and token cache are process-local in-memory structures.
    Do not run multiple worker processes assuming cross-process daily quota coordination.
    """

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        locale_site: Optional[str] = None,
        locale_currency: Optional[str] = None,
        locale_language: Optional[str] = None,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
        max_concurrent_requests: int = _DEFAULT_MAX_CONCURRENT_REQUESTS,
        max_transient_retries: int = _DEFAULT_MAX_TRANSIENT_RETRIES,
        retry_backoff_seconds: float = _DEFAULT_RETRY_BACKOFF_SECONDS,
        token_url: str = DIGIKEY_TOKEN_URL,
        keyword_search_url: str = DIGIKEY_KEYWORD_SEARCH_URL,
        product_details_url_template: str = DIGIKEY_PRODUCT_DETAILS_URL_TEMPLATE,
        pcn_url_template: str = DIGIKEY_PCN_URL_TEMPLATE,
        http_client: Optional[httpx.AsyncClient] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self._client_id = (client_id if client_id is not None else settings.DIGIKEY_CLIENT_ID) or ""
        self._client_secret = (
            client_secret if client_secret is not None else settings.DIGIKEY_CLIENT_SECRET
        ) or ""
        self._locale_site = (
            locale_site if locale_site is not None else settings.DIGIKEY_LOCALE_SITE
        ) or "US"
        self._locale_currency = (
            locale_currency if locale_currency is not None else settings.DIGIKEY_LOCALE_CURRENCY
        ) or "USD"
        self._locale_language = (
            locale_language if locale_language is not None else settings.DIGIKEY_LOCALE_LANGUAGE
        ) or "en"

        self._timeout_seconds = max(0.1, float(timeout_seconds))
        self._max_transient_retries = max(0, int(max_transient_retries))
        self._retry_backoff_seconds = max(0.0, float(retry_backoff_seconds))

        self._token_url = token_url
        self._keyword_search_url = keyword_search_url
        self._product_details_url_template = product_details_url_template
        self._pcn_url_template = pcn_url_template

        # Install fail-closed transport BEFORE initializing AsyncClient when offline
        # blocking is enabled and no explicit synthetic/test transport was supplied.
        self._has_custom_transport = (
            http_client is not None
            or (transport is not None and not isinstance(transport, FailClosedOfflineTransport))
        )
        effective_transport = transport
        if http_client is None and effective_transport is None and is_external_blocking_enabled():
            effective_transport = FailClosedOfflineTransport("digikey")

        self._owns_http_client = http_client is None
        self._http_client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout_seconds),
            transport=effective_transport,
        )

        self._access_token: Optional[str] = None
        self._token_expires_at: float = 0.0
        self._token_lock = asyncio.Lock()
        self._invalid_credentials_latched: bool = False

        self._request_semaphore = asyncio.Semaphore(max(1, int(max_concurrent_requests)))
        self._rate_limit_state = DigiKeyRateLimitState()
        self._metrics = DigiKeyRequestMetrics()

    @property
    def rate_limit_state(self) -> DigiKeyRateLimitState:
        return self._rate_limit_state.model_copy()

    @property
    def metrics(self) -> DigiKeyRequestMetrics:
        return self._metrics.model_copy()

    async def __aenter__(self) -> "DigiKeyClient":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the owned AsyncClient cleanly without affecting injected test clients."""
        if self._owns_http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    def install_offline_transport(self, transport: httpx.AsyncBaseTransport) -> None:
        """Safely bind a synthetic/offline transport directly on the HTTP client."""
        self._http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout_seconds),
            transport=transport,
        )
        self._owns_http_client = True
        self._has_custom_transport = not isinstance(transport, FailClosedOfflineTransport)

    def _validate_credentials(self) -> None:
        cid = self._client_id.strip()
        csec = self._client_secret.strip()
        if not cid or not csec:
            raise DigiKeyClientError(
                "DigiKey credentials (DIGIKEY_CLIENT_ID / DIGIKEY_CLIENT_SECRET) are not configured.",
                category=DigiKeyErrorCategory.CONFIGURATION,
            )
        lowered = (cid.lower(), csec.lower())
        if any(val in {"your_client_id", "your_client_secret", "redacted", "changeme"} for val in lowered):
            raise DigiKeyClientError(
                "DigiKey credentials contain placeholder values.",
                category=DigiKeyErrorCategory.CONFIGURATION,
                sensitive_values=(cid, csec),
            )

    def _build_product_headers(self, access_token: str) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {access_token}",
            "X-DIGIKEY-Client-Id": self._client_id.strip(),
            "X-DIGIKEY-Locale-Site": self._locale_site.strip(),
            "X-DIGIKEY-Locale-Currency": self._locale_currency.strip(),
            "X-DIGIKEY-Locale-Language": self._locale_language.strip(),
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _update_rate_limit_headers(self, headers: httpx.Headers) -> None:
        daily_limit = _safe_int(headers.get("x-ratelimit-limit"))
        daily_remaining = _safe_int(headers.get("x-ratelimit-remaining"))
        burst_limit = _safe_int(headers.get("x-burst-limit") or headers.get("x-ratelimit-burst-limit"))
        burst_remaining = _safe_int(
            headers.get("x-burst-remaining") or headers.get("x-ratelimit-burst-remaining")
        )
        retry_after = _safe_int(headers.get("retry-after"))

        if daily_limit is not None:
            self._rate_limit_state.daily_limit = daily_limit
        if daily_remaining is not None:
            self._rate_limit_state.daily_remaining = daily_remaining
            self._rate_limit_state.daily_quota_exhausted = daily_remaining <= 0
        if burst_limit is not None:
            self._rate_limit_state.burst_limit = burst_limit
        if burst_remaining is not None:
            self._rate_limit_state.burst_remaining = burst_remaining
        if retry_after is not None:
            self._rate_limit_state.retry_after_seconds = retry_after

        if any(
            val is not None
            for val in (daily_limit, daily_remaining, burst_limit, burst_remaining, retry_after)
        ):
            self._rate_limit_state.last_updated_at = datetime.now(timezone.utc)

    async def get_access_token(
        self,
        force_refresh: bool = False,
        failed_token: Optional[str] = None,
    ) -> str:
        """
        Obtain and cache an in-memory DigiKey OAuth2 Bearer token.
        Uses asyncio.Lock so concurrent lookups or concurrent 401 refreshes
        share one token refresh rather than issuing duplicate OAuth requests.
        """
        self._validate_credentials()

        if self._invalid_credentials_latched:
            raise DigiKeyClientError(
                "DigiKey authentication aborted: client credentials previously rejected.",
                category=DigiKeyErrorCategory.AUTHENTICATION,
            )

        now = time.monotonic()
        if (
            not force_refresh
            and self._access_token
            and now < (self._token_expires_at - _TOKEN_EXPIRY_BUFFER_SECONDS)
        ):
            return self._access_token

        async with self._token_lock:
            now = time.monotonic()
            if self._invalid_credentials_latched:
                raise DigiKeyClientError(
                    "DigiKey authentication aborted: client credentials previously rejected.",
                    category=DigiKeyErrorCategory.AUTHENTICATION,
                )
            # If another concurrent task already rotated away from failed_token, reuse the new token
            if (
                self._access_token
                and now < (self._token_expires_at - _TOKEN_EXPIRY_BUFFER_SECONDS)
                and (
                    not force_refresh
                    or (failed_token is not None and self._access_token != failed_token)
                )
            ):
                return self._access_token
            if force_refresh:
                self._access_token = None
                self._token_expires_at = 0.0

            self._metrics.auth_requests += 1
            self._metrics.attempted_requests += 1
            if not self._has_custom_transport and is_external_blocking_enabled():
                self._metrics.blocked_requests += 1
                self._metrics.auth_failures += 1
                record_outbound_attempted("digikey")
                record_outbound_blocked("digikey")
                raise DigiKeyClientError(
                    "DigiKey OAuth2 request blocked by fail-closed offline guard.",
                    category=DigiKeyErrorCategory.NETWORK,
                )

            max_oauth_raw = os.environ.get("DIGIKEY_MAX_OAUTH_REQUESTS", "").strip()
            if max_oauth_raw.isdigit():
                max_oauth = int(max_oauth_raw)
                # Count already-transmitted OAuth attempts strictly before allowing another request
                if (self._metrics.auth_requests - 1) >= max_oauth:
                    self._metrics.blocked_requests += 1
                    self._metrics.auth_failures += 1
                    record_outbound_blocked("digikey")
                    raise DigiKeyClientError(
                        f"Fail-closed request budget reached: DigiKey OAuth limit ({max_oauth}) exceeded.",
                        category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                        status_code=429,
                    )

            try:
                if not self._has_custom_transport:
                    record_outbound_attempted("digikey")
                response = await self._http_client.post(
                    self._token_url,
                    data={
                        "client_id": self._client_id.strip(),
                        "client_secret": self._client_secret.strip(),
                        "grant_type": "client_credentials",
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
                )
                self._metrics.transmitted_requests += 1
                if not self._has_custom_transport:
                    record_outbound_transmitted("digikey")
            except OutboundNetworkBlockedError as exc:
                self._metrics.blocked_requests += 1
                self._metrics.auth_failures += 1
                raise DigiKeyClientError(
                    str(exc),
                    category=DigiKeyErrorCategory.NETWORK,
                    sensitive_values=(self._client_id, self._client_secret),
                ) from exc
            except httpx.TimeoutException as exc:
                self._metrics.auth_failures += 1
                raise DigiKeyClientError(
                    f"DigiKey OAuth2 token request timed out: {exc}",
                    category=DigiKeyErrorCategory.TIMEOUT,
                    sensitive_values=(self._client_id, self._client_secret),
                ) from exc
            except (httpx.RequestError, RuntimeError) as exc:
                self._metrics.auth_failures += 1
                raise DigiKeyClientError(
                    f"DigiKey OAuth2 token request failed: {exc}",
                    category=DigiKeyErrorCategory.NETWORK,
                    sensitive_values=(self._client_id, self._client_secret),
                ) from exc

            if response.status_code in (400, 401, 403):
                self._metrics.auth_failures += 1
                self._access_token = None
                self._token_expires_at = 0.0
                self._invalid_credentials_latched = True
                raise DigiKeyClientError(
                    f"DigiKey OAuth2 authentication rejected with HTTP {response.status_code}.",
                    category=DigiKeyErrorCategory.AUTHENTICATION,
                    status_code=response.status_code,
                )

            if response.status_code == 429:
                self._metrics.auth_failures += 1
                self._metrics.rate_limit_hits += 1
                retry_after = _safe_int(response.headers.get("retry-after"))
                raise DigiKeyClientError(
                    "DigiKey OAuth2 endpoint rate-limited the request (HTTP 429).",
                    category=DigiKeyErrorCategory.RATE_LIMIT,
                    status_code=429,
                    retry_after=retry_after,
                )

            if response.status_code >= 500:
                self._metrics.auth_failures += 1
                raise DigiKeyClientError(
                    f"DigiKey OAuth2 server error HTTP {response.status_code}.",
                    category=DigiKeyErrorCategory.SERVER_ERROR,
                    status_code=response.status_code,
                )

            if response.status_code != 200:
                self._metrics.auth_failures += 1
                raise DigiKeyClientError(
                    f"Unexpected DigiKey OAuth2 status HTTP {response.status_code}.",
                    category=DigiKeyErrorCategory.AUTHENTICATION,
                    status_code=response.status_code,
                )

            try:
                payload = response.json()
            except ValueError as exc:
                self._metrics.auth_failures += 1
                raise DigiKeyClientError(
                    "DigiKey OAuth2 response contained invalid JSON.",
                    category=DigiKeyErrorCategory.INVALID_RESPONSE,
                    status_code=response.status_code,
                ) from exc

            if not isinstance(payload, dict) or not payload.get("access_token"):
                self._metrics.auth_failures += 1
                raise DigiKeyClientError(
                    "DigiKey OAuth2 response missing access_token.",
                    category=DigiKeyErrorCategory.INVALID_RESPONSE,
                    status_code=response.status_code,
                )

            expires_in = _safe_float(payload.get("expires_in")) or 599.0
            self._access_token = str(payload["access_token"])
            # For short token lifetimes in tests or sandbox, avoid negative effective validity
            effective_ttl = max(1.0, expires_in)
            self._token_expires_at = time.monotonic() + effective_ttl
            logger.debug("DigiKey OAuth2 token acquired (expires_in=%ss).", int(effective_ttl))
            return self._access_token

    async def _request_product_api(
        self,
        method: str,
        url: str,
        *,
        json_body: Optional[Dict[str, Any]] = None,
        is_keyword_search: bool = False,
        is_product_details: bool = False,
        is_pcn: bool = False,
    ) -> Tuple[int, Dict[str, Any]]:
        """
        Execute an authenticated DigiKey Product V4 API request with:
        - Daily quota pre-check
        - Fail-closed offline guard & attempted/blocked/transmitted counters
        - Bounded concurrency semaphore
        - Single 401 token refresh + retry
        - Bounded transient retry (never retrying 400/401/403/404 or daily quota exhaustion)
        """
        if self._rate_limit_state.daily_quota_exhausted:
            raise DigiKeyClientError(
                "DigiKey daily API quota exhausted (remaining requests = 0); skipping outbound call.",
                category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                status_code=429,
                retry_after=self._rate_limit_state.retry_after_seconds,
            )

        refreshed_after_401 = False
        attempt = 0

        async with self._request_semaphore:
            while True:
                token = await self.get_access_token(force_refresh=refreshed_after_401 and attempt == 0)
                headers = self._build_product_headers(token)
                self._metrics.product_requests += 1
                self._metrics.attempted_requests += 1
                if is_keyword_search:
                    self._metrics.keyword_search_requests += 1
                if is_product_details:
                    self._metrics.product_details_requests += 1
                if is_pcn:
                    self._metrics.pcn_requests += 1

                if not self._has_custom_transport and is_external_blocking_enabled():
                    self._metrics.blocked_requests += 1
                    record_outbound_attempted("digikey")
                    record_outbound_blocked("digikey")
                    raise DigiKeyClientError(
                        "DigiKey Product API request blocked by fail-closed offline guard.",
                        category=DigiKeyErrorCategory.NETWORK,
                        sensitive_values=(self._client_id, self._client_secret, token),
                    )

                if is_product_details and os.environ.get("DIGIKEY_BLOCK_PRODUCT_DETAILS", "").strip().lower() in {"1", "true", "yes"}:
                    self._metrics.blocked_requests += 1
                    record_outbound_blocked("digikey")
                    raise DigiKeyClientError(
                        "DigiKey ProductDetails requests are disabled by session policy (DIGIKEY_BLOCK_PRODUCT_DETAILS=True).",
                        category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                        status_code=429,
                        sensitive_values=(self._client_id, self._client_secret, token),
                    )
                if is_pcn and os.environ.get("DIGIKEY_BLOCK_PCN", "").strip().lower() in {"1", "true", "yes"}:
                    self._metrics.blocked_requests += 1
                    record_outbound_blocked("digikey")
                    raise DigiKeyClientError(
                        "DigiKey PCN requests are disabled by session policy (DIGIKEY_BLOCK_PCN=True).",
                        category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                        status_code=429,
                        sensitive_values=(self._client_id, self._client_secret, token),
                    )
                max_prod_raw = os.environ.get("DIGIKEY_MAX_PRODUCT_REQUESTS", "").strip()
                if max_prod_raw.isdigit():
                    max_prod = int(max_prod_raw)
                    if (self._metrics.product_requests - 1) >= max_prod:
                        self._metrics.blocked_requests += 1
                        record_outbound_blocked("digikey")
                        raise DigiKeyClientError(
                            f"Fail-closed request budget reached: DigiKey Product limit ({max_prod}) exceeded.",
                            category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                            status_code=429,
                            sensitive_values=(self._client_id, self._client_secret, token),
                        )

                try:
                    if not self._has_custom_transport:
                        record_outbound_attempted("digikey")
                    response = await self._http_client.request(
                        method=method,
                        url=url,
                        headers=headers,
                        json=json_body,
                    )
                    self._metrics.transmitted_requests += 1
                    if not self._has_custom_transport:
                        record_outbound_transmitted("digikey")
                except OutboundNetworkBlockedError as exc:
                    self._metrics.blocked_requests += 1
                    raise DigiKeyClientError(
                        str(exc),
                        category=DigiKeyErrorCategory.NETWORK,
                        sensitive_values=(self._client_id, self._client_secret, token),
                    ) from exc
                except httpx.TimeoutException as exc:
                    if attempt < self._max_transient_retries:
                        attempt += 1
                        self._metrics.retries_attempted += 1
                        if self._retry_backoff_seconds > 0:
                            await asyncio.sleep(self._retry_backoff_seconds * attempt)
                        continue
                    raise DigiKeyClientError(
                        f"DigiKey Product API request timed out: {exc}",
                        category=DigiKeyErrorCategory.TIMEOUT,
                        sensitive_values=(self._client_id, self._client_secret, token),
                    ) from exc
                except httpx.RequestError as exc:
                    if attempt < self._max_transient_retries:
                        attempt += 1
                        self._metrics.retries_attempted += 1
                        if self._retry_backoff_seconds > 0:
                            await asyncio.sleep(self._retry_backoff_seconds * attempt)
                        continue
                    raise DigiKeyClientError(
                        f"DigiKey Product API network error: {exc}",
                        category=DigiKeyErrorCategory.NETWORK,
                        sensitive_values=(self._client_id, self._client_secret, token),
                    ) from exc
                except RuntimeError as exc:
                    raise DigiKeyClientError(
                        f"DigiKey Product API transport blocked/failed: {exc}",
                        category=DigiKeyErrorCategory.NETWORK,
                        sensitive_values=(self._client_id, self._client_secret, token),
                    ) from exc

                self._update_rate_limit_headers(response.headers)

                if response.status_code == 401:
                    if not refreshed_after_401:
                        refreshed_after_401 = True
                        self._metrics.retries_attempted += 1
                        # Coalesced refresh: if another concurrent worker already refreshed away from `token`, reuse it
                        token = await self.get_access_token(force_refresh=True, failed_token=token)
                        # Execute the single 401 retry
                        headers = self._build_product_headers(token)
                        self._metrics.product_requests += 1
                        self._metrics.attempted_requests += 1
                        if is_keyword_search:
                            self._metrics.keyword_search_requests += 1
                        if is_product_details:
                            self._metrics.product_details_requests += 1
                        if is_pcn:
                            self._metrics.pcn_requests += 1
                        if not self._has_custom_transport and is_external_blocking_enabled():
                            self._metrics.blocked_requests += 1
                            record_outbound_attempted("digikey")
                            record_outbound_blocked("digikey")
                            raise DigiKeyClientError(
                                "DigiKey retry blocked by fail-closed offline guard.",
                                category=DigiKeyErrorCategory.NETWORK,
                                sensitive_values=(self._client_id, self._client_secret, token),
                            )
                        max_prod_raw = os.environ.get("DIGIKEY_MAX_PRODUCT_REQUESTS", "").strip()
                        if max_prod_raw.isdigit() and (self._metrics.product_requests - 1) >= int(max_prod_raw):
                            self._metrics.blocked_requests += 1
                            record_outbound_blocked("digikey")
                            raise DigiKeyClientError(
                                f"Fail-closed request budget reached on retry: DigiKey Product limit ({max_prod_raw}) exceeded.",
                                category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                                status_code=429,
                                sensitive_values=(self._client_id, self._client_secret, token),
                            )
                        try:
                            if not self._has_custom_transport:
                                record_outbound_attempted("digikey")
                            response = await self._http_client.request(
                                method=method,
                                url=url,
                                headers=headers,
                                json=json_body,
                            )
                            self._metrics.transmitted_requests += 1
                            if not self._has_custom_transport:
                                record_outbound_transmitted("digikey")
                        except OutboundNetworkBlockedError as exc:
                            self._metrics.blocked_requests += 1
                            raise DigiKeyClientError(
                                str(exc),
                                category=DigiKeyErrorCategory.NETWORK,
                                sensitive_values=(self._client_id, self._client_secret, token),
                            ) from exc
                        except httpx.TimeoutException as exc:
                            raise DigiKeyClientError(
                                f"DigiKey retry after 401 timed out: {exc}",
                                category=DigiKeyErrorCategory.TIMEOUT,
                                sensitive_values=(self._client_id, self._client_secret, token),
                            ) from exc
                        except httpx.RequestError as exc:
                            raise DigiKeyClientError(
                                f"DigiKey retry after 401 network error: {exc}",
                                category=DigiKeyErrorCategory.NETWORK,
                                sensitive_values=(self._client_id, self._client_secret, token),
                            ) from exc
                        self._update_rate_limit_headers(response.headers)
                    if response.status_code == 401:
                        raise DigiKeyClientError(
                            "DigiKey Product API rejected authorization token (HTTP 401).",
                            category=DigiKeyErrorCategory.AUTHENTICATION,
                            status_code=401,
                        )

                if response.status_code == 429:
                    self._metrics.rate_limit_hits += 1
                    retry_after = _safe_int(response.headers.get("retry-after"))
                    remaining = self._rate_limit_state.daily_remaining
                    if remaining is not None and remaining <= 0:
                        self._rate_limit_state.daily_quota_exhausted = True
                        raise DigiKeyClientError(
                            "DigiKey daily API quota exhausted (HTTP 429, x-ratelimit-remaining=0).",
                            category=DigiKeyErrorCategory.QUOTA_EXHAUSTED,
                            status_code=429,
                            retry_after=retry_after,
                        )
                    raise DigiKeyClientError(
                        "DigiKey Product API rate limit exceeded (HTTP 429).",
                        category=DigiKeyErrorCategory.RATE_LIMIT,
                        status_code=429,
                        retry_after=retry_after,
                    )

                if response.status_code == 404:
                    return 404, {}

                if response.status_code in (400, 403):
                    raise DigiKeyClientError(
                        f"DigiKey Product API client/permission error HTTP {response.status_code}.",
                        category=(
                            DigiKeyErrorCategory.AUTHENTICATION
                            if response.status_code == 403
                            else DigiKeyErrorCategory.CLIENT_ERROR
                        ),
                        status_code=response.status_code,
                    )

                if response.status_code >= 500:
                    if attempt < self._max_transient_retries:
                        attempt += 1
                        self._metrics.retries_attempted += 1
                        if self._retry_backoff_seconds > 0:
                            await asyncio.sleep(self._retry_backoff_seconds * attempt)
                        continue
                    raise DigiKeyClientError(
                        f"DigiKey Product API server error HTTP {response.status_code}.",
                        category=DigiKeyErrorCategory.SERVER_ERROR,
                        status_code=response.status_code,
                    )

                if response.status_code != 200:
                    raise DigiKeyClientError(
                        f"Unexpected DigiKey Product API response HTTP {response.status_code}.",
                        category=DigiKeyErrorCategory.CLIENT_ERROR,
                        status_code=response.status_code,
                    )

                try:
                    data = response.json()
                except ValueError as exc:
                    raise DigiKeyClientError(
                        "DigiKey Product API returned malformed JSON.",
                        category=DigiKeyErrorCategory.INVALID_RESPONSE,
                        status_code=response.status_code,
                    ) from exc

                if not isinstance(data, dict):
                    raise DigiKeyClientError(
                        "DigiKey Product API JSON payload must be an object.",
                        category=DigiKeyErrorCategory.INVALID_RESPONSE,
                        status_code=response.status_code,
                    )

                return response.status_code, data

    def _build_product_data(
        self,
        product: Dict[str, Any],
        match_classification: MatchClassification,
        match_reason: str,
        locale_used: Optional[Dict[str, Any]] = None,
        response_source_endpoint: str = "keyword_search",
    ) -> DigiKeyProductData:
        mfr_obj = product.get("Manufacturer")
        mfr_name = mfr_obj.get("Name") if isinstance(mfr_obj, dict) else None
        mfr_id = _safe_int(mfr_obj.get("Id")) if isinstance(mfr_obj, dict) else None
        _, canonical_mfr = _canonicalize_manufacturer(mfr_name)

        desc_obj = product.get("Description")
        product_desc = desc_obj.get("ProductDescription") if isinstance(desc_obj, dict) else None
        detailed_desc = desc_obj.get("DetailedDescription") if isinstance(desc_obj, dict) else None

        status_obj = product.get("ProductStatus")
        raw_status = status_obj.get("Status") if isinstance(status_obj, dict) else None
        raw_status_id = _safe_int(status_obj.get("Id")) if isinstance(status_obj, dict) else None

        eol_flag = _safe_bool(product.get("EndOfLife"))
        disc_flag = _safe_bool(product.get("Discontinued"))
        normalized_lifecycle, conflict_detected = normalize_digikey_lifecycle(
            raw_status=raw_status,
            end_of_life=eol_flag,
            discontinued=disc_flag,
            raw_status_id=raw_status_id,
        )

        # Documented DigiKey DateLastBuyChance parsing (no invented EOL dates)
        ltb_dt = _parse_digikey_datetime(product.get("DateLastBuyChance"))
        ncnr_flag = _safe_bool(product.get("Ncnr"))
        backorder_flag = _safe_bool(product.get("BackOrderNotAllowed"))
        eol_evidence_avail = bool(
            eol_flag is True
            or ltb_dt is not None
            or normalized_lifecycle in (NormalizedLifecycle.NRND, NormalizedLifecycle.EOL, NormalizedLifecycle.OBSOLETE)
        )

        # Conservative stock handling: only accept explicit top-level QuantityAvailable integer.
        stock_qty = _safe_int(product.get("QuantityAvailable"))
        variations = _parse_variations(product.get("ProductVariations"))
        parameters = _parse_parameters(product.get("Parameters"))

        class_obj = product.get("Classifications")
        rohs_status = class_obj.get("RohsStatus") if isinstance(class_obj, dict) else None
        msl = class_obj.get("MoistureSensitivityLevel") if isinstance(class_obj, dict) else None
        eccn = class_obj.get("ExportControlClassNumber") if isinstance(class_obj, dict) else None
        htsus = class_obj.get("HtsusCode") if isinstance(class_obj, dict) else None

        dkpn = product.get("DigiKeyProductNumber")
        if not dkpn and len(variations) == 1:
            dkpn = variations[0].digikey_product_number
        elif not dkpn and variations:
            dkpn = variations[0].digikey_product_number

        locale_dict = locale_used if isinstance(locale_used, dict) else {}

        return DigiKeyProductData(
            matched_mpn=product.get("ManufacturerProductNumber"),
            manufacturer=mfr_name,
            manufacturer_id=mfr_id,
            canonical_manufacturer=canonical_mfr,
            digikey_product_number=dkpn,
            product_description=product_desc,
            detailed_description=detailed_desc,
            raw_product_status=raw_status,
            raw_product_status_id=raw_status_id,
            end_of_life_flag=eol_flag,
            discontinued_flag=disc_flag,
            ncnr=ncnr_flag,
            backorder_not_allowed=backorder_flag,
            normalized_lifecycle=normalized_lifecycle,
            lifecycle_conflict_detected=conflict_detected,
            eol_date=None,
            last_time_buy_date=ltb_dt,
            last_ship_date=None,
            eol_announcement_date=None,
            discontinuation_date=None,
            eol_evidence_available=eol_evidence_avail,
            stock_quantity=stock_qty,
            normally_stocking=_safe_bool(product.get("NormallyStocking")),
            manufacturer_public_quantity=_safe_int(product.get("ManufacturerPublicQuantity")),
            unit_price=_safe_float(product.get("UnitPrice")),
            currency=locale_dict.get("Currency") or self._locale_currency,
            locale_site=locale_dict.get("Site") or self._locale_site,
            locale_language=locale_dict.get("Language") or self._locale_language,
            datasheet_url=sanitize_external_url(product.get("DatasheetUrl")),
            product_url=sanitize_external_url(product.get("ProductUrl")),
            rohs_status=rohs_status,
            moisture_sensitivity_level=msl,
            export_control_class_number=eccn,
            htsus_code=htsus,
            variations=variations,
            parameters=parameters,
            match_classification=match_classification,
            match_reason=match_reason,
            response_source_endpoint=response_source_endpoint,
            is_guaranteed_realtime_inventory=(response_source_endpoint == "product_details"),
        )

    def _select_best_match(
        self,
        target_mpn: str,
        target_manufacturer: Optional[str],
        candidates: List[Dict[str, Any]],
        verified_aliases: Optional[Iterable[str]],
        locale_used: Optional[Dict[str, Any]],
        response_source_endpoint: str = "keyword_search",
    ) -> Optional[DigiKeyProductData]:
        if not candidates:
            return None

        exact_hits: List[Tuple[Dict[str, Any], MatchClassification, str]] = []
        alias_hits: List[Tuple[Dict[str, Any], MatchClassification, str]] = []
        close_hits: List[Tuple[Dict[str, Any], MatchClassification, str]] = []
        no_match_hits: List[Tuple[Dict[str, Any], MatchClassification, str]] = []

        for cand in candidates:
            cand_mpn = cand.get("ManufacturerProductNumber")
            mfr_obj = cand.get("Manufacturer")
            cand_mfr = mfr_obj.get("Name") if isinstance(mfr_obj, dict) else None
            classification, reason = _evaluate_candidate_match(
                target_mpn=target_mpn,
                target_manufacturer=target_manufacturer,
                candidate_mpn=cand_mpn,
                candidate_manufacturer=cand_mfr,
                verified_aliases=verified_aliases,
            )
            if classification == MatchClassification.EXACT_MATCH:
                exact_hits.append((cand, classification, reason))
            elif classification == MatchClassification.VERIFIED_ALIAS:
                alias_hits.append((cand, classification, reason))
            elif classification == MatchClassification.CLOSE_MATCH:
                close_hits.append((cand, classification, reason))
            else:
                no_match_hits.append((cand, classification, reason))

        if len(exact_hits) == 1:
            cand, cls, reason = exact_hits[0]
            return self._build_product_data(
                cand,
                cls,
                reason,
                locale_used=locale_used,
                response_source_endpoint=response_source_endpoint,
            )

        if len(exact_hits) > 1:
            # Ambiguous multiple distinct matches even after deduplication -> reject safely
            cand, _, _ = exact_hits[0]
            data = self._build_product_data(
                cand,
                MatchClassification.CLOSE_MATCH,
                f"Ambiguous multiple distinct exact MPN matches ({len(exact_hits)} candidates)",
                locale_used=locale_used,
                response_source_endpoint=response_source_endpoint,
            )
            data.normalized_lifecycle = NormalizedLifecycle.UNKNOWN
            return data

        if len(alias_hits) == 1:
            cand, cls, reason = alias_hits[0]
            return self._build_product_data(
                cand,
                cls,
                reason,
                locale_used=locale_used,
                response_source_endpoint=response_source_endpoint,
            )

        if len(alias_hits) > 1:
            cand, _, _ = alias_hits[0]
            data = self._build_product_data(
                cand,
                MatchClassification.CLOSE_MATCH,
                f"Ambiguous multiple distinct verified alias matches ({len(alias_hits)} candidates)",
                locale_used=locale_used,
                response_source_endpoint=response_source_endpoint,
            )
            data.normalized_lifecycle = NormalizedLifecycle.UNKNOWN
            return data

        if close_hits:
            cand, cls, reason = close_hits[0]
            return self._build_product_data(
                cand,
                cls,
                reason,
                locale_used=locale_used,
                response_source_endpoint=response_source_endpoint,
            )

        if no_match_hits:
            cand, cls, reason = no_match_hits[0]
            return self._build_product_data(
                cand,
                cls,
                reason,
                locale_used=locale_used,
                response_source_endpoint=response_source_endpoint,
            )

        return None

    async def search_keyword(
        self,
        mpn: str,
        manufacturer: Optional[str] = None,
        limit: int = 5,
        verified_aliases: Optional[Iterable[str]] = None,
    ) -> Optional[DigiKeyProductData]:
        """
        Query DigiKey Product Information V4 Keyword Search endpoint.
        Evaluates ExactMatches[] and Products[] with strict deduplication and identity checks.
        """
        cleaned_mpn = (mpn or "").strip()
        if not cleaned_mpn:
            return None

        payload = {
            "Keywords": cleaned_mpn,
            "Limit": max(1, min(int(limit), 50)),
            "Offset": 0,
        }
        status_code, data = await self._request_product_api(
            "POST",
            self._keyword_search_url,
            json_body=payload,
            is_keyword_search=True,
        )
        if status_code == 404:
            return None

        exact_matches = data.get("ExactMatches") or []
        products = data.get("Products") or []
        if not isinstance(exact_matches, list) or not isinstance(products, list):
            raise DigiKeyClientError(
                "DigiKey Keyword Search response had invalid ExactMatches/Products structure.",
                category=DigiKeyErrorCategory.INVALID_RESPONSE,
                status_code=status_code,
            )

        candidates = _deduplicate_candidates(exact_matches, products)
        if not candidates:
            return None

        return self._select_best_match(
            target_mpn=cleaned_mpn,
            target_manufacturer=manufacturer,
            candidates=candidates,
            verified_aliases=verified_aliases,
            locale_used=data.get("SearchLocaleUsed"),
        )

    async def search_keyword_candidates(
        self,
        mpn: str,
        manufacturer: Optional[str] = None,
        limit: int = 10,
        verified_aliases: Optional[Iterable[Any]] = None,
    ) -> List[DigiKeyProductData]:
        """
        Query DigiKey Keyword Search V4 and return ALL deduplicated candidate matches
        with per-candidate match classifications against `target_manufacturer`.
        Does NOT auto-collapse multiple plausible candidates or persist anything.
        """
        cleaned_mpn = (mpn or "").strip()
        if not cleaned_mpn:
            return []

        payload = {
            "Keywords": cleaned_mpn,
            "Limit": max(1, min(int(limit), 50)),
            "Offset": 0,
        }
        status_code, data = await self._request_product_api(
            "POST",
            self._keyword_search_url,
            json_body=payload,
            is_keyword_search=True,
        )
        if status_code == 404:
            return []

        exact_matches = data.get("ExactMatches") or []
        products = data.get("Products") or []
        if not isinstance(exact_matches, list) or not isinstance(products, list):
            raise DigiKeyClientError(
                "DigiKey Keyword Search response had invalid ExactMatches/Products structure.",
                category=DigiKeyErrorCategory.INVALID_RESPONSE,
                status_code=status_code,
            )

        candidates = _deduplicate_candidates(exact_matches, products)
        if not candidates:
            return []

        evaluated: List[DigiKeyProductData] = []
        locale_used = data.get("SearchLocaleUsed")
        for cand in candidates:
            cand_mpn = cand.get("ManufacturerProductNumber")
            mfr_obj = cand.get("Manufacturer")
            cand_mfr = mfr_obj.get("Name") if isinstance(mfr_obj, dict) else None
            classification, reason = _evaluate_candidate_match(
                target_mpn=cleaned_mpn,
                target_manufacturer=manufacturer,
                candidate_mpn=cand_mpn,
                candidate_manufacturer=cand_mfr,
                verified_aliases=verified_aliases,
            )
            evaluated.append(
                self._build_product_data(
                    cand,
                    classification,
                    reason,
                    locale_used=locale_used,
                    response_source_endpoint="keyword_search",
                )
            )
        return evaluated

    async def get_product_details(
        self,
        product_number: str,
        target_mpn: Optional[str] = None,
        manufacturer: Optional[str] = None,
        verified_aliases: Optional[Iterable[str]] = None,
    ) -> Optional[DigiKeyProductData]:
        """
        Explicitly query DigiKey Product Details V4 endpoint for a single product number.
        Never called automatically by search_keyword to conserve daily API quota.
        """
        cleaned_number = (product_number or "").strip()
        if not cleaned_number:
            return None

        encoded_number = quote(cleaned_number, safe="")
        url = self._product_details_url_template.format(product_number=encoded_number)
        status_code, data = await self._request_product_api(
            "GET",
            url,
            is_product_details=True,
        )
        if status_code == 404:
            return None

        product = data.get("Product") if isinstance(data.get("Product"), dict) else data
        if not isinstance(product, dict) or not product.get("ManufacturerProductNumber"):
            return None

        expected_mpn = (target_mpn or cleaned_number).strip()
        return self._select_best_match(
            target_mpn=expected_mpn,
            target_manufacturer=manufacturer,
            candidates=[product],
            verified_aliases=verified_aliases,
            locale_used=data.get("SearchLocaleUsed"),
            response_source_endpoint="product_details",
        )

    async def get_product_change_notifications(
        self,
        product_number: str,
        *,
        expected_mpn: Optional[str] = None,
        expected_manufacturer: Optional[str] = None,
        require_confirmed_subscription: bool = True,
    ) -> PcnLookupResult:
        """
        Explicitly query DigiKey Product Information V4 ProductChangeNotifications
        (`GET /products/v4/search/{productNumber}/productchangenotifications`).

        - Never called automatically during BOM ingestion or KeywordSearch.
        - Returns UNSUPPORTED_SUBSCRIPTION when DIGIKEY_PCN_ENDPOINT_CONFIRMED is False
          and live transport would be used.
        - Rejects notices whose returned DigiKeyPartNumber does not match `product_number`.
        """
        now_utc = datetime.now(timezone.utc)
        cleaned_pn = (product_number or "").strip()
        if not cleaned_pn:
            return PcnLookupResult(
                status="UNAVAILABLE",
                message="A verified DigiKey part number or MPN is required to query PCN records.",
                subscription_confirmed=bool(getattr(settings, "DIGIKEY_PCN_ENDPOINT_CONFIRMED", False)),
                retrieved_at=now_utc,
            )

        sub_confirmed = bool(getattr(settings, "DIGIKEY_PCN_ENDPOINT_CONFIRMED", False))
        if require_confirmed_subscription and not sub_confirmed and not self._has_custom_transport:
            return PcnLookupResult(
                status="UNSUPPORTED_SUBSCRIPTION",
                message=(
                    "DigiKey ProductChangeNotifications endpoint access has not been confirmed for this "
                    "application subscription (DIGIKEY_PCN_ENDPOINT_CONFIRMED=False)."
                ),
                subscription_confirmed=False,
                retrieved_at=now_utc,
            )

        encoded_pn = quote(cleaned_pn, safe="")
        url = self._pcn_url_template.format(product_number=encoded_pn)
        status_code, data = await self._request_product_api(
            "GET",
            url,
            is_pcn=True,
        )
        if status_code == 404:
            return PcnLookupResult(
                status="NONE_FOUND",
                message="No DigiKey Product Change Notifications returned for this component.",
                subscription_confirmed=sub_confirmed,
                retrieved_at=now_utc,
            )

        returned_dkpn = (data.get("DigiKeyPartNumber") or "").strip()
        if returned_dkpn and _normalize_mpn(returned_dkpn) != _normalize_mpn(cleaned_pn):
            return PcnLookupResult(
                status="IDENTITY_MISMATCH",
                message=(
                    f"Rejected PCN payload: returned DigiKeyPartNumber '{returned_dkpn}' "
                    f"does not match requested '{cleaned_pn}'."
                ),
                subscription_confirmed=sub_confirmed,
                retrieved_at=now_utc,
            )

        raw_notices = data.get("ProductChangeNotifications")
        if not isinstance(raw_notices, list) or not raw_notices:
            return PcnLookupResult(
                status="NONE_FOUND",
                message="No Product Change Notifications reported for this component.",
                subscription_confirmed=sub_confirmed,
                retrieved_at=now_utc,
            )

        parsed_notices: List[ProviderChangeNotification] = []
        for item in raw_notices:
            if not isinstance(item, dict):
                continue
            item_dkpn = (item.get("DigiKeyPartNumber") or returned_dkpn or cleaned_pn).strip()
            if item_dkpn and _normalize_mpn(item_dkpn) != _normalize_mpn(cleaned_pn):
                # Never associate unrelated component notices
                continue

            raw_type = item.get("PcnType")
            pub_dt = _parse_digikey_datetime(item.get("PcnChangeDate"))
            desc = item.get("PcnDescription")
            link = sanitize_external_url(item.get("PcnLink"))
            notice_id = (
                f"{item.get('PcnTypeId')}-{pub_dt.date().isoformat()}"
                if item.get("PcnTypeId") and pub_dt
                else (str(item.get("PcnTypeId")) if item.get("PcnTypeId") is not None else None)
            )
            parsed_notices.append(
                ProviderChangeNotification(
                    notification_id=notice_id,
                    notification_type=_normalize_pcn_category(raw_type),
                    raw_notification_type=raw_type,
                    manufacturer=expected_manufacturer,
                    affected_mpn=expected_mpn or item_dkpn,
                    digikey_part_number=item_dkpn,
                    publication_date=pub_dt,
                    description=desc,
                    notification_url=link,
                    source_provider="digikey",
                    retrieved_at=now_utc,
                    verification_status="VERIFIED",
                )
            )

        if not parsed_notices:
            return PcnLookupResult(
                status="IDENTITY_MISMATCH",
                message="All returned PCN records failed part-number verification and were discarded.",
                subscription_confirmed=sub_confirmed,
                retrieved_at=now_utc,
            )

        return PcnLookupResult(
            status="SUPPORTED_AVAILABLE",
            message=f"{len(parsed_notices)} DigiKey PCN record(s) retrieved transiently.",
            notifications=parsed_notices,
            subscription_confirmed=sub_confirmed,
            retrieved_at=now_utc,
        )
