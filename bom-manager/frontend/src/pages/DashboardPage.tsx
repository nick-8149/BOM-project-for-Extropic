import { useState, useEffect } from 'react';
import { apiRequest } from '../api/client';
import {
  getAllTransientVerifications,
  getTransientVerification,
  type DashboardProvenance,
} from '../api/identityClient';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { useNavigate, Link } from 'react-router-dom';
import {
  formatFreshnessDisplay,
  formatProviderLabel,
  formatQuotaSummary,
  formatVerifiedTimestamp,
} from '../utils/lifecycleProvider';
import {
  isUsableTransientEvaluation,
  reconcileDashboardMetrics,
  type SessionSyncItem,
} from '../utils/sessionReconciliation';
import { 
  ResponsiveContainer, PieChart, Pie, Cell, BarChart, Bar, XAxis, YAxis, Tooltip 
} from 'recharts';
import { 
  LayoutDashboard, RefreshCw, FileText, Cpu, AlertTriangle, ShieldCheck, 
  Layers, Search, FileSpreadsheet, Truck, BellRing, Settings, 
  ArrowRight, ShieldAlert, CheckCircle, ExternalLink, HelpCircle, UploadCloud
} from 'lucide-react';

interface SummaryData {
  total_components: number;
  total_bom_items?: number;
  unique_components?: number;
  catalog_parts_count?: number;
  matched_components: number;
  catalog_matches?: number;
  unmatched_components?: number;
  verified_manufacturer_identities?: number;
  unresolved_identities?: number;
  verified_lifecycle_coverage?: number;
  verified_lifecycle_pct?: number;
  high_risk_components: number;
  obsolete_components: number;
  compliance_issues: number;
  unverified_compliance_count?: number;
  total_boms: number;
}

interface ComponentRequiringAttention {
  id: string;
  part_number: string;
  issue: string;
  risk_score: number;
  priority: string;
  lifecycle: string;
  provenance?: string;
  freshness_status?: string;
  refresh_required?: boolean;
  retrieved_at?: string | null;
  is_cached?: boolean;
  bom_id: string;
  bom_name: string;
}

interface EOLTimelineItem {
  part_number: string;
  eol_date: string;
  years_remaining: number;
  risk: string;
}

interface RecentBOM {
  id: string;
  name: string;
  uploaded_at: string;
  total_items: number;
  match_rate: number;
  risk_score: number;
  status: string;
}

interface SupplierRiskData {
  multi_source: number;
  limited_source: number;
  single_source: number;
  single_source_parts: Array<{
    id: string;
    part_number: string;
    supplier_name: string;
    supplier_part_number: string;
  }>;
}

interface ReplacementOpportunity {
  original_part_number: string;
  original_lifecycle: string;
  replacement_part_number: string;
  confidence_score: number;
  review_status: string;
}

interface AlertItem {
  id: string;
  severity: string;
  title: string;
  timestamp: string;
  description: string;
}

interface DashboardOverview {
  summary: SummaryData;
  provenance?: DashboardProvenance;
  lifecycle_distribution: Record<string, number>;
  risk_distribution: Record<string, number>;
  components_requiring_attention: ComponentRequiringAttention[];
  compliance_overview: {
    compliant: number;
    non_compliant: number;
    unknown: number;
  };
  eol_timeline: EOLTimelineItem[];
  recent_boms: RecentBOM[];
  match_quality: {
    matched: number;
    review: number;
    unmatched: number;
  };
  supplier_risk: SupplierRiskData;
  replacement_opportunities: ReplacementOpportunity[];
  recent_alerts: AlertItem[];
  session_sync_items?: SessionSyncItem[];
}

export default function DashboardPage() {
  const { token, user } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [data, setData] = useState<DashboardOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string>('');

  const [intelligentAlerts, setIntelligentAlerts] = useState<any[]>([]);

  const fetchDashboardData = async () => {
    setLoading(true);
    setError(null);
    try {
      const overview = await apiRequest<DashboardOverview>('/api/v1/dashboard/overview', { token });
      setData(overview);
      
      // Fetch top 5 critical intelligent alerts
      const alertsData = await apiRequest<any[]>('/api/v1/alerts/?severity=CRITICAL&status=ACTIVE&limit=5', { token });
      setIntelligentAlerts(alertsData);
      
      setLastUpdated(new Date().toLocaleTimeString());
    } catch (err: any) {
      console.error(err);
      setError(err.message || 'Failed to retrieve dashboard aggregation.');
      showToast('Could not load dashboard metrics.', 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDashboardData();
  }, [token]);

  if (loading && !data) {
    return (
      <div className="space-y-8 animate-fadeIn">
        {/* Header Skeleton */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-5 border-b border-slate-800/80">
          <div className="space-y-2">
            <div className="h-8 w-64 bg-slate-900 border border-slate-850 rounded-lg shimmer-bg" />
            <div className="h-4 w-96 bg-slate-900 border border-slate-850 rounded-lg shimmer-bg" />
          </div>
          <div className="h-10 w-32 bg-slate-900 border border-slate-850 rounded-lg shimmer-bg" />
        </div>

        {/* KPI Cards Skeleton */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
          {[...Array(6)].map((_, i) => (
            <div key={i} className="glass-panel rounded-xl p-5 h-24 shimmer-bg" />
          ))}
        </div>

        {/* Charts & Content Skeleton */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="glass-panel rounded-xl p-6 h-96 shimmer-bg" />
          <div className="glass-panel rounded-xl p-6 h-96 shimmer-bg" />
        </div>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[60vh] text-center space-y-4">
        <ShieldAlert className="w-16 h-16 text-red-500 animate-bounce" />
        <h2 className="text-xl font-extrabold text-white">Dashboard Loading Error</h2>
        <p className="text-slate-400 text-xs max-w-md">{error}</p>
        <button 
          onClick={fetchDashboardData}
          className="bg-blue-600 hover:bg-blue-500 text-white font-bold text-xs py-2.5 px-5 rounded-lg transition-colors flex items-center gap-2 cursor-pointer shadow-md shadow-blue-500/10"
        >
          <RefreshCw className="w-4 h-4" />
          Retry Fetching Data
        </button>
      </div>
    );
  }

  const baseSummary = data?.summary || {
    total_components: 0,
    matched_components: 0,
    high_risk_components: 0,
    obsolete_components: 0,
    compliance_issues: 0,
    total_boms: 0
  };
  const provenance = data?.provenance;
  const reconciled = reconcileDashboardMetrics(
    baseSummary,
    data?.lifecycle_distribution || {},
    data?.risk_distribution || {},
    data?.compliance_overview || { compliant: 0, non_compliant: 0, unknown: 0 },
    provenance,
    data?.session_sync_items,
    (row) => getTransientVerification(row.part_number, row.bom_item_id, row.resolved_mpn, row.canonical_manufacturer),
    getAllTransientVerifications()
  );

  const summary = {
    ...baseSummary,
    verified_lifecycle_coverage: reconciled.verified_lifecycle_coverage,
    verified_lifecycle_pct: reconciled.verified_lifecycle_pct,
    obsolete_components: reconciled.obsolete_components,
    high_risk_components: reconciled.high_risk_components,
    compliance_issues: reconciled.compliance_issues,
    unverified_compliance_count: reconciled.unverified_compliance_count,
  };

  const lifecycleData = Object.entries(reconciled.lifecycle_distribution).map(([name, value]) => {
    let fill = '#6b7280'; // grey
    if (name.toUpperCase() === 'ACTIVE') fill = '#10b981'; // status-active
    else if (name.toUpperCase() === 'NRND') fill = '#f59e0b'; // status-nrnd
    else if (name.toUpperCase() === 'OBSOLETE') fill = '#ef4444'; // status-obsolete
    else if (name.toUpperCase() === 'DEPRECATED') fill = '#f97316'; // status-deprecated
    return { name, value, fill };
  }).filter(d => d.value > 0);

  const riskData = Object.entries(reconciled.risk_distribution).map(([name, value]) => {
    let fill = '#3b82f6'; // blue
    if (name.toUpperCase() === 'CRITICAL') fill = '#7f1d1d'; // deep red
    else if (name.toUpperCase() === 'HIGH') fill = '#ef4444'; // red
    else if (name.toUpperCase() === 'MEDIUM') fill = '#f59e0b'; // amber
    else if (name.toUpperCase() === 'LOW') fill = '#10b981'; // green
    return { name, value, fill };
  });

  const totalCatalogParts = summary.total_components;
  const totalBomLines = summary.total_bom_items ?? summary.total_components;
  const matchRate = summary.total_components > 0 
    ? Math.round((summary.matched_components / summary.total_components) * 100) 
    : 0;

  const activeProviderLabel = provenance
    ? provenance.provider_display_name || formatProviderLabel(provenance.active_provider)
    : 'Unknown Source';
  const transientVerifiedCount = reconciled.session_transient_unique_count;
  const verifiedTotal = reconciled.effective_verified_real_unique;
  const effectiveHistoricalUnique = reconciled.effective_historical_nexar_unique;
  const effectiveFreshUnique = reconciled.effective_fresh_unique;
  const effectiveCompliancePct = totalBomLines > 0
    ? Math.round(((reconciled.compliance_overview.compliant + reconciled.compliance_overview.not_applicable) / totalBomLines) * 1000) / 10
    : 0;
  const quotaSummary = formatQuotaSummary(provenance?.rate_limit, provenance?.counter_scope);
  const dkGuard = (provenance as unknown as { outbound_guard?: { digikey?: { attempted?: number; blocked?: number; transmitted?: number } } })?.outbound_guard?.digikey;

  return (
    <div className="space-y-8 animate-fadeIn text-slate-200">
      {/* ── SECTION 1 — HEADER ── */}
      <div className="relative pb-5 border-b border-slate-800/80 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-slate-500 font-bold text-[10px] uppercase tracking-wider pl-1">
            <LayoutDashboard className="w-3.5 h-3.5 text-blue-500" />
            <span>BOM Overview Command Center</span>
            {lastUpdated && (
              <>
                <span className="text-slate-700">•</span>
                <span className="text-slate-400 font-medium lowercase">last fetched at {lastUpdated}</span>
              </>
            )}
          </div>
          <h1 className="text-2xl font-black tracking-tight text-white leading-none">
            BOM Intelligence Dashboard
          </h1>
          {user && (
            <p className="text-slate-400 text-xs font-semibold">
              Welcome back, <span className="text-blue-400">{user.username}</span> ({user.role}) — Monitoring operational EOL lifecycles.
            </p>
          )}
        </div>
        <div className="flex items-center gap-3">
          <button 
            onClick={fetchDashboardData}
            disabled={loading}
            className="p-2.5 bg-slate-900 hover:bg-slate-800 border border-slate-800 hover:border-slate-700 text-slate-300 rounded-xl transition-all cursor-pointer disabled:opacity-50 flex items-center justify-center gap-2 text-xs font-semibold"
            title="Reload metrics from database"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <Link 
            to="/upload" 
            className="bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-500 hover:to-indigo-500 text-white font-bold text-xs py-2.5 px-4 rounded-xl transition-all duration-300 shadow-lg shadow-blue-500/10 hover:shadow-blue-500/20 flex items-center gap-2"
          >
            <UploadCloud className="w-4 h-4" />
            Ingest BOM
          </Link>
        </div>
      </div>

      {/* ── QUICK ACTIONS PANEL (SECTION 13) ── */}
      <div className="glass-panel rounded-2xl p-4 flex flex-wrap items-center gap-3">
        <span className="text-[10px] font-bold uppercase text-slate-500 tracking-wider pl-2 mr-2">Quick Access:</span>
        <button onClick={() => navigate('/upload')} className="bg-slate-950/60 hover:bg-slate-850/80 border border-slate-850 hover:border-slate-700 text-slate-300 hover:text-white font-bold text-xs py-1.5 px-3.5 rounded-lg transition-all flex items-center gap-1.5 cursor-pointer">
          <UploadCloud className="w-3.5 h-3.5 text-blue-500" />
          <span>Upload BOM</span>
        </button>
        <button onClick={() => navigate('/search')} className="bg-slate-950/60 hover:bg-slate-850/80 border border-slate-850 hover:border-slate-700 text-slate-300 hover:text-white font-bold text-xs py-1.5 px-3.5 rounded-lg transition-all flex items-center gap-1.5 cursor-pointer">
          <Search className="w-3.5 h-3.5 text-blue-500" />
          <span>Search Part</span>
        </button>
        <button onClick={() => navigate('/reports')} className="bg-slate-950/60 hover:bg-slate-850/80 border border-slate-850 hover:border-slate-700 text-slate-300 hover:text-white font-bold text-xs py-1.5 px-3.5 rounded-lg transition-all flex items-center gap-1.5 cursor-pointer">
          <FileSpreadsheet className="w-3.5 h-3.5 text-blue-500" />
          <span>View Reports</span>
        </button>
        <button onClick={() => navigate('/lifecycle')} className="bg-slate-950/60 hover:bg-slate-850/80 border border-slate-850 hover:border-slate-700 text-slate-300 hover:text-white font-bold text-xs py-1.5 px-3.5 rounded-lg transition-all flex items-center gap-1.5 cursor-pointer">
          <ShieldAlert className="w-3.5 h-3.5 text-blue-500" />
          <span>View Lifecycle</span>
        </button>
        <button onClick={() => navigate('/compliance')} className="bg-slate-950/60 hover:bg-slate-850/80 border border-slate-850 hover:border-slate-700 text-slate-300 hover:text-white font-bold text-xs py-1.5 px-3.5 rounded-lg transition-all flex items-center gap-1.5 cursor-pointer">
          <ShieldCheck className="w-3.5 h-3.5 text-blue-500" />
          <span>View Compliance</span>
        </button>
        <button onClick={() => navigate('/replacements')} className="bg-slate-950/60 hover:bg-slate-850/80 border border-slate-850 hover:border-slate-700 text-slate-300 hover:text-white font-bold text-xs py-1.5 px-3.5 rounded-lg transition-all flex items-center gap-1.5 cursor-pointer">
          <Settings className="w-3.5 h-3.5 text-blue-500" />
          <span>View Replacements</span>
        </button>
      </div>

      {/* ── SECTION 2 — KPI CARDS ── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
        {/* KPI 1: Total BOM Items */}
        <div className="glass-panel rounded-2xl p-5 flex flex-col justify-between hover:border-slate-700 transition-all duration-200 group">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Total BOM Items</span>
            <Cpu className="w-4 h-4 text-blue-400 group-hover:scale-110 transition-transform" />
          </div>
          <div className="mt-3">
            <div className="text-2xl font-black text-white leading-none">{summary.total_bom_items ?? summary.total_components}</div>
            <div className="text-[9px] text-slate-500 font-semibold mt-1">
              {summary.unique_components ?? summary.total_components} unique • {summary.catalog_parts_count ?? 0} catalog parts
            </div>
          </div>
        </div>

        {/* KPI 2: Catalog Matches */}
        <div className="glass-panel rounded-2xl p-5 flex flex-col justify-between hover:border-slate-700 transition-all duration-200 group">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Catalog Matches</span>
            <CheckCircle className="w-4 h-4 text-emerald-400 group-hover:scale-110 transition-transform" />
          </div>
          <div className="mt-3">
            <div className="text-2xl font-black text-white leading-none">{summary.catalog_matches ?? summary.matched_components}</div>
            <div className="text-[9px] text-emerald-400 font-bold mt-1">
              {matchRate}% in local catalog • {summary.unmatched_components ?? 0} not in catalog
            </div>
          </div>
        </div>

        {/* KPI 3: High Risk */}
        <div className="glass-panel rounded-2xl p-5 flex flex-col justify-between hover:border-slate-700 transition-all duration-200 group">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">High Risk Items</span>
            <ShieldAlert className="w-4 h-4 text-red-500 group-hover:scale-110 transition-transform" />
          </div>
          <div className="mt-3">
            <div className="text-2xl font-black text-white leading-none">{summary.high_risk_components}</div>
            <div className="text-[9px] text-slate-500 font-semibold mt-1">Requires immediate attention</div>
          </div>
        </div>

        {/* KPI 4: Obsolete */}
        <div className="glass-panel rounded-2xl p-5 flex flex-col justify-between hover:border-slate-700 transition-all duration-200 group">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Confirmed Obsolete</span>
            <AlertTriangle className="w-4 h-4 text-amber-500 group-hover:scale-110 transition-transform" />
          </div>
          <div className="mt-3">
            <div className="text-2xl font-black text-white leading-none">{summary.obsolete_components}</div>
            <div className="text-[9px] font-bold mt-1 text-slate-400">
              {summary.obsolete_components > 0 ? (
                <span className="text-red-400">Immediate redesign review</span>
              ) : (summary.verified_lifecycle_coverage ?? 0) < totalBomLines ? (
                <span className="text-amber-400">
                  0 confirmed ({summary.verified_lifecycle_coverage ?? 0} verified • {Math.max(0, totalBomLines - (summary.verified_lifecycle_coverage ?? 0))} unverified)
                </span>
              ) : (
                <span className="text-emerald-400">All {totalBomLines} lines verified non-obsolete</span>
              )}
            </div>
          </div>
        </div>

        {/* KPI 5: Compliance */}
        <div className="glass-panel rounded-2xl p-5 flex flex-col justify-between hover:border-slate-700 transition-all duration-200 group">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Compliance Violations</span>
            <ShieldCheck className="w-4 h-4 text-teal-400 group-hover:scale-110 transition-transform" />
          </div>
          <div className="mt-3">
            <div className="text-2xl font-black text-white leading-none">{summary.compliance_issues}</div>
            <div className="text-[9px] text-slate-400 font-semibold mt-1">
              {summary.compliance_issues > 0 ? (
                <span className="text-red-400">{summary.compliance_issues} non-compliant • {summary.unverified_compliance_count ?? 0} unverified</span>
              ) : (
                <span>
                  0 confirmed ({reconciled.compliance_overview.compliant + reconciled.compliance_overview.not_applicable} verified {effectiveCompliancePct}% • {summary.unverified_compliance_count ?? 0} unverified)
                </span>
              )}
            </div>
          </div>
        </div>

        {/* KPI 6: BOMs Analyzed */}
        <div className="glass-panel rounded-2xl p-5 flex flex-col justify-between hover:border-slate-700 transition-all duration-200 group">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Total BOMs</span>
            <FileText className="w-4 h-4 text-blue-400 group-hover:scale-110 transition-transform" />
          </div>
          <div className="mt-3">
            <div className="text-2xl font-black text-white leading-none">{summary.total_boms}</div>
            <div className="text-[9px] text-slate-500 font-semibold mt-1">Uploaded in pipeline</div>
          </div>
        </div>
      </div>

      {/* ── SECTION 2.1 — IDENTITY & VERIFICATION SEPARATION ── */}
      <div className="glass-panel rounded-2xl p-4 grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs">
        <div>
          <div className="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Verified Mfr Identities</div>
          <div className="text-lg font-black text-emerald-400 mt-0.5">{summary.verified_manufacturer_identities ?? 0}</div>
          <div className="text-[10px] text-slate-500">Eligible for DigiKey lookup</div>
        </div>
        <div>
          <div className="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Unresolved Identities</div>
          <div className="text-lg font-black text-amber-400 mt-0.5">{summary.unresolved_identities ?? 0}</div>
          <div className="text-[10px] text-slate-500">Blocked until MPN/mfr review</div>
        </div>
        <div>
          <div className="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Verified Lifecycle Coverage</div>
          <div className="text-lg font-black text-blue-400 mt-0.5">
            {summary.verified_lifecycle_coverage ?? 0} / {summary.total_bom_items ?? summary.total_components}{' '}
            <span className="text-xs font-semibold text-slate-400">({summary.verified_lifecycle_pct ?? 0}%)</span>
          </div>
          <div className="text-[10px] text-slate-500">Real provider evidence only</div>
        </div>
        <div>
          <div className="text-[10px] uppercase font-bold text-slate-500 tracking-wider">Not in Local Catalog</div>
          <div className="text-lg font-black text-slate-200 mt-0.5">{summary.unmatched_components ?? 0}</div>
          <div className="text-[10px] text-slate-500">Absent from local DB (may still verify on DigiKey)</div>
        </div>
      </div>

      {/* ── SECTION 2.5 — LIFECYCLE PROVIDER PROVENANCE & TELEMETRY ── */}
      {provenance && (
        <div className="glass-panel rounded-2xl p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                Lifecycle Provenance:
              </span>
              <span
                className={`text-[10px] font-bold px-2.5 py-0.5 rounded-full border uppercase tracking-wider ${
                  provenance.is_live_provider_active || provenance.is_digikey_active
                    ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                    : 'bg-amber-500/10 text-amber-400 border-amber-500/30'
                }`}
              >
                Active: {activeProviderLabel}
              </span>
              <span className="text-[11px] text-slate-300 font-semibold">
                Verified Real (Unique): <strong className="text-white">{verifiedTotal}</strong>
                <span className="text-slate-500 ml-1.5">
                  (Persisted DB DigiKey: {provenance.verified_digikey_records ?? 0} • Session Transient DigiKey: {transientVerifiedCount} • Persisted Hist. Nexar Only: {effectiveHistoricalUnique}{reconciled.overlapped_historical_unique > 0 ? ` [${reconciled.overlapped_historical_unique} superseded in session]` : ''})
                </span>
              </span>
              {(typeof provenance.blocked_lookup_records === 'number' || typeof provenance.failed_lookup_records === 'number') && (
                <span className="text-[11px] text-slate-400">
                  Blocked: <strong className="text-amber-400">{provenance.blocked_lookup_records ?? 0}</strong> • Failed:{' '}
                  <strong className="text-red-400">{provenance.failed_lookup_records ?? 0}</strong>
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
              <span>
                Auth Calls: <strong className="text-slate-200">{provenance.provider_metrics ? provenance.provider_metrics.auth_requests : (dkGuard?.transmitted ? dkGuard.transmitted : 0)}</strong>
                {' • '}
                Product Calls: <strong className="text-slate-200">{provenance.provider_metrics ? provenance.provider_metrics.product_requests : 0}</strong>
                {dkGuard && typeof dkGuard.blocked === 'number' && dkGuard.blocked > 0 && (
                  <>
                    {' • '}Blocked Outbound: <strong className="text-amber-400">{dkGuard.blocked}</strong>
                  </>
                )}
              </span>
              <span>
                Daily Quota:{' '}
                <strong className={quotaSummary.isExhausted ? 'text-amber-400' : 'text-slate-200'}>
                  {quotaSummary.remainingText}
                </strong>{' '}
                / {quotaSummary.limitText}
              </span>
              <span className="text-[10px] text-slate-500">{quotaSummary.scopeLabel}</span>
            </div>
          </div>

          {quotaSummary.isExhausted && (
            <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400" />
              <span>
                Daily {activeProviderLabel} API quota is exhausted. Subsequent uncached lookups are halted; verified cached database records remain available.
              </span>
            </div>
          )}

          {(provenance.freshness_summary || provenance.cache_policy) && (
            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800/60 text-[11px] text-slate-400">
              {provenance.freshness_summary && (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
                    Cache Freshness:
                  </span>
                  <span className="text-emerald-400 font-semibold">
                    Fresh: {effectiveFreshUnique}
                  </span>
                  <span className="text-slate-700">•</span>
                  <span className="text-amber-400 font-semibold">
                    Stale: {provenance.freshness_summary.stale}
                  </span>
                  {typeof provenance.freshness_summary.historical === 'number' && (
                    <>
                      <span className="text-slate-700">•</span>
                      <span className="text-amber-300 font-semibold">
                        Historical: {effectiveHistoricalUnique}
                      </span>
                    </>
                  )}
                  <span className="text-slate-700">•</span>
                  <span className="text-red-400 font-semibold">
                    Expired: {provenance.freshness_summary.expired}
                  </span>
                  {provenance.freshness_summary.unknown > 0 && (
                    <>
                      <span className="text-slate-700">•</span>
                      <span className="text-slate-400 font-semibold">
                        Unknown Age: {provenance.freshness_summary.unknown}
                      </span>
                    </>
                  )}
                </div>
              )}
              {provenance.cache_policy && (
                <span className="text-[10px] text-slate-500">
                  DigiKey Cache Policy:{' '}
                  <strong className={provenance.cache_policy.persistent_storage_confirmed ? 'text-emerald-400' : 'text-amber-400'}>
                    {provenance.cache_policy.persistent_storage_confirmed
                      ? `Confirmed (${provenance.cache_policy.fresh_hours}h Fresh)`
                      : 'Transient Only (Portal Terms Unconfirmed — No Local DigiKey DB Retention)'}
                  </strong>
                </span>
              )}
            </div>
          )}
        </div>
      )}

      {/* ── CHARTS: SECTION 3 & SECTION 4 ── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* SECTION 3 — LIFECYCLE DISTRIBUTION */}
        <div className="glass-panel rounded-2xl p-6 lg:col-span-5 flex flex-col justify-between min-h-[350px]">
          <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Component Lifecycle Status
            </h3>
            <span className="text-[10px] text-slate-500 font-semibold">Click category to filter list</span>
          </div>
          
          {lifecycleData.length === 0 ? (
            <div className="flex-1 flex flex-col items-center justify-center text-center p-6">
              <HelpCircle className="w-8 h-8 text-slate-700 mb-2" />
              <p className="text-xs text-slate-500 italic">No lifecycle details seeded in the database.</p>
            </div>
          ) : (
            <div className="flex-1 flex flex-col justify-center">
              <div className="h-48">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={lifecycleData}
                      cx="50%"
                      cy="50%"
                      innerRadius={45}
                      outerRadius={65}
                      paddingAngle={3}
                      dataKey="value"
                      onClick={(data) => {
                        if (data && data.name) {
                          navigate(`/lifecycle?status=${data.name}`);
                        }
                      }}
                      className="cursor-pointer"
                    >
                      {lifecycleData.map((entry, index) => (
                        <Cell key={`cell-${index}`} fill={entry.fill} />
                      ))}
                    </Pie>
                    <Tooltip 
                      contentStyle={{ backgroundColor: '#030712', border: '1px solid #1f2937', borderRadius: '8px' }} 
                      itemStyle={{ color: '#fff', fontSize: '10px' }}
                    />
                  </PieChart>
                </ResponsiveContainer>
              </div>
              <div className="grid grid-cols-2 gap-2 mt-4 text-[10px] font-bold">
                {lifecycleData.map((item) => {
                  const pct = Math.round((item.value / totalCatalogParts) * 100) || 0;
                  return (
                    <div 
                      key={item.name} 
                      onClick={() => navigate('/lifecycle')}
                      className="flex items-center justify-between p-2 rounded bg-slate-950/45 border border-slate-900 hover:border-slate-800 cursor-pointer"
                    >
                      <div className="flex items-center gap-1.5">
                        <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: item.fill }} />
                        <span className="text-slate-400">{item.name}</span>
                      </div>
                      <span className="text-white">{item.value} ({pct}%)</span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* SECTION 4 — RISK DISTRIBUTION */}
        <div className="glass-panel rounded-2xl p-6 lg:col-span-7 flex flex-col justify-between min-h-[350px]">
          <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Risk Distribution
            </h3>
            <span className="text-[10px] text-slate-500 font-semibold">Active BOM items risk count</span>
          </div>

          <div className="h-64 flex-1">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={riskData}>
                <XAxis dataKey="name" stroke="#64748b" fontSize={10} tickLine={false} axisLine={false} />
                <YAxis stroke="#64748b" fontSize={10} tickLine={false} axisLine={false} allowDecimals={false} />
                <Tooltip 
                  contentStyle={{ backgroundColor: '#030712', border: '1px solid #1f2937', borderRadius: '8px' }}
                  itemStyle={{ fontSize: '10px' }}
                />
                <Bar 
                  dataKey="value" 
                  radius={[4, 4, 0, 0]}
                  onClick={() => {
                    navigate('/lifecycle');
                  }}
                  className="cursor-pointer"
                >
                  {riskData.map((entry, index) => (
                    <Cell key={`cell-${index}`} fill={entry.fill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* ── SECTION 5 — COMPONENTS REQUIRING ATTENTION ── */}
      <div className="glass-panel rounded-2xl p-6">
        <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-500" />
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Components Requiring Engineering Attention
            </h3>
          </div>
          <span className="text-[10px] text-slate-500 font-semibold">Highest risk components in active BOMs</span>
        </div>

        {!data?.components_requiring_attention || data.components_requiring_attention.length === 0 ? (
          <p className="text-xs text-slate-500 italic text-center py-6">No critical/high component alerts found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-800 text-[10px] uppercase font-bold text-slate-500 tracking-wider">
                  <th className="pb-3 pl-4">Part Number</th>
                  <th className="pb-3">Source BOM</th>
                  <th className="pb-3">Flagged Issue</th>
                  <th className="pb-3">Risk Score</th>
                  <th className="pb-3">Priority</th>
                  <th className="pb-3">Lifecycle</th>
                  <th className="pb-3 pr-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-900/60 text-xs">
                {data.components_requiring_attention.map((rawItem) => {
                  const tEv = getTransientVerification(rawItem.part_number, rawItem.id);
                  const hasLiveDk = isUsableTransientEvaluation(tEv);
                  const item = hasLiveDk && tEv
                    ? {
                        ...rawItem,
                        risk_score: tEv.transient_risk?.overall_risk_score ?? rawItem.risk_score,
                        lifecycle: tEv.lifecycle_status || rawItem.lifecycle,
                        provenance: 'digikey',
                        freshness_status: 'FRESH',
                        refresh_required: false,
                        is_cached: false,
                        retrieved_at: tEv.retrieved_at || rawItem.retrieved_at,
                      }
                    : rawItem;
                  return (
                  <tr key={item.id} className="hover:bg-slate-900/40 transition-colors duration-150">
                    <td className="py-3 pl-4 font-bold text-white tracking-wide">{item.part_number}</td>
                    <td className="py-3 font-semibold text-slate-400 text-[11px]">{item.bom_name}</td>
                    <td className="py-3 text-slate-300 font-medium">{item.issue}</td>
                    <td className="py-3 font-bold text-slate-100">{item.risk_score} / 100</td>
                    <td className="py-3">
                      <span className={`text-[9px] font-bold px-2 py-0.5 rounded border uppercase ${
                        item.priority === 'Critical' 
                          ? 'bg-red-950/80 border-red-500/30 text-red-400' 
                          : item.priority === 'High' 
                          ? 'bg-orange-950/80 border-orange-500/30 text-orange-400'
                          : 'bg-amber-950/80 border-amber-500/30 text-amber-400'
                      }`}>
                        {item.priority}
                      </span>
                    </td>
                    <td className="py-3">
                      {(() => {
                        const fresh = formatFreshnessDisplay(item.freshness_status, {
                          refreshRequired: item.refresh_required,
                          isCached: item.is_cached,
                        });
                        return (
                          <div className="flex flex-col gap-0.5">
                            <span className={`text-[10px] font-bold ${
                              !item.lifecycle || ['UNKNOWN', 'UNAVAILABLE', 'NOT AVAILABLE', 'UNRESOLVED', 'NULL', 'UNAVAILABLE (EXPIRED)'].includes(item.lifecycle.toUpperCase().trim())
                                ? 'text-slate-400'
                                : item.lifecycle.toUpperCase() === 'OBSOLETE'
                                ? 'text-red-400'
                                : item.lifecycle.toUpperCase() === 'EOL' || item.lifecycle.toUpperCase() === 'DEPRECATED'
                                ? 'text-orange-400'
                                : item.lifecycle.toUpperCase() === 'NRND'
                                ? 'text-amber-400'
                                : item.lifecycle.toUpperCase() === 'ACTIVE'
                                ? 'text-emerald-400'
                                : 'text-slate-400'
                            }`}>
                              {(!item.lifecycle || ['UNKNOWN', 'UNAVAILABLE', 'NOT AVAILABLE', 'UNRESOLVED', 'NULL'].includes(item.lifecycle.toUpperCase().trim()))
                                ? 'Unavailable'
                                : item.lifecycle}
                            </span>
                            <div className="flex items-center gap-1.5 flex-wrap">
                              {item.provenance && (
                                <span className="text-[8px] text-slate-500 font-semibold uppercase tracking-wider">
                                  {formatProviderLabel(item.provenance)}
                                </span>
                              )}
                              {item.freshness_status && (
                                <span className={`text-[8px] font-bold uppercase px-1 rounded ${fresh.badgeClass}`}>
                                  {fresh.label}
                                </span>
                              )}
                            </div>
                            {item.retrieved_at && (
                              <span className="text-[8px] text-slate-600 font-mono">
                                {formatVerifiedTimestamp(item.retrieved_at)}
                              </span>
                            )}
                          </div>
                        );
                      })()}
                    </td>
                    <td className="py-3 pr-4 text-right space-x-2">
                      <Link 
                        to={`/bom/${item.bom_id}`}
                        className="text-blue-500 hover:text-blue-400 transition-colors font-bold text-[10px]"
                      >
                        Review
                      </Link>
                      <span className="text-slate-800">|</span>
                      <Link 
                        to="/replacements"
                        className="text-slate-400 hover:text-slate-200 transition-colors font-bold text-[10px]"
                      >
                        Alternative
                      </Link>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* ── SECTION 6 — COMPLIANCE & SECTION 9 — MATCH QUALITY ── */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Compliance Visualization */}
        <div className="glass-panel rounded-2xl p-6 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                Compliance Overview
              </h3>
              <ShieldCheck className="w-4 h-4 text-teal-400" />
            </div>

            <div className="space-y-4 my-6">
              {/* RoHS Compliant Progress */}
              <div>
                <div className="flex justify-between text-xs font-bold text-slate-400 mb-1">
                  <span>RoHS Compliant</span>
                  <span>{reconciled.compliance_overview.compliant} Parts ({(Math.round((reconciled.compliance_overview.compliant || 0) / (totalBomLines || 1) * 1000) / 10)}%)</span>
                </div>
                <div className="w-full bg-slate-900 rounded-full h-2">
                  <div 
                    className="bg-emerald-500 h-2 rounded-full" 
                    style={{ width: `${Math.round((reconciled.compliance_overview.compliant || 0) / (totalBomLines || 1) * 1000) / 10}%` }} 
                  />
                </div>
              </div>

              {/* RoHS Non-Compliant Progress */}
              <div>
                <div className="flex justify-between text-xs font-bold text-slate-400 mb-1">
                  <span className="text-red-400">Non-Compliant (Violations)</span>
                  <span className="text-red-400">{reconciled.compliance_overview.non_compliant} Parts ({(Math.round((reconciled.compliance_overview.non_compliant || 0) / (totalBomLines || 1) * 1000) / 10)}%)</span>
                </div>
                <div className="w-full bg-slate-900 rounded-full h-2">
                  <div 
                    className="bg-red-500 h-2 rounded-full" 
                    style={{ width: `${Math.round((reconciled.compliance_overview.non_compliant || 0) / (totalBomLines || 1) * 1000) / 10}%` }} 
                  />
                </div>
              </div>

              {/* RoHS Unknown Progress */}
              <div>
                <div className="flex justify-between text-xs font-bold text-slate-400 mb-1">
                  <span>Unknown / Unverified</span>
                  <span>{reconciled.compliance_overview.unknown} Parts ({(Math.round((reconciled.compliance_overview.unknown || 0) / (totalBomLines || 1) * 1000) / 10)}%)</span>
                </div>
                <div className="w-full bg-slate-900 rounded-full h-2">
                  <div 
                    className="bg-slate-700 h-2 rounded-full" 
                    style={{ width: `${Math.round((reconciled.compliance_overview.unknown || 0) / (totalBomLines || 1) * 1000) / 10}%` }} 
                  />
                </div>
              </div>
            </div>
          </div>

          <Link 
            to="/compliance" 
            className="text-xs font-bold text-blue-500 hover:text-blue-400 transition-colors flex items-center gap-1.5 self-start pt-2 group"
          >
            <span>View Compliance Issues</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-1 transition-transform" />
          </Link>
        </div>

        {/* Section 9: Match Quality */}
        <div className="glass-panel rounded-2xl p-6 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                Match Quality Statistics
              </h3>
              <Layers className="w-4 h-4 text-blue-400" />
            </div>

            <div className="space-y-4 my-6">
              {/* Matched items */}
              <div>
                <div className="flex justify-between text-xs font-bold text-slate-400 mb-1">
                  <span>Local Catalog Matched</span>
                  <span>{data?.match_quality.matched} Items ({Math.round((data?.match_quality.matched || 0) / ((data?.match_quality.matched || 0) + (data?.match_quality.review || 0) + (data?.match_quality.unmatched || 0) || 1) * 100)}%)</span>
                </div>
                <div className="w-full bg-slate-900 rounded-full h-2">
                  <div 
                    className="bg-emerald-500 h-2 rounded-full" 
                    style={{ width: `${Math.round((data?.match_quality.matched || 0) / ((data?.match_quality.matched || 0) + (data?.match_quality.review || 0) + (data?.match_quality.unmatched || 0) || 1) * 100)}%` }} 
                  />
                </div>
              </div>

              {/* Review items */}
              <div>
                <div className="flex justify-between text-xs font-bold text-slate-400 mb-1">
                  <span>Catalog Review Needed</span>
                  <span>{data?.match_quality.review} Items ({Math.round((data?.match_quality.review || 0) / ((data?.match_quality.matched || 0) + (data?.match_quality.review || 0) + (data?.match_quality.unmatched || 0) || 1) * 100)}%)</span>
                </div>
                <div className="w-full bg-slate-900 rounded-full h-2">
                  <div 
                    className="bg-amber-500 h-2 rounded-full" 
                    style={{ width: `${Math.round((data?.match_quality.review || 0) / ((data?.match_quality.matched || 0) + (data?.match_quality.review || 0) + (data?.match_quality.unmatched || 0) || 1) * 100)}%` }} 
                  />
                </div>
              </div>

              {/* Unmatched items */}
              <div>
                <div className="flex justify-between text-xs font-bold text-slate-400 mb-1">
                  <span>Not in Local Catalog</span>
                  <span>{data?.match_quality.unmatched} Items ({Math.round((data?.match_quality.unmatched || 0) / ((data?.match_quality.matched || 0) + (data?.match_quality.review || 0) + (data?.match_quality.unmatched || 0) || 1) * 100)}%)</span>
                </div>
                <div className="w-full bg-slate-900 rounded-full h-2">
                  <div 
                    className="bg-red-500 h-2 rounded-full" 
                    style={{ width: `${Math.round((data?.match_quality.unmatched || 0) / ((data?.match_quality.matched || 0) + (data?.match_quality.review || 0) + (data?.match_quality.unmatched || 0) || 1) * 100)}%` }} 
                  />
                </div>
              </div>
            </div>
          </div>

          <Link 
            to="/upload" 
            className="text-xs font-bold text-blue-500 hover:text-blue-400 transition-colors flex items-center gap-1.5 self-start pt-2 group"
          >
            <span>Ingest new BOM items for matching</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-1 transition-transform" />
          </Link>
        </div>
      </div>

      {/* ── SECTION 7 — EOL TIMELINE & SECTION 10 — SUPPLIER RISK ── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* EOL TIMELINE */}
        <div className="glass-panel rounded-2xl p-6 lg:col-span-6 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                EOL Forecast Timeline
              </h3>
              <ShieldAlert className="w-4 h-4 text-amber-500" />
            </div>

            {!data?.eol_timeline || data.eol_timeline.length === 0 ? (
              <p className="text-xs text-slate-500 italic py-6 text-center">No EOL forecast dates set.</p>
            ) : (
              <div className="space-y-3.5 my-4">
                {data.eol_timeline.slice(0, 5).map((item) => (
                  <div key={item.part_number} className="flex items-center justify-between p-2.5 rounded bg-slate-950/40 border border-slate-900/60">
                    <div className="space-y-0.5">
                      <div className="text-xs font-bold text-white">{item.part_number}</div>
                      <div className="text-[10px] text-slate-500">EOL Date: {item.eol_date}</div>
                    </div>
                    <div className="text-right space-y-1">
                      <div className="text-[11px] font-extrabold text-slate-300">
                        {item.years_remaining} years remaining
                      </div>
                      <span className={`text-[8px] font-bold px-1.5 py-0.5 rounded border uppercase ${
                        item.risk === 'Critical' 
                          ? 'bg-red-950/80 border-red-500/30 text-red-400' 
                          : item.risk === 'High' 
                          ? 'bg-orange-950/80 border-orange-500/30 text-orange-400'
                          : 'bg-amber-950/80 border-amber-500/30 text-amber-400'
                      }`}>
                        {item.risk} Risk
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <Link 
            to="/lifecycle" 
            className="text-xs font-bold text-blue-500 hover:text-blue-400 transition-colors flex items-center gap-1.5 self-start pt-2 group"
          >
            <span>View Lifecycle EOL Details</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-1 transition-transform" />
          </Link>
        </div>

        {/* SECTION 10 — SUPPLIER RISK */}
        <div className="glass-panel rounded-2xl p-6 lg:col-span-6 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                Supplier Sourcing Risk
              </h3>
              <Truck className="w-4 h-4 text-blue-400" />
            </div>

            <div className="grid grid-cols-3 gap-2 text-center my-4">
              <div className="p-3.5 rounded bg-slate-950/60 border border-slate-900">
                <div className="text-lg font-black text-emerald-400">{data?.supplier_risk.multi_source}</div>
                <div className="text-[9px] text-slate-400 font-bold uppercase mt-1">Multi-Sourced</div>
              </div>
              <div className="p-3.5 rounded bg-slate-950/60 border border-slate-900">
                <div className="text-lg font-black text-amber-400">{data?.supplier_risk.limited_source}</div>
                <div className="text-[9px] text-slate-400 font-bold uppercase mt-1">Limited Source</div>
              </div>
              <div className="p-3.5 rounded bg-slate-950/60 border border-slate-900 border-red-500/20">
                <div className="text-lg font-black text-red-500">{data?.supplier_risk.single_source}</div>
                <div className="text-[9px] text-red-400 font-bold uppercase mt-1">Single Source</div>
              </div>
            </div>

            {/* List Single Source Parts */}
            <div>
              <div className="text-[9px] font-bold text-slate-500 uppercase tracking-widest pl-1 mb-2">
                Single Sourced Parts Listing
              </div>
              {!data?.supplier_risk.single_source_parts || data.supplier_risk.single_source_parts.length === 0 ? (
                <p className="text-xs text-slate-500 italic py-2 text-center">No single-sourced component risk identified.</p>
              ) : (
                <div className="space-y-2 max-h-40 overflow-y-auto pr-1">
                  {data.supplier_risk.single_source_parts.slice(0, 3).map((part) => (
                    <div key={part.id} className="flex justify-between items-center p-2 rounded bg-slate-950/30 border border-slate-900 text-xs">
                      <span className="font-bold text-slate-300">{part.part_number}</span>
                      <span className="text-[10px] text-slate-400 font-medium">Sourced only by: <span className="text-amber-500 font-bold">{part.supplier_name}</span></span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          <Link 
            to="/suppliers" 
            className="text-xs font-bold text-blue-500 hover:text-blue-400 transition-colors flex items-center gap-1.5 self-start pt-4 group"
          >
            <span>Review Supplier Risk</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-1 transition-transform" />
          </Link>
        </div>
      </div>

      {/* ── SECTION 11 — REPLACEMENTS & SECTION 12 — RECENT ALERTS ── */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* REPLACEMENTS OPPORTUNITIES */}
        <div className="glass-panel rounded-2xl p-6 lg:col-span-6 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                Obsolete Part Replacement Candidates
              </h3>
              <Settings className="w-4 h-4 text-blue-400" />
            </div>

            {!data?.replacement_opportunities || data.replacement_opportunities.length === 0 ? (
              <p className="text-xs text-slate-500 italic py-6 text-center">No current replacement opportunities available.</p>
            ) : (
              <div className="overflow-x-auto my-3">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-800 text-[10px] uppercase font-bold text-slate-500 tracking-wider">
                      <th className="pb-2">Original Part</th>
                      <th className="pb-2">Lifecycle</th>
                      <th className="pb-2">Alternative candidate</th>
                      <th className="pb-2">Match confidence</th>
                      <th className="pb-2 text-right">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-900/60 text-xs">
                    {data.replacement_opportunities.map((item, idx) => (
                      <tr key={idx} className="hover:bg-slate-900/20">
                        <td className="py-2.5 font-bold text-slate-300">{item.original_part_number}</td>
                        <td className="py-2.5 text-red-400 font-bold uppercase text-[9px]">{item.original_lifecycle}</td>
                        <td className="py-2.5 font-bold text-emerald-400">{item.replacement_part_number}</td>
                        <td className="py-2.5 font-bold">{item.confidence_score}%</td>
                        <td className="py-2.5 text-right font-medium text-slate-400 text-[10px]">{item.review_status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <Link 
            to="/replacements" 
            className="text-xs font-bold text-blue-500 hover:text-blue-400 transition-colors flex items-center gap-1.5 self-start pt-2 group"
          >
            <span>View Replacements</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-1 transition-transform" />
          </Link>
        </div>

        {/* SECTION 12 — ACTION REQUIRED (INTELLIGENT ALERTS) */}
        <div className="glass-panel rounded-2xl p-6 lg:col-span-6 flex flex-col justify-between border-red-500/20 shadow-[0_0_15px_rgba(239,68,68,0.05)]">
          <div>
            <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
              <h3 className="text-xs font-bold uppercase tracking-wider text-red-400">
                Action Required (Critical Alerts)
              </h3>
              <BellRing className="w-4 h-4 text-red-500 animate-pulse" />
            </div>

            {intelligentAlerts.length === 0 ? (
              <p className="text-xs text-slate-500 italic py-6 text-center">No critical alerts currently require action.</p>
            ) : (
              <div className="space-y-3.5 my-3">
                {intelligentAlerts.map((alert) => (
                  <div key={alert.id} className="flex gap-3 p-3 rounded bg-red-950/20 border border-red-900/30">
                    <div className="shrink-0 pt-0.5">
                      <ShieldAlert className="w-4 h-4 text-red-500" />
                    </div>
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex justify-between items-start">
                        <h4 className="text-xs font-extrabold text-white truncate">{alert.title}</h4>
                        <span className="text-[9px] text-slate-500 font-semibold">{new Date(alert.created_at).toLocaleDateString()}</span>
                      </div>
                      <p className="text-[11px] text-slate-400 line-clamp-2 leading-relaxed">{alert.message}</p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <Link 
            to="/alerts" 
            className="text-xs font-bold text-red-500 hover:text-red-400 transition-colors flex items-center gap-1.5 self-start pt-2 group"
          >
            <span>Go to Intelligent Alerts Hub</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-1 transition-transform" />
          </Link>
        </div>
      </div>

      {/* ── SECTION 8 — RECENT BOM UPLOADS ── */}
      <div className="glass-panel rounded-2xl p-6">
        <div className="flex items-center justify-between border-b border-slate-800/80 pb-3 mb-4">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
            Recent BOM Upload Activity
          </h3>
          <span className="text-[10px] text-slate-500 font-semibold">Real-time matching resolution statuses</span>
        </div>

        {!data?.recent_boms || data.recent_boms.length === 0 ? (
          <p className="text-xs text-slate-500 italic text-center py-6">No BOMs uploaded in your account yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-800 text-[10px] uppercase font-bold text-slate-500 tracking-wider">
                  <th className="pb-3 pl-4">BOM Name</th>
                  <th className="pb-3">Uploaded Date</th>
                  <th className="pb-3">Total Components</th>
                  <th className="pb-3">Match Rate</th>
                  <th className="pb-3">Risk Score</th>
                  <th className="pb-3">Status</th>
                  <th className="pb-3 pr-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-900/60 text-xs text-slate-350">
                {data.recent_boms.map((bom) => (
                  <tr key={bom.id} className="hover:bg-slate-900/30 transition-colors duration-150">
                    <td className="py-3.5 pl-4 font-bold text-slate-200">{bom.name}</td>
                    <td className="py-3.5 font-medium text-slate-400">
                      {new Date(bom.uploaded_at).toLocaleString()}
                    </td>
                    <td className="py-3.5 font-semibold">{bom.total_items} items</td>
                    <td className="py-3.5">
                      <div className="flex items-center gap-2">
                        <div className="w-24 bg-slate-900 rounded-full h-1.5 overflow-hidden">
                          <div 
                            className="bg-emerald-500 h-1.5 rounded-full" 
                            style={{ width: `${bom.match_rate}%` }} 
                          />
                        </div>
                        <span className="font-bold text-[10px]">{bom.match_rate}%</span>
                      </div>
                    </td>
                    <td className="py-3.5 font-bold">
                      <span className={bom.risk_score >= 70 ? 'text-red-400' : bom.risk_score >= 40 ? 'text-amber-400' : 'text-emerald-400'}>
                        {bom.risk_score} / 100
                      </span>
                    </td>
                    <td className="py-3.5">
                      <span className={`text-[9px] font-bold px-2 py-0.5 rounded border ${
                        bom.status === 'Completed' 
                          ? 'bg-emerald-950/80 border-emerald-500/20 text-emerald-400' 
                          : bom.status === 'Failed' 
                          ? 'bg-red-950/80 border-red-500/20 text-red-400' 
                          : 'bg-amber-950/80 border-amber-500/20 text-amber-400'
                      }`}>
                        {bom.status}
                      </span>
                    </td>
                    <td className="py-3.5 pr-4 text-right">
                      <Link 
                        to={`/bom/${bom.id}`} 
                        className="bg-blue-600 hover:bg-blue-500 text-white font-bold text-[10px] px-3 py-1.5 rounded transition-all shadow shadow-blue-500/10 inline-flex items-center gap-1 group cursor-pointer"
                      >
                        <span>View Results</span>
                        <ExternalLink className="w-3 h-3 group-hover:scale-110 transition-transform" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
