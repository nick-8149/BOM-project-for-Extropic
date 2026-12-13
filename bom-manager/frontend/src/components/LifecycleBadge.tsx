import {
  formatFreshnessDisplay,
  formatProviderLabel,
  formatVerifiedTimestamp,
  isSyntheticProvider,
} from '../utils/lifecycleProvider';

interface LifecycleBadgeProps {
  status?: string | null;
  source?: string | null;
  lookup_status?: string | null;
  verification_status?: string | null;
  is_discontinued?: boolean | null;
  lifecycle_conflict_detected?: boolean | null;
  last_time_buy_date?: string | null;
  freshness_status?: string | null;
  refresh_required?: boolean | null;
  is_cached?: boolean | null;
  is_live_data?: boolean | null;
  retrieved_at?: string | null;
}

export default function LifecycleBadge({
  status,
  source,
  lookup_status,
  verification_status,
  is_discontinued,
  lifecycle_conflict_detected,
  last_time_buy_date,
  freshness_status,
  refresh_required,
  is_cached,
  is_live_data,
  retrieved_at,
}: LifecycleBadgeProps) {
  const normalized = (status || '').toUpperCase().trim();
  const freshnessNorm = (freshness_status || '').toUpperCase().trim();
  const expired = freshnessNorm === 'EXPIRED';

  let styles = 'bg-slate-800 text-slate-400 border border-slate-700'; // Default Gray

  if (!expired) {
    if (normalized === 'ACTIVE') {
      styles = 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'; // Green
    } else if (normalized === 'NRND') {
      styles = 'bg-amber-500/10 text-amber-400 border border-amber-500/20'; // Amber/Yellow
    } else if (normalized === 'EOL' || normalized === 'DEPRECATED') {
      styles = 'bg-orange-500/10 text-orange-400 border border-orange-500/20'; // Orange
    } else if (normalized === 'OBSOLETE') {
      styles = 'bg-red-500/10 text-red-400 border border-red-500/20'; // Red
    }
  }

  const isUnavailable =
    expired ||
    !normalized ||
    ['NOT AVAILABLE', 'UNKNOWN', 'UNAVAILABLE', 'UNRESOLVED', 'NULL'].includes(normalized) ||
    lookup_status === 'NOT_AVAILABLE';

  if (isUnavailable) {
    styles = 'bg-slate-800 text-slate-400 border border-slate-700'; // Gray
  }

  const displayStatus = expired
    ? 'UNAVAILABLE (EXPIRED)'
    : isUnavailable
    ? lookup_status === 'NOT_AVAILABLE'
      ? 'NOT AVAILABLE'
      : 'UNAVAILABLE'
    : status;

  const synthetic = isSyntheticProvider(source);
  const verifiedNorm = (verification_status || '').toUpperCase().trim();
  const isVerifiedReal = verifiedNorm === 'VERIFIED' && !synthetic;

  const hasFreshnessMeta = Boolean(freshness_status) || typeof is_cached === 'boolean';
  const freshness = hasFreshnessMeta
    ? formatFreshnessDisplay(freshness_status, {
        refreshRequired: refresh_required,
        isCached: is_cached,
        isLiveData: is_live_data,
      })
    : null;

  return (
    <div className="inline-flex flex-col gap-1 items-start">
      <span
        className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold uppercase tracking-wider ${styles}`}
      >
        {displayStatus}
      </span>
      <div className="flex items-center gap-1.5 ml-0.5 flex-wrap">
        {source && (
          <span className="text-[9px] text-slate-400 font-bold uppercase tracking-wider">
            {formatProviderLabel(source)}
          </span>
        )}
        {verification_status && (
          <span
            className={`text-[8px] font-bold uppercase px-1 py-0.2 rounded ${
              isVerifiedReal
                ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                : 'bg-slate-800 text-slate-500 border border-slate-700'
            }`}
          >
            {synthetic ? 'Unverified Demo' : verifiedNorm}
          </span>
        )}
        {freshness && (
          <>
            <span className={`text-[8px] font-bold uppercase px-1.5 py-0.2 rounded ${freshness.badgeClass}`}>
              {freshness.label}
            </span>
            {(is_cached !== undefined || is_live_data !== undefined) && (
              <span className="text-[8px] font-mono text-slate-500 uppercase">
                {freshness.sourceModeLabel}
              </span>
            )}
          </>
        )}
        {is_discontinued && isUnavailable && !expired && (
          <span className="text-[8px] text-amber-400/90 font-semibold uppercase">
            Distributor Discontinued
          </span>
        )}
        {lifecycle_conflict_detected && (
          <span className="text-[8px] text-amber-300 font-semibold uppercase bg-amber-500/10 border border-amber-500/20 px-1 rounded">
            Status Conflict
          </span>
        )}
        {last_time_buy_date && !expired && (
          <span className="text-[8px] text-orange-300 font-mono font-semibold uppercase bg-orange-500/10 border border-orange-500/20 px-1 rounded">
            LTB: {last_time_buy_date.slice(0, 10)}
          </span>
        )}
      </div>
      {retrieved_at && (
        <span className="text-[9px] text-slate-500 ml-0.5 font-mono">
          Verified: {formatVerifiedTimestamp(retrieved_at)}
        </span>
      )}
    </div>
  );
}
