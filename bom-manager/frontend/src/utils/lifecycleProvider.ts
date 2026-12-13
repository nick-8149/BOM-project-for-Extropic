/**
 * Centralized lifecycle provider display, telemetry, quota, and error helpers.
 * Keeps UI labels strictly separated from verification trust decisions made by the backend.
 */

import type {
  BatchLifecycleSummary,
  FreshnessStatus,
  LifecycleProviderInfo,
  ProviderRateLimitState,
  StockAvailabilityStatus,
} from '../api/identityClient';

export function normalizeProviderKey(provider?: string | null): string {
  return (provider || '').trim().toLowerCase();
}

/**
 * Map a raw provider identifier to a user-facing label without implying verification.
 */
export function formatProviderLabel(provider?: string | null): string {
  const key = normalizeProviderKey(provider);
  switch (key) {
    case 'digikey':
      return 'DigiKey';
    case 'nexar':
      return 'Nexar';
    case 'mock':
      return 'Mock / Test Data';
    case 'seed':
    case 'seed/demo':
    case 'catalog_seed_unverified':
      return 'Seed Data';
    case 'demo':
      return 'Demo Data';
    case 'unresolved':
      return 'Unresolved';
    case '':
    case 'unknown':
    case 'null':
      return 'Unknown Source';
    default:
      return 'Unknown Source';
  }
}

export function isSyntheticProvider(provider?: string | null): boolean {
  const key = normalizeProviderKey(provider);
  return (
    key === 'mock' ||
    key === 'seed' ||
    key === 'seed/demo' ||
    key === 'catalog_seed_unverified' ||
    key === 'demo'
  );
}

export interface ProviderStatusSummary {
  activeKey: string;
  displayName: string;
  isLiveProvider: boolean;
  isConfigured: boolean;
  missingCredentials: boolean;
}

/**
 * Interpret provider configuration status with backward compatibility for legacy API payloads.
 */
export function getProviderStatusSummary(info?: LifecycleProviderInfo | null): ProviderStatusSummary {
  const activeKey = normalizeProviderKey(info?.active_provider);
  const displayName =
    info?.provider_display_name || formatProviderLabel(info?.active_provider);

  const isLiveProvider =
    typeof info?.is_live_provider_active === 'boolean'
      ? info.is_live_provider_active
      : Boolean(info?.is_nexar_active || info?.is_digikey_active || activeKey === 'nexar' || activeKey === 'digikey');

  let isConfigured = true;
  if (typeof info?.provider_configured === 'boolean') {
    isConfigured = info.provider_configured;
  } else if (activeKey === 'digikey' && typeof info?.digikey_configured === 'boolean') {
    isConfigured = info.digikey_configured;
  } else if (activeKey === 'nexar' || info?.is_nexar_active) {
    isConfigured = Boolean(info?.nexar_configured);
  }

  return {
    activeKey,
    displayName,
    isLiveProvider,
    isConfigured,
    missingCredentials: isLiveProvider && !isConfigured,
  };
}

/**
 * Total outbound live API lookups in a batch summary (database hits excluded).
 */
export function getLiveApiCallCount(summary?: BatchLifecycleSummary | null): number {
  if (!summary) return 0;
  if (typeof summary.actual_provider_requests === 'number') {
    return summary.actual_provider_requests;
  }
  return (summary.actual_digikey_requests || 0) + (summary.actual_nexar_requests || 0);
}

export interface ExecutionTypeDisplay {
  label: string;
  badgeClass: string;
  isLiveRequest: boolean;
}

export function getExecutionTypeDisplay(executionType?: string | null): ExecutionTypeDisplay {
  const exec = (executionType || 'UNKNOWN').trim().toUpperCase();
  switch (exec) {
    case 'DATABASE_HIT':
      return {
        label: 'DATABASE_HIT',
        badgeClass: 'bg-emerald-500/20 text-emerald-300',
        isLiveRequest: false,
      };
    case 'BLOCKED_BY_GATEKEEPER':
      return {
        label: 'BLOCKED_BY_GATEKEEPER',
        badgeClass: 'bg-amber-500/20 text-amber-300',
        isLiveRequest: false,
      };
    case 'ACTUAL_DIGIKEY_REQUEST':
      return {
        label: 'ACTUAL_DIGIKEY_REQUEST',
        badgeClass: 'bg-blue-500/20 text-blue-300',
        isLiveRequest: true,
      };
    case 'ACTUAL_NEXAR_REQUEST':
      return {
        label: 'ACTUAL_NEXAR_REQUEST',
        badgeClass: 'bg-blue-500/20 text-blue-300',
        isLiveRequest: true,
      };
    case 'ACTUAL_PROVIDER_REQUEST':
      return {
        label: 'ACTUAL_PROVIDER_REQUEST',
        badgeClass: 'bg-blue-500/20 text-blue-300',
        isLiveRequest: true,
      };
    case 'MOCK_RESULT':
      return {
        label: 'MOCK_RESULT',
        badgeClass: 'bg-purple-500/20 text-purple-300',
        isLiveRequest: false,
      };
    case 'NOT_AVAILABLE_IN_DB':
      return {
        label: 'NOT_AVAILABLE_IN_DB',
        badgeClass: 'bg-slate-800 text-slate-300',
        isLiveRequest: false,
      };
    case 'FAILED':
      return {
        label: 'FAILED',
        badgeClass: 'bg-red-500/20 text-red-300',
        isLiveRequest: false,
      };
    default:
      return {
        label: exec,
        badgeClass: 'bg-slate-800 text-slate-400',
        isLiveRequest: false,
      };
  }
}

export interface FormattedQuotaDisplay {
  hasObservedHeaders: boolean;
  limitText: string;
  remainingText: string;
  isExhausted: boolean;
  scopeLabel: string;
}

/**
 * Format rate-limit telemetry safely. Never fabricates quota numbers before headers arrive.
 */
export function formatQuotaSummary(
  rateLimit?: ProviderRateLimitState | null,
  counterScope?: string | null
): FormattedQuotaDisplay {
  const scopeLabel =
    counterScope === 'process_local' || !counterScope
      ? 'Process-local counter (not account-wide)'
      : counterScope;

  if (!rateLimit) {
    return {
      hasObservedHeaders: false,
      limitText: 'Not Available',
      remainingText: 'Unknown',
      isExhausted: false,
      scopeLabel,
    };
  }

  const hasLimit = typeof rateLimit.daily_limit === 'number';
  const hasRemaining = typeof rateLimit.daily_remaining === 'number';
  const isExhausted = Boolean(
    rateLimit.daily_quota_exhausted || (hasRemaining && (rateLimit.daily_remaining as number) <= 0)
  );

  return {
    hasObservedHeaders: hasLimit || hasRemaining,
    limitText: hasLimit ? String(rateLimit.daily_limit) : 'Not Available',
    remainingText: hasRemaining ? String(rateLimit.daily_remaining) : 'Unknown',
    isExhausted,
    scopeLabel,
  };
}

/**
 * Map backend error categories / messages into concise user-facing feedback
 * without leaking tokens, credentials, or stack traces.
 */
export function formatLifecycleErrorMessage(
  rawMessage?: string | null,
  errorCategory?: string | null
): string {
  const category = (errorCategory || '').trim().toLowerCase();
  const scrubbed = (rawMessage || '')
    .replace(/(Bearer\s+)[A-Za-z0-9._\-+/=]+/gi, '$1[REDACTED]')
    .replace(/(client_secret|client_id|access_token)=([^\s&]+)/gi, '$1=[REDACTED]')
    .trim();

  switch (category) {
    case 'configuration':
      return 'Lifecycle provider credentials are missing or not configured on the server.';
    case 'authentication':
      return 'Provider authentication or authorization failed (check API credentials or permissions).';
    case 'quota_exhausted':
      return 'Daily provider API quota is exhausted. Outbound calls were halted to protect quota; do not retry automatically.';
    case 'rate_limit':
      return 'Provider rate limit exceeded. Wait before retrying.';
    case 'client_error':
      return 'Provider rejected the lookup request as invalid.';
    case 'timeout':
      return 'Provider request timed out before returning a response.';
    case 'network':
      return 'Network error while communicating with the lifecycle provider.';
    case 'server_error':
      return 'Lifecycle provider returned a temporary server error.';
    case 'invalid_response':
      return 'Lifecycle provider returned a malformed or unreadable response.';
    case 'not_found':
      return 'No verified exact product match found from the active provider.';
    default:
      return scrubbed || 'Lifecycle lookup did not return verified data.';
  }
}

export interface FreshnessDisplay {
  status: FreshnessStatus;
  label: string;
  badgeClass: string;
  sourceModeLabel: string;
  isUnavailable: boolean;
  refreshRequired: boolean;
}

/**
 * Format provider-neutral freshness state for UI badges without conflating
 * cache age with component obsolescence or presenting stale cache as live API data.
 */
export function formatFreshnessDisplay(
  freshnessStatus?: string | null,
  options?: {
    refreshRequired?: boolean | null;
    isCached?: boolean | null;
    isLiveData?: boolean | null;
  }
): FreshnessDisplay {
  const norm = ((freshnessStatus || 'UNKNOWN').trim().toUpperCase() as FreshnessStatus);
  const refreshRequired = Boolean(options?.refreshRequired);
  const sourceModeLabel = options?.isLiveData
    ? 'Live API'
    : options?.isCached
    ? 'Cached'
    : 'Not Cached';

  switch (norm) {
    case 'FRESH':
      return {
        status: 'FRESH',
        label: refreshRequired ? 'Fresh • Refresh Advised' : 'Fresh',
        badgeClass: 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20',
        sourceModeLabel,
        isUnavailable: false,
        refreshRequired,
      };
    case 'STALE':
      return {
        status: 'STALE',
        label: 'Stale • Refresh Required',
        badgeClass: 'bg-amber-500/10 text-amber-400 border border-amber-500/25',
        sourceModeLabel: options?.isLiveData ? 'Live API' : 'Cached (Stale)',
        isUnavailable: false,
        refreshRequired: true,
      };
    case 'EXPIRED':
      return {
        status: 'EXPIRED',
        label: 'Expired • Refresh Required',
        badgeClass: 'bg-red-500/10 text-red-400 border border-red-500/25',
        sourceModeLabel: 'Expired Cache',
        isUnavailable: true,
        refreshRequired: true,
      };
    case 'HISTORICAL':
      return {
        status: 'HISTORICAL',
        label: 'Historical — Not Recently Verified',
        badgeClass: 'bg-slate-800/80 text-amber-300 border border-amber-500/25',
        sourceModeLabel: 'Historical Record',
        isUnavailable: false,
        refreshRequired: true,
      };
    default:
      return {
        status: 'UNKNOWN',
        label: refreshRequired ? 'Age Unknown • Refresh' : 'Unknown',
        badgeClass: 'bg-slate-800 text-slate-400 border border-slate-700',
        sourceModeLabel,
        isUnavailable: false,
        refreshRequired,
      };
  }
}

export interface StockDisplayInfo {
  status: StockAvailabilityStatus;
  label: string;
  badgeClass: string;
}

export function formatStockAvailabilityDisplay(
  stockStatus?: StockAvailabilityStatus | string | null,
  availableStock?: number | null,
  shortageQuantity?: number | null
): StockDisplayInfo {
  const norm = ((stockStatus || 'UNKNOWN').trim().toUpperCase() as StockAvailabilityStatus);
  switch (norm) {
    case 'IN_STOCK':
      return {
        status: 'IN_STOCK',
        label: availableStock !== null && availableStock !== undefined ? `In Stock (${availableStock})` : 'In Stock',
        badgeClass: 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/25',
      };
    case 'OUT_OF_STOCK':
      return {
        status: 'OUT_OF_STOCK',
        label: 'Out of Stock (0)',
        badgeClass: 'bg-red-500/10 text-red-400 border border-red-500/25',
      };
    case 'INSUFFICIENT_STOCK':
      return {
        status: 'INSUFFICIENT_STOCK',
        label:
          shortageQuantity && shortageQuantity > 0
            ? `Shortage (-${shortageQuantity})`
            : 'Insufficient Stock',
        badgeClass: 'bg-amber-500/10 text-amber-300 border border-amber-500/25',
      };
    default:
      return {
        status: 'UNKNOWN',
        label: 'Unknown Stock',
        badgeClass: 'bg-slate-800 text-slate-400 border border-slate-700',
      };
  }
}

export function isSafeHttpUrl(url?: string | null): boolean {
  if (!url || typeof url !== 'string') return false;
  try {
    const parsed = new URL(url.trim());
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

export function formatVerifiedTimestamp(isoTimestamp?: string | null): string {
  if (!isoTimestamp) return 'Not yet verified';
  const parsed = new Date(isoTimestamp);
  if (Number.isNaN(parsed.getTime())) return 'Unknown timestamp';
  return parsed.toISOString().replace('T', ' ').slice(0, 16) + ' UTC';
}
