import { useState, useEffect, Fragment } from 'react';
import { useParams, Link } from 'react-router-dom';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { 
  ArrowLeft, CheckCircle2, AlertTriangle, HelpCircle, XCircle, Search, Layers, ClipboardList,
  ShieldCheck, RefreshCw, Database, Lock, Zap, ChevronDown, ChevronUp, Package, DollarSign, ExternalLink, FileText
} from 'lucide-react';
import { 
  triggerBatchLifecycleIncremental, 
  fetchBomProductInfo,
  fetchSinglePartProductDetails,
  getLifecycleProviderInfo,
  getTransientVerification,
  type BatchLifecycleResponse, 
  type LifecycleProviderInfo,
  type TransientBOMProductReport,
  type TransientProductEvaluation
} from '../api/identityClient';
import {
  formatFreshnessDisplay,
  formatLifecycleErrorMessage,
  formatProviderLabel,
  formatQuotaSummary,
  formatStockAvailabilityDisplay,
  formatVerifiedTimestamp,
  getExecutionTypeDisplay,
  getLiveApiCallCount,
  getProviderStatusSummary,
  isSafeHttpUrl,
} from '../utils/lifecycleProvider';
import LifecycleBadge from '../components/LifecycleBadge';

interface BOMHeader {
  id: string;
  name: string;
  filename: string;
  status: string;
  total_items: number;
  matched_items: number;
  unmatched_items: number;
  review_items: number;
  uploaded_at: string;
}

interface BOMItem {
  id: string;
  serial_number: number;
  original_part_number: string;
  original_manufacturer: string;
  original_supplier: string;
  original_description: string;
  quantity: number | null;
  validation_status: string;
  confidence_score: number;
  matched_part_id: string | null;
  suggested_part_number: string | null;
  action_taken: string | null;
  notes: string | null;
  lifecycle_status?: string | null;
  lifecycle_source?: string | null;
  lifecycle_lookup_status?: string | null;
  lifecycle_verification_status?: string | null;
  freshness_status?: string | null;
  refresh_required?: boolean | null;
  is_cached?: boolean | null;
  retrieved_at?: string | null;
  risk_score?: number | null;
  risk_level?: string | null;
  risk_basis?: string | null;
  is_historical_evidence?: boolean | null;
  parsed_manufacturers?: string[];
  parsed_distributors?: string[];
  part_classification?: string | null;
  identity_resolution_status?: string | null;
  identity_lookup_allowed?: boolean;
  resolved_mpn?: string | null;
  canonical_manufacturer?: string | null;
  is_custom_component?: boolean;
  custom_reason?: string | null;
  identity_block_reason?: string | null;
  risk_notes?: string | null;
}

function StatusBadge({ status }: { status: string }) {
  const s = status.toLowerCase();
  if (s === 'matched') {
    return (
      <span className="inline-flex items-center gap-1.5 text-[10px] bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 px-2.5 py-0.5 rounded-full font-bold uppercase tracking-wider whitespace-nowrap">
        <CheckCircle2 className="w-3 h-3 shrink-0" /> Local Catalog Matched
      </span>
    );
  }
  if (s === 'suggested match') {
    return (
      <span className="inline-flex items-center gap-1.5 text-[10px] bg-amber-500/10 text-amber-400 border border-amber-500/20 px-2.5 py-0.5 rounded-full font-bold uppercase tracking-wider whitespace-nowrap">
        <HelpCircle className="w-3 h-3 shrink-0" /> Catalog Suggested
      </span>
    );
  }
  if (s === 'manual review') {
    return (
      <span className="inline-flex items-center gap-1.5 text-[10px] bg-orange-500/10 text-orange-400 border border-orange-500/20 px-2.5 py-0.5 rounded-full font-bold uppercase tracking-wider whitespace-nowrap">
        <AlertTriangle className="w-3 h-3 shrink-0" /> Catalog Review
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 text-[10px] bg-slate-800/80 text-slate-300 border border-slate-700 px-2.5 py-0.5 rounded-full font-bold uppercase tracking-wider whitespace-nowrap">
      <XCircle className="w-3 h-3 shrink-0 text-slate-400" /> Not in Local Catalog
    </span>
  );
}

export default function BOMResultsPage() {
  const { bomId } = useParams<{ bomId: string }>();
  const { token, refreshSession } = useAuth();
  const [bom, setBom] = useState<BOMHeader | null>(null);
  const [items, setItems] = useState<BOMItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');

  // Lifecycle & transient product info processing state (React memory only — never persisted in browser storage)
  const [providerInfo, setProviderInfo] = useState<LifecycleProviderInfo | null>(null);
  const [lifecycleLoading, setLifecycleLoading] = useState(false);
  const [lifecycleProgress, setLifecycleProgress] = useState<{ processed: number; total: number } | null>(null);
  const [lifecycleResult, setLifecycleResult] = useState<BatchLifecycleResponse | null>(null);
  const [showDetails, setShowDetails] = useState(false);
  const [lifecycleError, setLifecycleError] = useState<string | null>(null);
  const [forceRefresh, setForceRefresh] = useState(false);
  const [productLoading, setProductLoading] = useState(false);
  const [productError, setProductError] = useState<string | null>(null);
  const [productReport, setProductReport] = useState<TransientBOMProductReport | null>(null);
  const [expandedSpecRowId, setExpandedSpecRowId] = useState<string | null>(null);
  const [verifyingLineId, setVerifyingLineId] = useState<string | null>(null);
  const [singleEvalByLine, setSingleEvalByLine] = useState<Record<string, TransientProductEvaluation>>({});

  useEffect(() => {
    return () => {
      setProductReport(null);
      setProductError(null);
      setExpandedSpecRowId(null);
      setSingleEvalByLine({});
    };
  }, [bomId]);

  useEffect(() => {
    if (!token) return;
    getLifecycleProviderInfo(token)
      .then(setProviderInfo)
      .catch((e) => console.warn("Provider info fetch warning:", e));
  }, [token]);

  const handleTriggerLifecycle = async () => {
    if (!bomId || !token || lifecycleLoading) return;
    setLifecycleLoading(true);
    setLifecycleError(null);
    setLifecycleProgress(null);
    try {
      const { result, activeToken } = await triggerBatchLifecycleIncremental(token, bomId, {
        forceRefresh,
        batchSize: 50,
        refreshToken: (curTok) => refreshSession(curTok),
        onChunk: (partial, { processedUnique, totalUnique }) => {
          setLifecycleResult(partial);
          setLifecycleProgress({ processed: processedUnique, total: totalUnique });
          if (partial.provider_telemetry) {
            setProviderInfo((prev) =>
              prev
                ? {
                    ...prev,
                    metrics: partial.provider_telemetry?.metrics ?? prev.metrics,
                    rate_limit: partial.provider_telemetry?.rate_limit ?? prev.rate_limit,
                    outbound_guard: partial.provider_telemetry?.outbound_guard ?? prev.outbound_guard,
                  }
                : prev
            );
          }
        },
      });
      if (result) {
        setLifecycleResult(result);
      }
      apiRequest<BOMItem[]>(`/api/v1/bom/${bomId}/items`, { token: activeToken })
        .then(setItems)
        .catch(() => {});
      getLifecycleProviderInfo(activeToken)
        .then(setProviderInfo)
        .catch(() => {});
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Failed to execute lifecycle batch processing.';
      setLifecycleError(formatLifecycleErrorMessage(msg));
    } finally {
      setLifecycleLoading(false);
      setLifecycleProgress(null);
    }
  };

  const handleFetchProductInfo = async () => {
    if (!bomId || !token || productLoading) return;
    setProductLoading(true);
    setProductError(null);
    try {
      const report = await fetchBomProductInfo(token, bomId, {
        force_refresh: forceRefresh,
        max_components: 25,
      });
      setProductReport(report);
      getLifecycleProviderInfo(token)
        .then(setProviderInfo)
        .catch(() => {});
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Failed to fetch transient DigiKey product info.';
      setProductError(formatLifecycleErrorMessage(msg));
    } finally {
      setProductLoading(false);
    }
  };

  const handleVerifySingleItem = async (item: BOMItem) => {
    if (!token || verifyingLineId) return;
    const mfr = item.canonical_manufacturer || item.parsed_manufacturers?.[0] || item.original_manufacturer || '';
    const mpn = item.resolved_mpn || item.original_part_number;
    if (!mfr || !mpn) return;
    setVerifyingLineId(item.id);
    setProductError(null);
    try {
      const ev = await fetchSinglePartProductDetails(token, {
        part_number: mpn,
        manufacturer: mfr,
        required_quantity: item.quantity !== null && item.quantity !== undefined && item.quantity > 0 ? item.quantity : null,
        quantity_missing: item.quantity === null || item.quantity === undefined,
        bom_item_id: item.id,
        use_product_details_endpoint: false,
      });
      setSingleEvalByLine((prev) => ({ ...prev, [item.id]: ev }));
      getLifecycleProviderInfo(token).then(setProviderInfo).catch(() => {});
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Failed to verify component via DigiKey.';
      setProductError(formatLifecycleErrorMessage(msg));
    } finally {
      setVerifyingLineId(null);
    }
  };

  useEffect(() => {
    if (!bomId) return;
    Promise.all([
      apiRequest<BOMHeader>(`/api/v1/bom/${bomId}`, { token }),
      apiRequest<BOMItem[]>(`/api/v1/bom/${bomId}/items`, { token })
    ])
      .then(([bomData, itemsData]) => {
        setBom(bomData);
        setItems(itemsData);
      })
      .catch((e) => console.error("Error loading BOM results:", e))
      .finally(() => setLoading(false));
  }, [bomId, token]);

  if (loading) {
    return (
      <div className="space-y-8 animate-fadeIn">
        {/* Back Link skeleton */}
        <div className="h-4 w-32 bg-slate-900 border border-slate-800 rounded shimmer-bg" />
        
        {/* Header Summary skeleton */}
        <div className="glass-panel rounded-2xl p-6 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-2 flex-1">
            <div className="h-6 w-48 bg-slate-900 border border-slate-800 rounded shimmer-bg" />
            <div className="h-4 w-64 bg-slate-900 border border-slate-850 rounded shimmer-bg" />
          </div>
          <div className="flex gap-3">
            <div className="h-14 w-20 bg-slate-900 border border-slate-850 rounded-xl shimmer-bg" />
            <div className="h-14 w-20 bg-slate-900 border border-slate-850 rounded-xl shimmer-bg" />
            <div className="h-14 w-20 bg-slate-900 border border-slate-850 rounded-xl shimmer-bg" />
          </div>
        </div>

        {/* List Skeleton */}
        <div className="glass-panel rounded-2xl p-6 space-y-4">
          <div className="h-6 w-32 bg-slate-900 border border-slate-800 rounded shimmer-bg" />
          <div className="space-y-2 pt-4">
            <div className="h-8 w-full bg-slate-900/60 border border-slate-850 rounded shimmer-bg" />
            <div className="h-8 w-full bg-slate-900/60 border border-slate-850 rounded shimmer-bg" />
            <div className="h-8 w-full bg-slate-900/60 border border-slate-850 rounded shimmer-bg" />
            <div className="h-8 w-full bg-slate-900/60 border border-slate-850 rounded shimmer-bg" />
          </div>
        </div>
      </div>
    );
  }
  
  if (!bom) return <div className="text-red-400 text-sm font-semibold">BOM records not found.</div>;

  // Search and status filters
  const filteredItems = items.filter((item) => {
    const matchesSearch = 
      item.original_part_number.toLowerCase().includes(searchTerm.toLowerCase()) ||
      (item.original_manufacturer && item.original_manufacturer.toLowerCase().includes(searchTerm.toLowerCase())) ||
      (item.original_description && item.original_description.toLowerCase().includes(searchTerm.toLowerCase()));
      
    const matchesStatus = 
      statusFilter === 'ALL' || 
      item.validation_status.toUpperCase() === statusFilter;
      
    return matchesSearch && matchesStatus;
  });

  const providerStatus = getProviderStatusSummary(providerInfo);
  const activeTelemetry = lifecycleResult?.provider_telemetry;
  const activeRateLimit = activeTelemetry?.rate_limit ?? providerInfo?.rate_limit ?? null;
  const activeCounterScope = activeTelemetry?.counter_scope ?? providerInfo?.counter_scope ?? 'process_local';
  const quotaDisplay = formatQuotaSummary(activeRateLimit, activeCounterScope);
  const liveCallCount = getLiveApiCallCount(lifecycleResult?.summary);
  const batchProviderLabel = lifecycleResult
    ? formatProviderLabel(lifecycleResult.provider)
    : providerStatus.displayName;
  const isMockBatch =
    lifecycleResult?.summary &&
    liveCallCount === 0 &&
    lifecycleResult.summary.mock_results > 0;

  const transientByLineId = new Map<string, TransientProductEvaluation>();
  if (productReport?.items) {
    for (const ev of productReport.items) {
      for (const lid of ev.bom_line_ids || []) {
        transientByLineId.set(lid, ev);
      }
    }
  }

  return (
    <div className="space-y-8 animate-fadeIn">
      {/* Navigation Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-5 border-b border-slate-800/80">
        <div className="space-y-1">
          <Link to="/upload" className="inline-flex items-center gap-2 text-xs font-bold text-slate-500 hover:text-blue-400 uppercase tracking-widest transition-colors mb-2">
            <ArrowLeft className="w-3.5 h-3.5" />
            Back to Ingestion
          </Link>
          <h1 className="text-2xl font-extrabold text-white flex items-center gap-3">
            <Layers className="w-7 h-7 text-indigo-500 glow-blue rounded" />
            {bom.name}
          </h1>
          <p className="text-xs text-slate-400 font-medium">File: {bom.filename} • Analyzed on {new Date(bom.uploaded_at).toLocaleString()}</p>
        </div>

        {/* Counter cards in header */}
        <div className="flex flex-wrap gap-3">
          <div className="glass-panel border-slate-800/50 rounded-xl px-4 py-2.5 text-center min-w-[70px]">
            <div className="text-xl font-black text-white">{bom.total_items}</div>
            <div className="text-[9px] text-slate-500 font-bold uppercase tracking-wider">Total</div>
          </div>
          <div className="glass-panel border-emerald-500/10 bg-emerald-500/5 rounded-xl px-4 py-2.5 text-center min-w-[90px]">
            <div className="text-xl font-black text-emerald-400">{bom.matched_items}</div>
            <div className="text-[9px] text-emerald-500/70 font-bold uppercase tracking-wider">Catalog Matched</div>
          </div>
          <div className="glass-panel border-amber-500/10 bg-amber-500/5 rounded-xl px-4 py-2.5 text-center min-w-[90px]">
            <div className="text-xl font-black text-amber-400">{bom.review_items}</div>
            <div className="text-[9px] text-amber-500/70 font-bold uppercase tracking-wider">Catalog Review</div>
          </div>
          <div className="glass-panel border-slate-700/60 bg-slate-900/50 rounded-xl px-4 py-2.5 text-center min-w-[100px]">
            <div className="text-xl font-black text-slate-200">{bom.unmatched_items}</div>
            <div className="text-[9px] text-slate-400 font-bold uppercase tracking-wider">Not in Catalog</div>
          </div>
        </div>
      </div>

      {/* Lifecycle Resolution Action & Diagnostics Card */}
      <div className="glass-panel border border-slate-800/80 rounded-2xl p-6 space-y-5 bg-gradient-to-b from-slate-900/40 to-slate-950/60">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2.5 flex-wrap">
              <ShieldCheck className="w-5 h-5 text-blue-400" />
              <h2 className="text-base font-bold text-white tracking-wide">Component Lifecycle Resolution</h2>
              {providerInfo && (
                <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full border tracking-wider uppercase ${
                  providerStatus.isLiveProvider && providerStatus.isConfigured
                    ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                    : providerStatus.missingCredentials
                    ? 'bg-red-500/10 text-red-400 border-red-500/30'
                    : 'bg-amber-500/10 text-amber-400 border-amber-500/30'
                }`}>
                  Provider: {providerStatus.displayName}
                  {providerStatus.missingCredentials && ' (Credentials Missing!)'}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-400 max-w-2xl leading-relaxed">
              Verify component lifecycles and transient DigiKey stock, MOQ, and pricing for distinct BOM items. Strict identity validation prevents unauthorized lookups, and DigiKey responses remain transient in session memory while portal storage terms are unconfirmed.
            </p>
            <label className="inline-flex items-center gap-2 text-[11px] text-amber-300/90 cursor-pointer pt-1 select-none">
              <input
                type="checkbox"
                checked={forceRefresh}
                onChange={(e) => setForceRefresh(e.target.checked)}
                className="rounded border-slate-700 bg-slate-900 text-blue-500 focus:ring-blue-500"
              />
              <span>Bypass Historical Cache (force authorized DigiKey refresh without overwriting Nexar evidence)</span>
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              onClick={handleFetchProductInfo}
              disabled={productLoading || lifecycleLoading}
              className={`inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl text-xs font-extrabold uppercase tracking-wider transition-all shadow-lg ${
                productLoading || lifecycleLoading
                  ? 'bg-slate-800 text-slate-500 cursor-not-allowed border border-slate-700'
                  : 'bg-emerald-600 hover:bg-emerald-500 text-white shadow-emerald-500/20 border border-emerald-400/30 cursor-pointer'
              }`}
            >
              {productLoading ? (
                <>
                  <RefreshCw className="w-4 h-4 animate-spin text-emerald-200" />
                  Fetching Product Info...
                </>
              ) : (
                <>
                  <Package className="w-4 h-4 text-emerald-100" />
                  Fetch Product Info (Stock &amp; Pricing)
                </>
              )}
            </button>

            <button
              onClick={handleTriggerLifecycle}
              disabled={lifecycleLoading || productLoading}
              className={`inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl text-xs font-extrabold uppercase tracking-wider transition-all shadow-lg ${
                lifecycleLoading || productLoading
                  ? 'bg-slate-800 text-slate-500 cursor-not-allowed border border-slate-700'
                  : 'bg-gradient-to-r from-blue-600 via-indigo-600 to-blue-500 hover:from-blue-500 hover:to-indigo-500 text-white shadow-blue-500/20 hover:shadow-blue-500/30 border border-blue-400/30 cursor-pointer'
              }`}
            >
              {lifecycleLoading ? (
                <>
                  <RefreshCw className="w-4 h-4 animate-spin text-blue-400" />
                  {lifecycleProgress
                    ? `Processing Lifecycles (${lifecycleProgress.processed} / ${lifecycleProgress.total})...`
                    : 'Processing Lifecycles...'}
                </>
              ) : (
                <>
                  <ShieldCheck className="w-4 h-4 text-blue-200" />
                  Fetch Component Lifecycles
                </>
              )}
            </button>
          </div>
        </div>

        {(lifecycleError || productError) && (
          <div className="p-3 bg-red-500/10 border border-red-500/20 rounded-xl text-red-400 text-xs flex items-center gap-2">
            <XCircle className="w-4 h-4 shrink-0" />
            <span>{productError || lifecycleError}</span>
          </div>
        )}

        {quotaDisplay.isExhausted && (
          <div className="p-3 bg-amber-500/10 border border-amber-500/30 rounded-xl text-amber-300 text-xs flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400" />
            <span>
              Daily {providerStatus.displayName} API quota is exhausted ({quotaDisplay.remainingText} / {quotaDisplay.limitText}). Outbound lookups were halted; cached database items continue resolving without API calls.
            </span>
          </div>
        )}

        {lifecycleResult && (
          <div className="space-y-4 pt-3 border-t border-slate-800/80 animate-fadeIn">
            <div className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center justify-between">
              <span className="flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                Lifecycle Batch Processing Diagnostics ({batchProviderLabel})
              </span>
              <button 
                onClick={() => setShowDetails(!showDetails)}
                className="text-[11px] text-blue-400 hover:text-blue-300 flex items-center gap-1 cursor-pointer font-semibold"
              >
                {showDetails ? <>Hide Details <ChevronUp className="w-3.5 h-3.5" /></> : <>View Item Details <ChevronDown className="w-3.5 h-3.5" /></>}
              </button>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
              <div className="bg-slate-950/60 border border-slate-800/80 rounded-xl p-3 text-center">
                <div className="text-lg font-black text-white">{lifecycleResult.summary.unique_parts}</div>
                <div className="text-[9px] text-slate-500 font-bold uppercase tracking-wider">Unique Parts</div>
              </div>

              <div className="bg-emerald-500/5 border border-emerald-500/20 rounded-xl p-3 text-center">
                <div className="text-lg font-black text-emerald-400 flex items-center justify-center gap-1">
                  <Database className="w-3.5 h-3.5" />
                  {lifecycleResult.summary.database_hits}
                </div>
                <div className="text-[9px] text-emerald-500/80 font-bold uppercase tracking-wider">Database Hits (0 Quota)</div>
              </div>

              <div className="bg-amber-500/5 border border-amber-500/20 rounded-xl p-3 text-center">
                <div className="text-lg font-black text-amber-400 flex items-center justify-center gap-1">
                  <Lock className="w-3.5 h-3.5" />
                  {lifecycleResult.summary.blocked_identities}
                </div>
                <div className="text-[9px] text-amber-500/80 font-bold uppercase tracking-wider">Gatekeeper Blocked</div>
              </div>

              <div className="bg-blue-500/5 border border-blue-500/20 rounded-xl p-3 text-center">
                <div className="text-lg font-black text-blue-400 flex items-center justify-center gap-1">
                  <Zap className="w-3.5 h-3.5" />
                  {isMockBatch ? lifecycleResult.summary.mock_results : liveCallCount}
                </div>
                <div className="text-[9px] text-blue-400/80 font-bold uppercase tracking-wider">
                  {isMockBatch ? 'Mock / Test Invocations' : `${batchProviderLabel} API Calls`}
                </div>
              </div>

              <div className="bg-red-500/5 border border-red-500/20 rounded-xl p-3 text-center">
                <div className="text-lg font-black text-red-400">{lifecycleResult.summary.failed_requests}</div>
                <div className="text-[9px] text-red-500/80 font-bold uppercase tracking-wider">Failed / No Match</div>
              </div>
            </div>

            {providerStatus.isLiveProvider && (
              <div className="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 rounded-xl bg-slate-950/60 border border-slate-800/80 text-[11px] text-slate-400">
                <div className="flex flex-wrap items-center gap-4">
                  <span>
                    Auth Requests:{' '}
                    <strong className="text-slate-200">
                      {activeTelemetry?.metrics ? activeTelemetry.metrics.auth_requests : '—'}
                    </strong>
                  </span>
                  <span>
                    Product Requests:{' '}
                    <strong className="text-slate-200">
                      {activeTelemetry?.metrics ? activeTelemetry.metrics.product_requests : '—'}
                    </strong>
                  </span>
                  <span>
                    Daily Quota Remaining:{' '}
                    <strong className={quotaDisplay.isExhausted ? 'text-amber-400' : 'text-slate-200'}>
                      {quotaDisplay.remainingText}
                    </strong>{' '}
                    / {quotaDisplay.limitText}
                  </span>
                </div>
                <span className="text-[10px] text-slate-500 font-medium">
                  {quotaDisplay.scopeLabel}
                </span>
              </div>
            )}

            {showDetails && (
              <div className="overflow-x-auto max-h-60 rounded-xl border border-slate-800 bg-slate-950/80 p-2 text-xs">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-800 text-slate-500 text-[10px] uppercase font-bold">
                      <th className="py-1.5 px-2">Part Number</th>
                      <th className="py-1.5 px-2">Manufacturer</th>
                      <th className="py-1.5 px-2">Execution Type</th>
                      <th className="py-1.5 px-2">Source</th>
                      <th className="py-1.5 px-2">Freshness</th>
                      <th className="py-1.5 px-2">Last Verified</th>
                      <th className="py-1.5 px-2">Status</th>
                      <th className="py-1.5 px-2">Details / Reason</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/40 text-[11px] font-mono">
                    {lifecycleResult.details.map((d, idx) => {
                      const execDisplay = getExecutionTypeDisplay(d.execution_type);
                      const freshDisplay = formatFreshnessDisplay(d.freshness_status, {
                        refreshRequired: d.refresh_required,
                        isCached: d.is_cached,
                        isLiveData: execDisplay.isLiveRequest,
                      });
                      const detailReason =
                        d.lookup_status === 'FAILED'
                          ? formatLifecycleErrorMessage(d.reason, d.error_category)
                          : d.reason || 'Success';
                      return (
                        <tr key={idx} className="hover:bg-slate-900/50">
                          <td className="py-1.5 px-2 text-white font-semibold">{d.part_number}</td>
                          <td className="py-1.5 px-2 text-slate-400">{d.manufacturer || "—"}</td>
                          <td className="py-1.5 px-2">
                            <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${execDisplay.badgeClass}`}>
                              {execDisplay.label}
                            </span>
                          </td>
                          <td className="py-1.5 px-2 text-slate-300 font-sans text-[10px] font-semibold">
                            {d.source ? formatProviderLabel(d.source) : '—'}
                          </td>
                          <td className="py-1.5 px-2 font-sans">
                            <span className={`px-1.5 py-0.5 rounded text-[9px] font-bold uppercase ${freshDisplay.badgeClass}`}>
                              {freshDisplay.label}
                            </span>
                          </td>
                          <td className="py-1.5 px-2 text-slate-400 text-[10px]">
                            {formatVerifiedTimestamp(d.retrieved_at)}
                          </td>
                          <td className="py-1.5 px-2 text-slate-300">{d.lookup_status}</td>
                          <td className="py-1.5 px-2 text-slate-500 truncate max-w-xs" title={detailReason}>
                            {detailReason}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Transient BOM Cost & Availability Summary (Session-only DigiKey V4 Product Information) */}
      {productReport && (
        <div className="glass-panel border border-emerald-500/25 rounded-2xl p-6 space-y-4 bg-gradient-to-b from-emerald-950/20 to-slate-950/70 animate-fadeIn">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 flex-wrap">
              <DollarSign className="w-5 h-5 text-emerald-400" />
              <h2 className="text-base font-bold text-white tracking-wide">
                BOM Cost &amp; Availability Summary (Transient DigiKey Data)
              </h2>
              <span className={`text-[10px] font-bold px-2.5 py-0.5 rounded-full border uppercase tracking-wider ${
                productReport.estimate_completeness === 'COMPLETE'
                  ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                  : productReport.estimate_completeness === 'PARTIAL'
                  ? 'bg-amber-500/10 text-amber-300 border-amber-500/30'
                  : 'bg-red-500/10 text-red-400 border-red-500/30'
              }`}>
                {productReport.estimate_completeness} ESTIMATE
              </span>
              <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-900 border border-slate-700 text-slate-300">
                Non-Persistent Session Memory Only
              </span>
            </div>
            <div className="text-[11px] text-slate-400">
              Pricing &amp; stock supplied by <strong className="text-slate-200">DigiKey Product Information V4</strong> ({productReport.actual_digikey_requests} API call{productReport.actual_digikey_requests === 1 ? '' : 's'})
            </div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
            <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
              <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">Est. BOM Total</div>
              <div className="text-lg font-black text-emerald-400 mt-0.5">
                {productReport.mixed_currency_conflict
                  ? 'Mixed Currencies'
                  : productReport.total_estimated_cost !== null
                  ? `${productReport.total_estimated_cost} ${productReport.currency || ''}`
                  : 'Unavailable'}
              </div>
            </div>
            <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
              <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">Priced / Unpriced</div>
              <div className="text-lg font-black text-white mt-0.5">
                {productReport.priced_components} / {productReport.unpriced_components}
              </div>
            </div>
            <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
              <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">In Stock</div>
              <div className="text-lg font-black text-emerald-400 mt-0.5">{productReport.in_stock_components}</div>
            </div>
            <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
              <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">Shortages / OOS</div>
              <div className="text-lg font-black text-amber-400 mt-0.5">
                {productReport.stock_shortage_components} / {productReport.out_of_stock_components}
              </div>
            </div>
            <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
              <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">Unknown / Blocked</div>
              <div className="text-lg font-black text-slate-300 mt-0.5">
                {productReport.unknown_availability_components} / {productReport.blocked_identities}
              </div>
            </div>
            <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
              <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">MOQ Adjusted</div>
              <div className="text-lg font-black text-indigo-300 mt-0.5">
                {productReport.moq_adjusted_components} ({productReport.total_required_quantity} req → {productReport.total_purchase_quantity} buy)
              </div>
            </div>
          </div>

          <p className="text-[11px] text-slate-400 bg-slate-950/60 border border-slate-800/80 rounded-xl px-3.5 py-2.5 leading-relaxed">
            {productReport.pricing_disclaimer}
            {(productReport.missing_quantity_components ?? 0) > 0 && (
              <span className="block mt-1 text-amber-400 font-medium">
                {productReport.missing_quantity_components} component(s) have missing quantities in the uploaded BOM — excluded from BOM total cost (not assumed to be 1).
              </span>
            )}
          </p>
        </div>
      )}

      {/* BOM Items Table Card */}
      <div className="glass-panel rounded-2xl p-6">
        {/* Toolbar: Filters & Search */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-6 pb-6 border-b border-slate-800/60">
          <div className="flex items-center gap-2">
            <ClipboardList className="w-5 h-5 text-slate-500" />
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
              BOM Line Items ({filteredItems.length})
            </h3>
          </div>
          
          <div className="flex flex-col sm:flex-row gap-3 w-full md:w-auto">
            {/* Search Input */}
            <div className="relative flex-1 sm:w-64">
              <span className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-500">
                <Search className="w-4 h-4" />
              </span>
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search part number, description..."
                className="w-full bg-slate-950/80 border border-slate-800 rounded-lg pl-9 pr-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500/30 transition-all placeholder:text-slate-600"
              />
            </div>
            
            {/* Status Select */}
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-slate-300 font-semibold focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500/30 transition-all cursor-pointer"
            >
              <option value="ALL">All Catalog Statuses</option>
              <option value="MATCHED">Local Catalog Matched</option>
              <option value="SUGGESTED MATCH">Catalog Suggested</option>
              <option value="MANUAL REVIEW">Catalog Review</option>
              <option value="UNMATCHED">Not in Local Catalog</option>
            </select>
          </div>
        </div>

        {filteredItems.length === 0 ? (
          <div className="text-slate-500 text-xs italic text-center py-12">
            No components matched the specified filters. Try refining your keywords.
          </div>
        ) : (
          <div className="overflow-x-auto pb-2 rounded-xl border border-slate-800/60">
            <table className="w-full min-w-[1720px] text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-800/80 bg-slate-950/90 text-[10px] uppercase font-bold text-slate-400 tracking-wider">
                  <th className="py-3 px-3 whitespace-nowrap min-w-[65px]">Line #</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[175px] sticky left-0 z-20 bg-slate-950 border-r border-slate-800/70">Part Number</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[230px]">Description</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[250px]">Manufacturer</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[170px]">Identity &amp; Resolution</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[120px]">Req / Buy Qty</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[170px]">Catalog &amp; Verification</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[190px]">Lifecycle &amp; Freshness</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[250px]">Stock &amp; Pricing</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[240px]">Risk &amp; Confidence</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[140px]">Datasheet &amp; Specs</th>
                  <th className="py-3 px-3 whitespace-nowrap min-w-[200px] text-right">Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/40 text-xs text-slate-300">
                {filteredItems.map((item) => {
                  const ev =
                    singleEvalByLine[item.id] ||
                    transientByLineId.get(item.id) ||
                    getTransientVerification(
                      item.original_part_number,
                      item.id,
                      item.resolved_mpn,
                      item.canonical_manufacturer || item.original_manufacturer
                    );
                  const batchLc = lifecycleResult?.transient_lifecycles?.[item.original_part_number];
                  const hasTransientSuccess = Boolean(
                    ev &&
                      ev.lifecycle_status &&
                      ev.execution_type !== 'FAILED' &&
                      ev.execution_type !== 'BLOCKED_BY_GATEKEEPER' &&
                      ev.execution_type !== 'BOUND_LIMIT_SKIPPED'
                  );
                  const hasBatchTransientLc = Boolean(batchLc && batchLc.lifecycle_status);
                  const stockUi = ev
                    ? formatStockAvailabilityDisplay(ev.stock_status, ev.available_stock, ev.shortage_quantity)
                    : null;
                  const safeDatasheet = isSafeHttpUrl(ev?.datasheet_url);
                  const safeProductUrl = isSafeHttpUrl(ev?.product_url);
                  const effectiveRiskScore = ev?.transient_risk?.overall_risk_score ?? item.risk_score ?? null;
                  const effectiveRiskLevel = ev?.transient_risk?.risk_level ?? item.risk_level ?? null;
                  const effectiveRiskBasis = ev?.transient_risk?.risk_basis ?? item.risk_basis ?? null;
                  const effectiveRiskNotes = ev?.transient_risk?.notes ?? item.risk_notes ?? null;
                  const isExpanded = expandedSpecRowId === item.id;

                  return (
                    <Fragment key={item.id}>
                      <tr className="hover:bg-slate-900/50 transition-colors duration-150 group align-top">
                        <td className="py-3.5 px-3 text-slate-500 font-medium whitespace-nowrap">{item.serial_number}</td>
                        <td className="py-3.5 px-3 font-mono font-bold text-slate-100 sticky left-0 z-10 bg-slate-950/95 group-hover:bg-slate-900/95 border-r border-slate-800/70">
                          {item.matched_part_id ? (
                            <Link to={`/parts/${item.matched_part_id}`} className="text-blue-400 hover:text-blue-300 hover:underline transition-colors break-all">
                              {item.original_part_number}
                            </Link>
                          ) : (
                            <span className="break-all">{item.original_part_number}</span>
                          )}
                          {ev?.digikey_product_number && (
                            <div className="text-[10px] font-normal text-slate-500 mt-0.5">DK: {ev.digikey_product_number}</div>
                          )}
                        </td>
                        <td className="py-3.5 px-3 min-w-[230px] max-w-[280px] text-slate-300 leading-relaxed" title={item.original_description || ''}>
                          <div className="line-clamp-3 break-words">{item.original_description || '—'}</div>
                        </td>
                        <td className="py-3.5 px-3 font-medium min-w-[250px] max-w-[300px]" title={item.original_manufacturer || ''}>
                          {item.parsed_manufacturers && item.parsed_manufacturers.length > 0 ? (
                            <div className="space-y-1.5">
                              {item.parsed_manufacturers.length > 1 ? (
                                <div className="flex flex-wrap gap-1">
                                  {item.parsed_manufacturers.map((m, idx) => (
                                    <span key={idx} className="inline-block px-1.5 py-0.5 rounded bg-slate-900 border border-slate-800 text-[10px] text-slate-200 leading-snug break-words">
                                      {m}
                                    </span>
                                  ))}
                                </div>
                              ) : (
                                <div className="text-slate-200 leading-snug break-words">{item.parsed_manufacturers[0]}</div>
                              )}
                              {item.parsed_distributors && item.parsed_distributors.length > 0 && (
                                <div className="text-[10px] text-cyan-300 break-words leading-tight">
                                  Distributor: {item.parsed_distributors.join(', ')}
                                </div>
                              )}
                              {item.original_manufacturer && item.original_manufacturer !== item.parsed_manufacturers.join(', ') && (
                                <div className="text-[9px] text-slate-500 break-words leading-tight">Raw: {item.original_manufacturer}</div>
                              )}
                            </div>
                          ) : item.parsed_distributors && item.parsed_distributors.length > 0 ? (
                            <div className="space-y-1">
                              <div className="text-[11px] text-amber-300 font-semibold">No OEM Identified</div>
                              <div className="text-[10px] text-cyan-300 break-words">Distributor: {item.parsed_distributors.join(', ')}</div>
                              {item.original_manufacturer && (
                                <div className="text-[9px] text-slate-500 break-words leading-tight">Raw: {item.original_manufacturer}</div>
                              )}
                            </div>
                          ) : (
                            <span className="break-words">{item.original_manufacturer || '—'}</span>
                          )}
                        </td>
                        <td className="py-3.5 px-3 min-w-[170px]" title={item.custom_reason || item.identity_block_reason || ''}>
                          <div className="space-y-1">
                            {item.part_classification && (
                              <span className={`inline-block text-[9px] px-1.5 py-0.5 rounded font-bold mr-1 ${
                                item.part_classification === 'MPN'
                                  ? 'bg-indigo-500/15 text-indigo-300 border border-indigo-500/20'
                                  : item.part_classification === 'CUSTOM'
                                  ? 'bg-orange-500/15 text-orange-300 border border-orange-500/25'
                                  : item.part_classification === 'IPN'
                                  ? 'bg-fuchsia-500/15 text-fuchsia-300 border border-fuchsia-500/20'
                                  : 'bg-slate-800 text-slate-300 border border-slate-700'
                              }`}>
                                {item.part_classification}
                              </span>
                            )}
                            {item.identity_resolution_status && (
                              <span className={`inline-block text-[9px] px-1.5 py-0.5 rounded font-bold border ${
                                item.identity_resolution_status === 'RESOLVED' || item.identity_resolution_status === 'VERIFIED'
                                  ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                                  : item.identity_resolution_status === 'AMBIGUOUS'
                                  ? 'bg-amber-500/10 text-amber-400 border-amber-500/20'
                                  : 'bg-rose-500/10 text-rose-400 border-rose-500/20'
                              }`}>
                                {item.identity_resolution_status.replace(/_/g, ' ')}
                              </span>
                            )}
                            <div className="text-[9px] text-slate-500">
                              {item.identity_lookup_allowed ? 'Lookup Eligible' : 'Lookup Blocked'}
                            </div>
                          </div>
                        </td>
                        <td className="py-3.5 px-3 min-w-[120px]">
                          <div className="font-semibold text-slate-200">
                            {item.quantity !== null && item.quantity !== undefined ? (
                              item.quantity
                            ) : (
                              <span className="text-amber-400/90 italic text-xs" title="Quantity missing in uploaded BOM; not assumed to be 1">
                                Missing
                              </span>
                            )}
                          </div>
                          {ev && !ev.quantity_missing && ev.purchase_quantity !== ev.required_quantity && (
                            <div className="text-[10px] text-amber-300 font-semibold mt-0.5">
                              Buy {ev.purchase_quantity} {ev.minimum_order_adjusted ? '(MOQ/Inc)' : ''}
                            </div>
                          )}
                          {ev?.quantity_missing && (
                            <div className="text-[10px] text-amber-400 font-medium mt-0.5">
                              Line Cost N/A (No Qty)
                            </div>
                          )}
                        </td>
                        <td className="py-3.5 px-3 min-w-[170px]">
                          <div className="space-y-1">
                            <StatusBadge status={item.validation_status} />
                            {hasTransientSuccess && (
                              <div>
                                <span className="inline-flex items-center gap-1 text-[9px] bg-blue-500/10 text-blue-300 border border-blue-500/25 px-2 py-0.5 rounded-full font-bold uppercase tracking-wider">
                                  <ShieldCheck className="w-2.5 h-2.5" /> DigiKey Verified
                                </span>
                              </div>
                            )}
                            {!item.identity_lookup_allowed && (
                              <div className="text-[9px] text-amber-400 font-semibold">Identity Unresolved</div>
                            )}
                          </div>
                        </td>
                        <td className="py-3.5 px-3 min-w-[190px]">
                          <LifecycleBadge
                            status={hasTransientSuccess ? ev?.lifecycle_status : hasBatchTransientLc ? batchLc?.lifecycle_status : item.lifecycle_status}
                            source={hasTransientSuccess ? ev?.source : hasBatchTransientLc ? batchLc?.source : item.lifecycle_source}
                            lookup_status={hasTransientSuccess || hasBatchTransientLc ? 'SUCCESS' : item.lifecycle_lookup_status}
                            verification_status={item.lifecycle_verification_status}
                            is_discontinued={hasTransientSuccess ? ev?.is_discontinued : undefined}
                            lifecycle_conflict_detected={hasTransientSuccess ? ev?.lifecycle_conflict_detected : undefined}
                            last_time_buy_date={hasTransientSuccess ? ev?.last_time_buy_date : undefined}
                            freshness_status={hasTransientSuccess || hasBatchTransientLc ? 'FRESH' : item.freshness_status}
                            refresh_required={hasTransientSuccess || hasBatchTransientLc ? false : item.refresh_required}
                            is_cached={hasTransientSuccess ? false : hasBatchTransientLc ? batchLc?.is_cached : item.is_cached}
                            is_live_data={Boolean((hasTransientSuccess && ev?.execution_type === 'ACTUAL_DIGIKEY_REQUEST') || hasBatchTransientLc)}
                            retrieved_at={hasTransientSuccess ? (ev?.retrieved_at || item.retrieved_at) : hasBatchTransientLc ? (batchLc?.retrieved_at || item.retrieved_at) : item.retrieved_at}
                          />
                        </td>
                        <td className="py-3.5 px-3 min-w-[250px]">
                          {ev ? (
                            <div className="space-y-1.5">
                              <div className="flex flex-wrap items-center gap-1">
                                <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold border ${stockUi?.badgeClass}`}>
                                  {stockUi?.label}
                                </span>
                                {ev.inventory_shared_across_variations && (
                                  <span className="text-[9px] text-slate-400 bg-slate-900 border border-slate-800 px-1.5 py-0.5 rounded" title={ev.packaging_stock_note || 'Stock shared across packaging variations'}>
                                    Shared Stock
                                  </span>
                                )}
                              </div>
                              {ev.variations.length > 0 ? (
                                <div className="space-y-0.5 text-[10px] font-mono">
                                  {ev.variations.map((v, vIdx) => {
                                    const firstTier = v.pricing_tiers?.[0];
                                    return (
                                      <div key={vIdx} className="text-slate-300 leading-snug">
                                        <span className="font-sans text-slate-400 font-semibold">{v.package_type || 'Std'}</span>
                                        {v.minimum_order_quantity ? <span className="font-sans text-slate-500"> (MOQ {v.minimum_order_quantity})</span> : null}
                                        {': '}
                                        {firstTier ? (
                                          <span className="text-emerald-300 font-bold">
                                            {firstTier.unit_price} {firstTier.currency}
                                            {v.pricing_tiers.length > 1 ? ` (${firstTier.break_quantity}+, ${v.pricing_tiers.length} tiers)` : ` (${firstTier.break_quantity}+)`}
                                          </span>
                                        ) : (
                                          <span className="text-slate-500">Price N/A</span>
                                        )}
                                      </div>
                                    );
                                  })}
                                </div>
                              ) : (
                                <div className="text-[11px] text-slate-300 font-mono">
                                  {ev.unit_price ? `${ev.unit_price} ${ev.currency || ''} ea` : 'Price unavailable'}
                                </div>
                              )}
                              <div className="text-[10px] font-mono">
                                {ev.quantity_missing ? (
                                  <span className="text-amber-400 font-sans">BOM Line Cost: N/A (Qty missing)</span>
                                ) : ev.extended_line_cost ? (
                                  <span className="text-slate-200 font-semibold">Line Total: {ev.extended_line_cost} {ev.currency || ''}</span>
                                ) : (
                                  <span className="text-slate-500 font-sans">Line Total: Unavailable</span>
                                )}
                              </div>
                              {ev.inventory_freshness_note && (
                                <div className="text-[9px] text-slate-500 leading-tight">{ev.inventory_freshness_note}</div>
                              )}
                            </div>
                          ) : item.identity_lookup_allowed ? (
                            <button
                              type="button"
                              onClick={() => handleVerifySingleItem(item)}
                              disabled={verifyingLineId !== null}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/40 text-emerald-300 border border-emerald-500/30 text-[10px] font-bold cursor-pointer disabled:opacity-50"
                            >
                              {verifyingLineId === item.id ? (
                                <>
                                  <RefreshCw className="w-3 h-3 animate-spin" />
                                  Verifying...
                                </>
                              ) : (
                                <>
                                  <ShieldCheck className="w-3 h-3" />
                                  Verify DigiKey
                                </>
                              )}
                            </button>
                          ) : (
                            <span className="text-[11px] text-slate-500 italic">Blocked</span>
                          )}
                        </td>
                        <td className="py-3.5 px-3 min-w-[240px]">
                          <div className="space-y-1.5">
                            <div className="flex items-center gap-2">
                              <div className="w-14 bg-slate-950/80 border border-slate-800/50 rounded-full h-1.5 overflow-hidden shrink-0">
                                <div
                                  className={`h-1.5 rounded-full ${
                                    item.confidence_score >= 90 ? 'bg-emerald-500 glow-emerald' :
                                    item.confidence_score >= 70 ? 'bg-amber-500 glow-amber' :
                                    item.confidence_score >= 50 ? 'bg-orange-500' : 'bg-red-500'
                                  }`}
                                  style={{ width: `${item.confidence_score}%` }}
                                />
                              </div>
                              <span className="text-[10px] text-slate-400 font-bold" title="Local catalog PN match confidence (separate from identity & DigiKey verification)">
                                Local Catalog {item.confidence_score}%
                              </span>
                            </div>
                            {effectiveRiskScore !== null && (
                              <div className="flex flex-wrap items-center gap-1.5 text-[10px]" title={effectiveRiskNotes || ''}>
                                <span className="font-bold text-slate-200">
                                  Risk {effectiveRiskScore} ({effectiveRiskLevel})
                                </span>
                                <span className={`px-1.5 py-0.5 rounded border text-[9px] font-semibold ${
                                  effectiveRiskBasis === 'TRANSIENT_DIGIKEY'
                                    ? 'bg-blue-500/10 text-blue-300 border-blue-500/20'
                                    : effectiveRiskBasis === 'HISTORICAL_NEXAR_BASELINE'
                                    ? 'bg-amber-500/10 text-amber-300 border-amber-500/20'
                                    : 'bg-slate-800 text-slate-400 border-slate-700'
                                }`}>
                                  {effectiveRiskBasis === 'TRANSIENT_DIGIKEY'
                                    ? 'Transient DigiKey'
                                    : effectiveRiskBasis === 'HISTORICAL_NEXAR_BASELINE'
                                    ? 'Historical Baseline'
                                    : 'Unverified Baseline'}
                                </span>
                              </div>
                            )}
                            {effectiveRiskNotes && (
                              <div className="text-[10px] text-slate-400 max-w-[230px] leading-snug break-words" title={effectiveRiskNotes}>
                                {effectiveRiskNotes}
                              </div>
                            )}
                          </div>
                        </td>
                        <td className="py-3.5 px-3 min-w-[140px]">
                          {ev ? (
                            <div className="flex flex-col gap-1 text-[11px]">
                              <div className="flex items-center gap-2">
                                {safeDatasheet && ev.datasheet_url && (
                                  <a
                                    href={ev.datasheet_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-1 text-blue-400 hover:text-blue-300 underline"
                                  >
                                    <FileText className="w-3 h-3" /> Datasheet
                                  </a>
                                )}
                                {safeProductUrl && ev.product_url && (
                                  <a
                                    href={ev.product_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-1 text-emerald-400 hover:text-emerald-300 underline"
                                  >
                                    <ExternalLink className="w-3 h-3" /> DigiKey
                                  </a>
                                )}
                              </div>
                              {(ev.parameters.length > 0 || ev.variations.length > 0 || ev.rohs_status) && (
                                <button
                                  type="button"
                                  onClick={() => setExpandedSpecRowId(isExpanded ? null : item.id)}
                                  className="text-left text-[10px] text-slate-400 hover:text-slate-200 underline cursor-pointer"
                                >
                                  {isExpanded ? 'Hide Specs & Packaging' : `View Specs (${ev.parameters.length})`}
                                </button>
                              )}
                            </div>
                          ) : (
                            <span className="text-[11px] text-slate-600">—</span>
                          )}
                        </td>
                        <td className="py-3.5 px-3 min-w-[200px] text-right text-slate-500 font-medium italic">
                          {ev?.reason || item.action_taken || item.notes || '—'}
                        </td>
                      </tr>
                      {ev && isExpanded && (
                        <tr className="bg-slate-950/70">
                          <td colSpan={12} className="p-4 border-b border-slate-800/80">
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                              <div className="space-y-2">
                                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                                  Packaging, Compliance &amp; Inventory Freshness ({ev.response_source_endpoint || 'keyword_search'})
                                </div>
                                <div className="text-slate-300">
                                  Package: <strong>{ev.selected_package_type || 'N/A'}</strong> • MOQ:{' '}
                                  <strong>{ev.minimum_order_quantity ?? 'N/A'}</strong> • Increment:{' '}
                                  <strong>{ev.order_increment ?? 'N/A'}</strong> • RoHS:{' '}
                                  <strong>{ev.rohs_status || 'Unknown'}</strong>
                                  {ev.moisture_sensitivity_level ? ` • MSL: ${ev.moisture_sensitivity_level}` : ''}
                                </div>
                                <div className="text-[11px] text-slate-300">
                                  Raw Status: <strong>{ev.raw_product_status || 'Unavailable'}</strong> • Last Time Buy:{' '}
                                  <strong>{ev.last_time_buy_date ? ev.last_time_buy_date.slice(0, 10) : 'Not provided by DigiKey V4'}</strong> • EOL Date:{' '}
                                  <strong>{ev.eol_date ? ev.eol_date.slice(0, 10) : 'Not provided by DigiKey V4'}</strong>
                                  {ev.lifecycle_conflict_detected ? ' • Conflicting lifecycle flags (conservative UNKNOWN)' : ''}
                                </div>
                                {ev.packaging_stock_note && (
                                  <div className="text-[11px] text-amber-300/90">{ev.packaging_stock_note}</div>
                                )}
                                {ev.inventory_freshness_note && (
                                  <div className="text-[11px] text-slate-400">{ev.inventory_freshness_note}</div>
                                )}
                                {ev.variations.length > 0 && (
                                  <div className="space-y-1.5 pt-1">
                                    {ev.variations.map((v, idx) => (
                                      <div key={idx} className="p-2 rounded-lg bg-slate-900 border border-slate-800 text-[11px] space-y-1">
                                        <div className="flex flex-wrap items-center justify-between gap-2">
                                          <span className="font-semibold text-slate-200">
                                            {v.package_type || 'Standard'} ({v.digikey_product_number || 'DKPN N/A'})
                                          </span>
                                          <span className="text-slate-400">
                                            Stock: {v.available_stock ?? 'Unknown'} • MOQ {v.minimum_order_quantity ?? 'N/A'} • Inc {v.order_increment ?? 'N/A'}
                                          </span>
                                        </div>
                                        {v.pricing_tiers.length > 0 && (
                                          <div className="flex flex-wrap gap-2 font-mono text-[10px]">
                                            {v.pricing_tiers.map((t, tIdx) => (
                                              <span key={tIdx} className="px-1.5 py-0.5 rounded bg-slate-950 border border-slate-800 text-emerald-300">
                                                {t.break_quantity}+: {t.unit_price} {t.currency}
                                              </span>
                                            ))}
                                          </div>
                                        )}
                                      </div>
                                    ))}
                                  </div>
                                )}
                              </div>
                              <div className="space-y-2">
                                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                                  Technical Parameters (DigiKey Transient Data)
                                </div>
                                {ev.parameters.length === 0 ? (
                                  <div className="text-slate-500 italic">No parametric attributes returned.</div>
                                ) : (
                                  <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px]">
                                    {ev.parameters.slice(0, 10).map((p, idx) => (
                                      <div key={idx} className="flex justify-between gap-2 border-b border-slate-800/50 py-0.5">
                                        <span className="text-slate-500 truncate">{p.parameter_text}</span>
                                        <span className="text-slate-200 font-medium truncate">{p.value_text}</span>
                                      </div>
                                    ))}
                                  </div>
                                )}
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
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
