import { useState, useEffect } from 'react';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { Search, Cpu, ArrowUpRight, Shield, ShieldCheck, RefreshCw, ExternalLink, FileText } from 'lucide-react';
import { Link } from 'react-router-dom';
import {
  fetchSinglePartProductDetails,
  getTransientVerification,
  type TransientProductEvaluation,
} from '../api/identityClient';
import { formatLifecycleErrorMessage, isSafeHttpUrl } from '../utils/lifecycleProvider';

interface Part {
  id: string;
  part_number: string;
  description: string;
  category: string;
  package_type: string;
  standard_cert: string;
}

interface BOMSearchMatch {
  bom_item_id: string;
  bom_id: string;
  bom_name: string | null;
  part_number: string;
  description: string | null;
  manufacturer: string | null;
  quantity?: number | null;
  validation_status: string;
  matched_part_id: string | null;
  resolved_mpn?: string | null;
  canonical_manufacturer?: string | null;
  identity_status?: string;
  identity_lookup_allowed?: boolean;
}

export default function PartSearchPage() {
  const { token } = useAuth();
  const [query, setQuery] = useState('');
  const [parts, setParts] = useState<Part[]>([]);
  const [bomMatches, setBomMatches] = useState<BOMSearchMatch[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [liveEval, setLiveEval] = useState<TransientProductEvaluation | null>(null);
  const [liveError, setLiveError] = useState('');

  const handleVerifyBomMatch = async (bm: BOMSearchMatch) => {
    if (!token || verifyingId) return;
    const mfr = bm.canonical_manufacturer || bm.manufacturer || '';
    const mpn = bm.resolved_mpn || bm.part_number;
    if (!mfr || !mpn) return;
    setVerifyingId(bm.bom_item_id);
    setLiveError('');
    try {
      const ev = await fetchSinglePartProductDetails(token, {
        part_number: mpn,
        manufacturer: mfr,
        required_quantity: bm.quantity !== null && bm.quantity !== undefined && bm.quantity > 0 ? bm.quantity : null,
        quantity_missing: bm.quantity === null || bm.quantity === undefined,
        bom_item_id: bm.bom_item_id,
        use_product_details_endpoint: false,
      });
      setLiveEval(ev);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Live DigiKey verification failed.';
      setLiveError(formatLifecycleErrorMessage(msg));
    } finally {
      setVerifyingId(null);
    }
  };

  // Initial parts load
  useEffect(() => {
    setLoading(true);
    Promise.all([
      apiRequest<Part[]>('/api/v1/parts', { token }),
      apiRequest<BOMSearchMatch[]>('/api/v1/parts/bom-search', { token }),
    ])
      .then(([catParts, bomItems]) => {
        setParts(catParts);
        setBomMatches(bomItems);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [token]);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      const catPath = query.trim()
        ? `/api/v1/parts/search?q=${encodeURIComponent(query)}`
        : '/api/v1/parts';
      const bomPath = `/api/v1/parts/bom-search?q=${encodeURIComponent(query.trim())}`;
      const [results, bomResults] = await Promise.all([
        apiRequest<Part[]>(catPath, { token }),
        apiRequest<BOMSearchMatch[]>(bomPath, { token }),
      ]);
      setParts(results);
      setBomMatches(bomResults);
    } catch (err: any) {
      setError(err.message || 'Search failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-8 animate-fadeIn">
      {/* Header */}
      <div className="pb-5 border-b border-slate-800/80 space-y-1">
        <h1 className="text-3xl font-extrabold tracking-tight bg-gradient-to-r from-white via-slate-100 to-slate-400 bg-clip-text text-transparent flex items-center gap-3">
          <Search className="w-8 h-8 text-blue-500 glow-blue rounded" />
          Component Catalog Search
        </h1>
        <p className="text-slate-400 text-sm font-medium">Query local hardware catalogs, retrieve EOL estimations, standards compliance, and alternates.</p>
      </div>

      {/* Search Form Panel */}
      <div className="glass-panel rounded-2xl p-6">
        <form onSubmit={handleSearch} className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <span className="absolute inset-y-0 left-0 pl-3.5 flex items-center text-slate-500 pointer-events-none">
              <Search className="w-4 h-4" />
            </span>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-full bg-slate-950/80 border border-slate-850 rounded-xl py-2.5 pl-10 pr-4 text-xs text-slate-200 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500/30 transition-all placeholder:text-slate-650"
              placeholder="Search by part number, category, standards, description..."
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-500 hover:to-indigo-500 text-white font-semibold text-xs px-6 py-2.5 rounded-xl transition-all duration-300 shadow-md shadow-blue-600/10 disabled:opacity-50 cursor-pointer text-center"
          >
            {loading ? 'Searching...' : 'Search Catalog'}
          </button>
        </form>

        {error && (
          <div className="mt-4 bg-red-500/10 border border-red-500/20 text-red-400 text-xs rounded-xl p-3 flex items-center gap-2">
            <Shield className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
      </div>

      {/* Search Results */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 animate-fadeIn">
          <div className="glass-panel rounded-2xl p-6 h-40 shimmer-bg" />
          <div className="glass-panel rounded-2xl p-6 h-40 shimmer-bg" />
          <div className="glass-panel rounded-2xl p-6 h-40 shimmer-bg" />
        </div>
      ) : parts.length === 0 ? (
        <div className="glass-panel rounded-2xl p-12 text-center text-slate-500 text-xs italic">
          No components matched the specified parameters in your local repository.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {parts.map((part) => (
            <div 
              key={part.id} 
              className="glass-panel glass-panel-hover rounded-2xl p-5 flex flex-col justify-between group relative overflow-hidden"
            >
              <div>
                <div className="flex items-center justify-between mb-4">
                  <div className="flex items-center gap-2 text-blue-400">
                    <Cpu className="w-4 h-4" />
                    <span className="text-[9px] font-bold uppercase tracking-wider bg-blue-500/10 border border-blue-500/10 px-2 py-0.5 rounded-full">
                      {part.category || 'Component'}
                    </span>
                  </div>
                  {part.standard_cert && (
                    <span className="text-[9px] bg-slate-950/80 text-slate-400 border border-slate-850 px-2.5 py-0.5 rounded-full font-bold uppercase tracking-wider">
                      {part.standard_cert}
                    </span>
                  )}
                </div>
                
                <h3 className="font-extrabold text-base text-slate-200 group-hover:text-blue-400 transition-colors duration-150 mb-2 truncate">
                  {part.part_number}
                </h3>
                
                <p className="text-slate-400 text-xs leading-relaxed line-clamp-3 mb-6">
                  {part.description || 'No datasheet description populated in local catalog parameters.'}
                </p>
              </div>

              <div className="flex items-center justify-between border-t border-slate-800/40 pt-4 text-[10px] text-slate-500 font-bold uppercase tracking-wider">
                <span>Pkg: {part.package_type || 'Unknown'}</span>
                <Link
                  to={`/parts/${part.id}`}
                  className="flex items-center gap-1 text-blue-500 hover:text-blue-400 font-bold transition-colors group-hover:underline"
                >
                  Details
                  <ArrowUpRight className="w-3.5 h-3.5" />
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* User Uploaded BOM Items Matching Search */}
      <div className="glass-panel rounded-2xl p-6 space-y-4">
        <div className="flex items-center justify-between border-b border-slate-800/60 pb-3">
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
            Uploaded BOM Line Items ({bomMatches.length})
          </h3>
          <Link to="/identity-resolution" className="text-[11px] text-blue-400 hover:underline font-semibold">
            Open Identity Resolution →
          </Link>
        </div>

        {liveError && (
          <div className="bg-red-500/10 border border-red-500/20 text-red-400 text-xs rounded-xl p-3">
            {liveError}
          </div>
        )}

        {liveEval && (
          <div className="bg-emerald-950/25 border border-emerald-500/30 rounded-xl p-4 space-y-2 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-bold text-emerald-300 flex items-center gap-2">
                <ShieldCheck className="w-4 h-4" />
                DigiKey V4 Live Transient Verification: {liveEval.manufacturer_part_number || liveEval.part_number} ({liveEval.manufacturer})
              </div>
              <span className="text-[10px] px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300">
                Transient Session Only (Not Saved to DB)
              </span>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-6 gap-3 pt-1">
              <div><span className="text-slate-500 block text-[10px]">Lifecycle</span><strong className="text-white">{liveEval.lifecycle_status || 'UNKNOWN'}</strong></div>
              <div><span className="text-slate-500 block text-[10px]">EOL / LTB</span><strong className="text-slate-200">{liveEval.eol_date ? liveEval.eol_date.slice(0, 10) : liveEval.last_time_buy_date ? `LTB ${liveEval.last_time_buy_date.slice(0, 10)}` : 'Not provided'}</strong></div>
              <div><span className="text-slate-500 block text-[10px]">Stock</span><strong className="text-slate-200">{liveEval.available_stock ?? 'Unknown'}</strong></div>
              <div><span className="text-slate-500 block text-[10px]">Unit Price</span><strong className="text-slate-200">{liveEval.unit_price ? `${liveEval.unit_price} ${liveEval.currency || ''}` : 'Unavailable'}</strong></div>
              <div><span className="text-slate-500 block text-[10px]">RoHS</span><strong className="text-slate-200">{liveEval.rohs_status || 'Unknown'}</strong></div>
              <div className="flex items-end gap-2">
                {isSafeHttpUrl(liveEval.datasheet_url) && liveEval.datasheet_url && (
                  <a href={liveEval.datasheet_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-blue-400 hover:underline font-semibold">
                    <FileText className="w-3.5 h-3.5" /> Datasheet
                  </a>
                )}
                {isSafeHttpUrl(liveEval.product_url) && liveEval.product_url && (
                  <a href={liveEval.product_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-emerald-400 hover:underline font-semibold">
                    <ExternalLink className="w-3.5 h-3.5" /> DigiKey
                  </a>
                )}
              </div>
            </div>
          </div>
        )}

        {bomMatches.length === 0 ? (
          <div className="text-slate-500 text-xs italic py-4">No matching BOM items found.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[10px] uppercase font-bold text-slate-500">
                  <th className="pb-2">BOM</th>
                  <th className="pb-2">Part Number</th>
                  <th className="pb-2">Description</th>
                  <th className="pb-2">Manufacturer</th>
                  <th className="pb-2">Catalog Status</th>
                  <th className="pb-2 text-right">DigiKey Verify</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/40 text-slate-300">
                {bomMatches.slice(0, 25).map((bm) => {
                  const cachedEv = getTransientVerification(
                    bm.part_number,
                    bm.bom_item_id,
                    bm.resolved_mpn,
                    bm.canonical_manufacturer || bm.manufacturer
                  );
                  return (
                  <tr key={bm.bom_item_id}>
                    <td className="py-2.5 text-slate-400">{bm.bom_name || bm.bom_id}</td>
                    <td className="py-2.5 font-mono font-bold">
                      {bm.matched_part_id ? (
                        <Link to={`/parts/${bm.matched_part_id}`} className="text-blue-400 hover:underline">
                          {bm.part_number}
                        </Link>
                      ) : (
                        bm.part_number
                      )}
                    </td>
                    <td className="py-2.5 text-slate-400 max-w-[200px] truncate">{bm.description || '—'}</td>
                    <td className="py-2.5 text-slate-400 max-w-[220px] truncate">{bm.canonical_manufacturer || bm.manufacturer || '—'}</td>
                    <td className="py-2.5">
                      <Link to={`/bom/${bm.bom_id}`} className="text-[11px] text-blue-400 hover:underline">
                        {bm.validation_status?.toLowerCase() === 'unmatched'
                          ? 'Not in Local Catalog'
                          : bm.validation_status?.toLowerCase() === 'matched'
                          ? 'Local Catalog Matched'
                          : bm.validation_status}
                      </Link>
                    </td>
                    <td className="py-2.5 text-right">
                      {cachedEv && cachedEv.lifecycle_status ? (
                        <button
                          type="button"
                          onClick={() => setLiveEval(cachedEv)}
                          className="text-[11px] font-bold text-emerald-400 hover:underline cursor-pointer"
                        >
                          DigiKey: {cachedEv.lifecycle_status}
                        </button>
                      ) : bm.identity_lookup_allowed ? (
                        <button
                          type="button"
                          onClick={() => handleVerifyBomMatch(bm)}
                          disabled={verifyingId !== null}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded bg-emerald-600/20 hover:bg-emerald-600/40 text-emerald-300 border border-emerald-500/30 text-[10px] font-bold cursor-pointer disabled:opacity-50"
                        >
                          {verifyingId === bm.bom_item_id ? (
                            <><RefreshCw className="w-3 h-3 animate-spin" /> Checking...</>
                          ) : (
                            <><ShieldCheck className="w-3 h-3" /> Verify DigiKey</>
                          )}
                        </button>
                      ) : (
                        <span className="text-[10px] text-slate-600">{bm.identity_status || 'Blocked'}</span>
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
