import { useState, useEffect } from 'react';
import {
  fetchLifecycleForPart,
  fetchSinglePartProductDetails,
  getTransientVerification,
  type LifecycleLookupResponse,
  type TransientProductEvaluation,
} from '../../api/identityClient';
import { useAuth } from '../../context/AuthContext';
import { Activity, ShieldOff, Clock, CheckCircle, XCircle, HelpCircle, AlertTriangle, RefreshCw, ShieldCheck } from 'lucide-react';
import {
  formatFreshnessDisplay,
  formatLifecycleErrorMessage,
  formatProviderLabel,
  formatVerifiedTimestamp,
} from '../../utils/lifecycleProvider';

interface Props {
  internalPartNumber: string;
  resolvedMpn?: string | null;
  canonicalManufacturer?: string | null;
  lookupAllowed?: boolean;
}

const statusColors: Record<string, string> = {
  ACTIVE: 'text-emerald-400',
  NRND: 'text-amber-400',
  EOL: 'text-orange-400',
  OBSOLETE: 'text-red-400',
  DEPRECATED: 'text-red-400',
  UNKNOWN: 'text-slate-400',
};

const lookupStatusConfig: Record<string, { color: string; icon: typeof CheckCircle; label: string }> = {
  SUCCESS: { color: 'text-emerald-400', icon: CheckCircle, label: 'SUCCESS' },
  BLOCKED: { color: 'text-amber-400', icon: ShieldOff, label: 'BLOCKED' },
  FAILED: { color: 'text-red-400', icon: XCircle, label: 'FAILED' },
  NOT_AVAILABLE: { color: 'text-slate-400', icon: HelpCircle, label: 'DATA UNAVAILABLE' },
  NOT_REQUESTED: { color: 'text-slate-500', icon: HelpCircle, label: 'NOT REQUESTED' },
  PENDING: { color: 'text-blue-400', icon: Clock, label: 'PENDING' },
};

export default function LifecycleStatusCard({
  internalPartNumber,
  resolvedMpn,
  canonicalManufacturer,
  lookupAllowed,
}: Props) {
  const { token } = useAuth();
  const [data, setData] = useState<LifecycleLookupResponse | null>(null);
  const [liveEval, setLiveEval] = useState<TransientProductEvaluation | null>(() =>
    getTransientVerification(internalPartNumber, null, resolvedMpn, canonicalManufacturer)
  );
  const [liveLoading, setLiveLoading] = useState(false);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLiveEval(getTransientVerification(internalPartNumber, null, resolvedMpn, canonicalManufacturer));
    setLiveError(null);
  }, [internalPartNumber, resolvedMpn, canonicalManufacturer]);

  const handleLiveVerify = async () => {
    if (!token || !canonicalManufacturer || liveLoading) return;
    const targetMpn = resolvedMpn || internalPartNumber;
    setLiveLoading(true);
    setLiveError(null);
    try {
      const ev = await fetchSinglePartProductDetails(token, {
        part_number: targetMpn,
        manufacturer: canonicalManufacturer,
        use_product_details_endpoint: false,
      });
      setLiveEval(ev);
    } catch (e: unknown) {
      setLiveError(e instanceof Error ? e.message : 'Live DigiKey verification failed.');
    } finally {
      setLiveLoading(false);
    }
  };

  useEffect(() => {
    if (!token || !internalPartNumber) return;
    setLoading(true);
    fetchLifecycleForPart(token, internalPartNumber)
      .then(setData)
      .catch((err) => setError(err.message || 'Failed to load lifecycle data'))
      .finally(() => setLoading(false));
  }, [token, internalPartNumber]);

  const verifyButton = lookupAllowed && canonicalManufacturer ? (
    <button
      type="button"
      onClick={handleLiveVerify}
      disabled={liveLoading}
      className="mt-2 w-full inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg text-[11px] font-bold bg-emerald-600/90 hover:bg-emerald-500 text-white disabled:opacity-50 cursor-pointer"
    >
      {liveLoading ? (
        <>
          <RefreshCw className="w-3.5 h-3.5 animate-spin" />
          Querying DigiKey V4...
        </>
      ) : (
        <>
          <ShieldCheck className="w-3.5 h-3.5" />
          {liveEval ? 'Refresh via DigiKey V4 (Transient)' : 'Verify Live via DigiKey V4'}
        </>
      )}
    </button>
  ) : null;

  if (liveEval && liveEval.lifecycle_status) {
    const liveStatusColor = statusColors[liveEval.lifecycle_status.toUpperCase()] || 'text-slate-300';
    return (
      <div className="bg-slate-900 border border-emerald-500/30 rounded-xl p-5 space-y-3">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2 text-emerald-400">
            <Activity className="w-4 h-4" />
            <span className="text-xs font-bold uppercase tracking-wider">DigiKey V4 (Live Transient)</span>
          </div>
          <span className="text-[9px] font-bold uppercase px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
            Not Stored in DB
          </span>
        </div>
        <div className="grid grid-cols-2 gap-2.5 text-xs">
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold">Status</div>
            <div className={`text-sm font-bold ${liveStatusColor}`}>{liveEval.lifecycle_status}</div>
          </div>
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold">RoHS</div>
            <div className="text-sm font-semibold text-slate-200">{liveEval.rohs_status || 'Unknown'}</div>
          </div>
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold">Stock / Price</div>
            <div className="text-xs text-slate-200 font-mono">
              {liveEval.available_stock ?? 'Unknown'} {liveEval.unit_price ? `• ${liveEval.unit_price} ${liveEval.currency || ''}` : ''}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold">EOL / LTB</div>
            <div className="text-xs text-slate-300 font-mono">
              {liveEval.eol_date ? liveEval.eol_date.slice(0, 10) : liveEval.last_time_buy_date ? `LTB ${liveEval.last_time_buy_date.slice(0, 10)}` : 'Not provided'}
            </div>
          </div>
        </div>
        {liveEval.retrieved_at && (
          <div className="text-[10px] text-slate-500 flex items-center gap-1 pt-1 border-t border-slate-800">
            <Clock className="w-3 h-3" />
            Verified live: {formatVerifiedTimestamp(liveEval.retrieved_at)}
          </div>
        )}
        {verifyButton}
      </div>
    );
  }

  if (loading) {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 animate-pulse">
        <div className="h-4 w-24 bg-slate-800 rounded mb-3" />
        <div className="h-6 w-32 bg-slate-800 rounded" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-2">
        <div className="flex items-center gap-2 text-slate-400">
          <Activity className="w-4 h-4" />
          <span className="text-xs font-bold uppercase tracking-wider">Lifecycle</span>
        </div>
        <div className="text-sm text-slate-400">No cached lifecycle record in DB yet.</div>
        {liveError && <div className="text-[11px] text-red-400">{formatLifecycleErrorMessage(liveError)}</div>}
        {verifyButton}
      </div>
    );
  }

  if (!data) return null;

  const lookupCfg = lookupStatusConfig[data.lookup_status] || lookupStatusConfig.NOT_REQUESTED;
  const LookupIcon = lookupCfg.icon;
  const freshness = formatFreshnessDisplay(data.freshness_status, {
    refreshRequired: data.refresh_required,
    isCached: data.is_cached,
    isLiveData: data.is_live_data,
  });

  // BLOCKED or FAILED — show reason & freshness notice
  if (data.lookup_status === 'BLOCKED' || data.lookup_status === 'FAILED') {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-slate-400">
            <Activity className="w-4 h-4" />
            <span className="text-xs font-bold uppercase tracking-wider">Lifecycle</span>
          </div>
          {data.source && (
            <span className="text-[10px] text-slate-400 font-semibold">
              {formatProviderLabel(data.source)}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <LookupIcon className={`w-5 h-5 ${lookupCfg.color}`} />
          <span className={`text-sm font-bold ${lookupCfg.color}`}>{lookupCfg.label}</span>
        </div>
        {data.reason && (
          <p className="text-xs text-slate-400 bg-slate-950 p-3 rounded-lg border border-slate-800">
            {data.lookup_status === 'FAILED'
              ? formatLifecycleErrorMessage(data.reason)
              : data.reason}
          </p>
        )}
      </div>
    );
  }

  // Expired cache or NOT_AVAILABLE — refuse to display stale/expired data as current truth
  if (data.retention_expired || data.data_unavailable || data.lookup_status === 'NOT_AVAILABLE') {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-slate-400">
            <Activity className="w-4 h-4" />
            <span className="text-xs font-bold uppercase tracking-wider">Lifecycle</span>
          </div>
          <div className="flex items-center gap-1.5">
            {data.source && (
              <span className="text-[10px] text-slate-400 font-semibold">
                {formatProviderLabel(data.source)}
              </span>
            )}
            <span className={`text-[9px] font-bold uppercase px-1.5 py-0.5 rounded ${freshness.badgeClass}`}>
              {freshness.label}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2 text-amber-400">
          <AlertTriangle className="w-5 h-5" />
          <span className="text-sm font-bold">
            {data.retention_expired ? 'Data Unavailable (Cache Expired)' : 'Data Unavailable'}
          </span>
        </div>

        <p className="text-xs text-slate-400 bg-slate-950 p-3 rounded-lg border border-slate-800">
          {data.freshness_reason || data.reason || 'Fresh lifecycle verification required before relying on this component.'}
        </p>

        {data.retrieved_at && (
          <div className="text-[10px] text-slate-500 flex items-center gap-1 pt-1 border-t border-slate-800">
            <Clock className="w-3 h-3" />
            Last verified: {formatVerifiedTimestamp(data.retrieved_at)} ({freshness.sourceModeLabel})
          </div>
        )}
      </div>
    );
  }

  // SUCCESS — show lifecycle details + clear source, cached/live mode, freshness, and UTC timestamp
  if (data.lookup_status === 'SUCCESS' && data.lifecycle) {
    const lc = data.lifecycle;
    const statusColor = statusColors[lc.lifecycle_status?.toUpperCase() || 'UNKNOWN'] || 'text-slate-400';

    return (
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2 text-slate-400">
            <Activity className="w-4 h-4" />
            <span className="text-xs font-bold uppercase tracking-wider">Lifecycle</span>
          </div>
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-[10px] text-slate-300 font-semibold">
              {formatProviderLabel(data.source)}
            </span>
            {data.verification_status && (
              <span className="text-[9px] text-slate-500 font-mono uppercase">
                ({data.verification_status})
              </span>
            )}
            <span className={`text-[9px] font-bold uppercase px-1.5 py-0.5 rounded ${freshness.badgeClass}`}>
              {freshness.label}
            </span>
          </div>
        </div>

        {freshness.refreshRequired && (
          <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/20 text-[11px] text-amber-300 flex items-center gap-2">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-amber-400" />
            <span>
              {data.freshness_reason || 'Cached lifecycle record is stale and requires refresh — not live data.'}
            </span>
          </div>
        )}

        <div className="grid grid-cols-2 gap-3">
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold mb-1">Status</div>
            <div className={`text-sm font-bold ${statusColor}`}>
              {lc.lifecycle_status || 'UNKNOWN'}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold mb-1">Availability</div>
            <div className="text-sm font-semibold text-slate-200">
              {lc.availability_status || '—'}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold mb-1">Obsolete</div>
            <div className="text-sm text-slate-300">
              {lc.is_obsolete === null ? '—' : lc.is_obsolete ? 'YES' : 'NO'}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold mb-1">Discontinued</div>
            <div className="text-sm text-slate-300">
              {lc.is_discontinued === null ? '—' : lc.is_discontinued ? 'YES' : 'NO'}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold mb-1">EOL Date</div>
            <div className="text-xs text-slate-300 font-mono">
              {lc.end_of_life_date ? lc.end_of_life_date.slice(0, 10) : 'Not provided by provider'}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-slate-500 uppercase font-semibold mb-1">Last Time Buy / Ship</div>
            <div className="text-xs text-slate-300 font-mono">
              {lc.last_time_buy_date
                ? `LTB ${lc.last_time_buy_date.slice(0, 10)}`
                : lc.last_ship_date
                ? `Ship ${lc.last_ship_date.slice(0, 10)}`
                : 'Not provided by provider'}
            </div>
          </div>
        </div>

        <div className="text-[10px] text-slate-500 flex items-center justify-between gap-2 pt-2 border-t border-slate-800 flex-wrap">
          <span className="flex items-center gap-1">
            <Clock className="w-3 h-3" />
            Last verified: {formatVerifiedTimestamp(data.retrieved_at)}
          </span>
          <span className="font-mono uppercase text-slate-400">{freshness.sourceModeLabel}</span>
        </div>
        {liveError && <div className="text-[11px] text-red-400">{formatLifecycleErrorMessage(liveError)}</div>}
        {verifyButton}
      </div>
    );
  }

  // NOT_REQUESTED or other
  return (
    <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
      <div className="flex items-center gap-2 text-slate-400">
        <Activity className="w-4 h-4" />
        <span className="text-xs font-bold uppercase tracking-wider">Lifecycle</span>
      </div>
      <div className="flex items-center gap-2">
        <LookupIcon className={`w-5 h-5 ${lookupCfg.color}`} />
        <span className={`text-sm font-semibold ${lookupCfg.color}`}>{lookupCfg.label}</span>
      </div>
    </div>
  );
}
