import { useState, useEffect } from 'react';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { Calendar, AlertTriangle, ShieldAlert, Lock, HelpCircle, Layers, Info, ShieldCheck, RefreshCw } from 'lucide-react';
import { Link } from 'react-router-dom';
import LifecycleBadge from '../components/LifecycleBadge';
import {
  fetchSinglePartProductDetails,
  getTransientVerification,
  type TransientProductEvaluation,
} from '../api/identityClient';
import { formatLifecycleErrorMessage } from '../utils/lifecycleProvider';
import { reconcileLifecycleRowsAndSummary } from '../utils/sessionReconciliation';

interface LifecycleSummaryMetrics {
  total_bom_items: number;
  verified_count: number;
  verified_unknown_count?: number;
  digikey_count: number;
  historical_nexar_count: number;
  unknown_unverified_count: number;
  blocked_identity_count: number;
  obsolete_count: number;
  nrnd_count: number;
  eol_count: number;
  active_count: number;
  near_eol_count: number;
  coverage_pct: number;
}

interface BOMLifecycleRow {
  bom_item_id: string;
  bom_id: string;
  bom_name: string | null;
  serial_number: number;
  part_number: string;
  resolved_mpn?: string | null;
  canonical_manufacturer?: string | null;
  description: string | null;
  manufacturer: string | null;
  quantity?: number | null;
  matched_part_id: string | null;
  identity_status: string;
  identity_lookup_allowed: boolean;
  lifecycle_status: string;
  source: string | null;
  lookup_status: string;
  verification_status: string;
  freshness_status: string;
  is_historical_evidence: boolean;
  eol_date: string | null;
  years_to_eol: number | null;
  retrieved_at: string | null;
}

interface BOMLifecycleSummaryResponse {
  summary: LifecycleSummaryMetrics;
  items: BOMLifecycleRow[];
}

export default function LifecyclePage() {
  const { token } = useAuth();
  const [data, setData] = useState<BOMLifecycleSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [filterMode, setFilterMode] = useState<'ALL' | 'AT_RISK' | 'UNKNOWN' | 'BLOCKED' | 'HISTORICAL'>('ALL');
  const [search, setSearch] = useState('');
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [verifyError, setVerifyError] = useState<string | null>(null);
  const [transientByRow, setTransientByRow] = useState<Record<string, TransientProductEvaluation>>({});

  useEffect(() => {
    apiRequest<BOMLifecycleSummaryResponse>('/api/v1/lifecycle/bom-summary', { token })
      .then(setData)
      .catch((e) => console.error('Lifecycle load error:', e))
      .finally(() => setLoading(false));
  }, [token]);

  const handleVerifyRow = async (r: BOMLifecycleRow) => {
    if (!token || verifyingId) return;
    const mfr = r.canonical_manufacturer || r.manufacturer || '';
    const mpn = r.resolved_mpn || r.part_number;
    if (!mfr || !mpn) return;
    setVerifyingId(r.bom_item_id);
    setVerifyError(null);
    try {
      const ev = await fetchSinglePartProductDetails(token, {
        part_number: mpn,
        manufacturer: mfr,
        required_quantity: r.quantity !== null && r.quantity !== undefined && r.quantity > 0 ? r.quantity : null,
        quantity_missing: r.quantity === null || r.quantity === undefined,
        bom_item_id: r.bom_item_id,
        use_product_details_endpoint: false,
      });
      setTransientByRow((prev) => ({ ...prev, [r.bom_item_id]: ev }));
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Live DigiKey verification failed.';
      setVerifyError(formatLifecycleErrorMessage(msg));
    } finally {
      setVerifyingId(null);
    }
  };

  const { rows, summary } = reconcileLifecycleRowsAndSummary(data?.items || [], (r) => {
    return (
      transientByRow[r.bom_item_id] ||
      getTransientVerification(
        r.part_number,
        r.bom_item_id,
        r.resolved_mpn,
        r.canonical_manufacturer || r.manufacturer
      )
    );
  });

  const filtered = rows.filter((row) => {
    const q = search.trim().toLowerCase();
    if (
      q &&
      !row.part_number.toLowerCase().includes(q) &&
      !(row.description || '').toLowerCase().includes(q) &&
      !(row.manufacturer || '').toLowerCase().includes(q)
    ) {
      return false;
    }
    if (filterMode === 'AT_RISK') {
      return ['OBSOLETE', 'NRND', 'EOL', 'DEPRECATED'].includes(row.lifecycle_status) || (row.years_to_eol !== null && row.years_to_eol <= 2.0);
    }
    if (filterMode === 'UNKNOWN') {
      return row.lifecycle_status === 'UNKNOWN' || row.lookup_status !== 'SUCCESS';
    }
    if (filterMode === 'BLOCKED') {
      return !row.identity_lookup_allowed;
    }
    if (filterMode === 'HISTORICAL') {
      return row.is_historical_evidence;
    }
    return true;
  });

  return (
    <div className="space-y-8 animate-fadeIn">
      {/* Header */}
      <div className="pb-5 border-b border-slate-800/80 space-y-1">
        <h1 className="text-3xl font-extrabold tracking-tight bg-gradient-to-r from-white via-slate-100 to-slate-400 bg-clip-text text-transparent flex items-center gap-3">
          <ShieldAlert className="w-8 h-8 text-blue-500 glow-blue rounded" />
          Lifecycle &amp; EOL Forecast
        </h1>
        <p className="text-slate-400 text-sm font-medium">
          Verified lifecycle coverage across your BOM items. Missing, blocked, or unverified statuses are explicitly labeled Unknown and never assumed Active.
        </p>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
        <div className="glass-panel rounded-xl p-4 flex items-center gap-3">
          <div className="p-3 bg-blue-500/10 text-blue-400 rounded-xl border border-blue-500/20">
            <Info className="w-5 h-5" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{summary?.verified_count ?? 0} / {summary?.total_bom_items ?? 0}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">
              Verified Coverage ({summary?.coverage_pct ?? 0}%)
            </div>
            <div className="text-[10px] text-slate-500 mt-0.5">
              DigiKey (Session): {summary.digikey_count} • Hist. Nexar: {summary.historical_nexar_count}
            </div>
            <div className="text-[10px] text-emerald-400/90 mt-0.5">
              Fresh Live: {summary.fresh_count} • Active: {summary.active_count}
            </div>
          </div>
        </div>

        <div className="glass-panel rounded-xl p-4 flex items-center gap-3">
          <div className="p-3 bg-slate-500/10 text-slate-300 rounded-xl border border-slate-700/40">
            <HelpCircle className="w-5 h-5" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{summary?.unknown_unverified_count ?? 0}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">Unknown / Unverified</div>
            {(summary.verified_unknown_count ?? 0) > 0 && (
              <div className="text-[10px] text-slate-500 mt-0.5">
                +{summary.verified_unknown_count} provider UNKNOWN
              </div>
            )}
          </div>
        </div>

        <div className="glass-panel rounded-xl p-4 flex items-center gap-3">
          <div className="p-3 bg-amber-500/10 text-amber-400 rounded-xl border border-amber-500/20">
            <Lock className="w-5 h-5" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{summary?.blocked_identity_count ?? 0}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">Blocked Identities</div>
          </div>
        </div>

        <div className="glass-panel rounded-xl p-4 flex items-center gap-3">
          <div className="p-3 bg-red-500/10 text-red-400 rounded-xl border border-red-500/20">
            <ShieldAlert className="w-5 h-5" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{(summary?.obsolete_count ?? 0) + (summary?.eol_count ?? 0)}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">Obsolete / EOL</div>
          </div>
        </div>

        <div className="glass-panel rounded-xl p-4 flex items-center gap-3">
          <div className="p-3 bg-orange-500/10 text-orange-400 rounded-xl border border-orange-500/20">
            <Calendar className="w-5 h-5" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{summary?.nrnd_count ?? 0}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">NRND ({summary?.near_eol_count ?? 0} Near EOL)</div>
          </div>
        </div>
      </div>

      {/* Coverage Warning Notice */}
      {summary.total_bom_items > 0 && summary.verified_count < summary.total_bom_items && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-200 text-xs flex items-start gap-3">
          <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400 mt-0.5" />
          <div>
            <strong>Lifecycle Verification Incomplete:</strong> {summary.unknown_unverified_count} of {summary.total_bom_items} BOM lines remain{' '}
            <strong>UNKNOWN / UNVERIFIED</strong> ({summary.blocked_identity_count} blocked by unresolved identity/IPN-to-MPN mapping;{' '}
            {summary.digikey_count} DigiKey live session + {summary.historical_nexar_count} historical Nexar baseline). Unknown statuses are{' '}
            <strong>not</strong> stable or Active.
          </div>
        </div>
      )}

      {verifyError && (
        <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-400 text-xs flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{verifyError}</span>
        </div>
      )}

      {/* Main BOM Lifecycle Table */}
      <div className="glass-panel rounded-2xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-800/60">
          <div className="flex items-center gap-2">
            <Layers className="w-5 h-5 text-slate-500" />
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
              BOM Lifecycle &amp; EOL Evidence ({filtered.length} of {rows.length})
            </h3>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter PN, description, manufacturer..."
              className="bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-blue-500"
            />
            {(['ALL', 'AT_RISK', 'UNKNOWN', 'BLOCKED', 'HISTORICAL'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setFilterMode(mode)}
                className={`px-2.5 py-1.5 rounded-lg text-[10px] font-bold uppercase tracking-wider transition-colors cursor-pointer ${
                  filterMode === mode
                    ? 'bg-blue-600 text-white'
                    : 'bg-slate-950 text-slate-400 border border-slate-800 hover:text-slate-200'
                }`}
              >
                {mode === 'AT_RISK' ? 'Obsolete/NRND/EOL' : mode === 'HISTORICAL' ? 'Historical Nexar' : mode}
              </button>
            ))}
          </div>
        </div>

        {loading ? (
          <div className="grid grid-cols-1 gap-4">
            <div className="h-10 w-full shimmer-bg rounded" />
            <div className="h-10 w-full shimmer-bg rounded" />
          </div>
        ) : filtered.length === 0 ? (
          <div className="text-slate-500 text-xs italic text-center py-12">
            No BOM lifecycle records match the current filter.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-800 text-[10px] uppercase font-bold text-slate-500 tracking-wider">
                  <th className="pb-3 pl-3">Line #</th>
                  <th className="pb-3">Part Number</th>
                  <th className="pb-3">Description</th>
                  <th className="pb-3">Identity Gate</th>
                  <th className="pb-3">Lifecycle &amp; Provenance</th>
                  <th className="pb-3">Freshness</th>
                  <th className="pb-3">EOL Date / Remaining</th>
                  <th className="pb-3 pr-3 text-right">Live Verify</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/40 text-xs text-slate-300">
                {filtered.map((r) => {
                  const hasLiveDk = r.has_live_digikey;
                  const effectiveStatus = r.lifecycle_status;
                  const effectiveSource = r.source;
                  const effectiveLookupStatus = r.lookup_status;
                  const effectiveFreshness = r.freshness_status;
                  const effectiveRetrievedAt = r.retrieved_at;
                  const effectiveEol = r.eol_date;
                  return (
                  <tr key={r.bom_item_id} className="hover:bg-slate-850/30 transition-colors duration-150">
                    <td className="py-3 pl-3 text-slate-500">{r.serial_number}</td>
                    <td className="py-3 font-mono font-bold text-slate-200">
                      {r.matched_part_id ? (
                        <Link to={`/parts/${r.matched_part_id}`} className="text-blue-400 hover:text-blue-300 hover:underline">
                          {r.part_number}
                        </Link>
                      ) : (
                        r.part_number
                      )}
                    </td>
                    <td className="py-3 text-slate-400 max-w-[200px] truncate" title={r.description || ''}>
                      {r.description || '—'}
                    </td>
                    <td className="py-3">
                      <span className={`text-[10px] px-2 py-0.5 rounded font-semibold border ${
                        r.identity_lookup_allowed
                          ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                          : 'bg-amber-500/10 text-amber-400 border-amber-500/20'
                      }`}>
                        {r.identity_status.replace(/_/g, ' ')}
                      </span>
                    </td>
                    <td className="py-3">
                      <LifecycleBadge
                        status={effectiveStatus}
                        source={effectiveSource}
                        lookup_status={effectiveLookupStatus}
                        verification_status={r.verification_status}
                        freshness_status={effectiveFreshness}
                        is_live_data={hasLiveDk}
                        retrieved_at={effectiveRetrievedAt}
                      />
                    </td>
                    <td className="py-3 text-[11px] text-slate-400">
                      {hasLiveDk
                        ? 'DigiKey V4 (Transient Live)'
                        : r.is_historical_evidence
                        ? 'Historical Nexar Baseline'
                        : r.source === 'digikey' && r.lookup_status === 'SUCCESS'
                        ? `DigiKey (${r.freshness_status})`
                        : 'Unverified / No Evidence'}
                    </td>
                    <td className="py-3 text-slate-400 font-medium">
                      {effectiveEol ? (
                        <span>
                          {effectiveEol.slice(0, 10)}{' '}
                          {!hasLiveDk && r.years_to_eol !== null ? `(${r.years_to_eol} yrs)` : ''}
                        </span>
                      ) : (
                        <span className="text-slate-500 italic">Not provided</span>
                      )}
                    </td>
                    <td className="py-3 pr-3 text-right">
                      {r.identity_lookup_allowed ? (
                        <button
                          type="button"
                          onClick={() => handleVerifyRow(r)}
                          disabled={verifyingId !== null}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/40 text-emerald-300 border border-emerald-500/30 text-[10px] font-bold cursor-pointer disabled:opacity-50"
                        >
                          {verifyingId === r.bom_item_id ? (
                            <>
                              <RefreshCw className="w-3 h-3 animate-spin" />
                              Checking...
                            </>
                          ) : (
                            <>
                              <ShieldCheck className="w-3 h-3" />
                              {hasLiveDk ? 'Refresh DigiKey' : 'Verify DigiKey'}
                            </>
                          )}
                        </button>
                      ) : (
                        <span className="text-[10px] text-slate-600">Blocked</span>
                      )}
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
