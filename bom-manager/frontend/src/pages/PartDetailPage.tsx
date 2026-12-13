import { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import {
  ArrowLeft, Cpu, Globe, Award, CheckCircle2, AlertTriangle, Calendar, ExternalLink, Mail, MapPin,
  Package, RefreshCw, FileText, XCircle, ShieldCheck
} from 'lucide-react';
import LifecycleBadge from '../components/LifecycleBadge';
import RoHSBadge from '../components/RoHSBadge';
import {
  fetchSinglePartProductDetails,
  type TransientProductEvaluation,
} from '../api/identityClient';
import {
  formatLifecycleErrorMessage,
  formatStockAvailabilityDisplay,
  isSafeHttpUrl,
} from '../utils/lifecycleProvider';

interface Manufacturer {
  name: string;
  code: string;
  country_of_origin: string;
  website: string;
}

interface PartManufacturer {
  id: string;
  manufacturer: Manufacturer;
  manufacturer_part_number: string;
  is_primary: boolean;
}

interface Supplier {
  name: string;
  code: string;
  location: string;
  contact_email: string;
  contact_phone: string;
  status: string;
  is_authorized: boolean;
}

interface PartSupplier {
  id: string;
  supplier: Supplier;
  supplier_part_number: string;
  is_approved: boolean;
}

interface LifecycleInfo {
  lifecycle_status: string | null;
  eol_date: string | null;
  years_to_eol: number | null;
  last_verified: string | null;
  source: string | null;
  provider?: string | null;
  lookup_status?: string | null;
}

interface ComplianceInfo {
  rohs_status: string | null;
  rohs_directive_ref: string | null;
  certificate_link: string | null;
}

interface PartDetail {
  id: string;
  part_number: string;
  description: string;
  category: string;
  package_type: string;
  standard_cert: string;
  notes: string;
  created_at: string;
  updated_at: string;
  manufacturers: PartManufacturer[];
  suppliers: PartSupplier[];
  lifecycle_info: LifecycleInfo | null;
  compliance_info: ComplianceInfo | null;
}

export default function PartDetailPage() {
  const { partId } = useParams<{ partId: string }>();
  const { token } = useAuth();
  const [part, setPart] = useState<PartDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  // Transient-only DigiKey Product Details state (React memory only — cleared on navigation/unmount)
  const [requiredQty, setRequiredQty] = useState<number>(1);
  const [includePcn, setIncludePcn] = useState<boolean>(false);
  const [productLoading, setProductLoading] = useState(false);
  const [productError, setProductError] = useState<string | null>(null);
  const [productDetails, setProductDetails] = useState<TransientProductEvaluation | null>(null);

  useEffect(() => {
    return () => {
      setProductDetails(null);
      setProductError(null);
    };
  }, [partId, token]);

  useEffect(() => {
    if (!partId) return;
    setLoading(true);
    apiRequest<PartDetail>(`/api/v1/parts/${partId}`, { token })
      .then(setPart)
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [partId, token]);

  const primaryManufacturer =
    part?.manufacturers.find((m) => m.is_primary)?.manufacturer.name ||
    part?.manufacturers[0]?.manufacturer.name ||
    '';

  const handleFetchLiveProductDetails = async () => {
    if (!part || !token || productLoading || !primaryManufacturer) return;
    setProductLoading(true);
    setProductError(null);
    try {
      const mpn =
        part.manufacturers.find((m) => m.is_primary)?.manufacturer_part_number ||
        part.part_number;
      const ev = await fetchSinglePartProductDetails(token, {
        part_number: part.part_number,
        manufacturer: primaryManufacturer,
        product_number: mpn,
        required_quantity: Math.max(1, Number(requiredQty) || 1),
        use_product_details_endpoint: false,
        include_pcn: includePcn,
      });
      setProductDetails(ev);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Failed to load live DigiKey product details.';
      setProductError(formatLifecycleErrorMessage(msg));
    } finally {
      setProductLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="h-6 w-32 shimmer-bg rounded" />
        <div className="glass-panel rounded-2xl h-48 shimmer-bg" />
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 glass-panel rounded-2xl h-96 shimmer-bg" />
          <div className="glass-panel rounded-2xl h-96 shimmer-bg" />
        </div>
      </div>
    );
  }

  if (error) return <div className="text-red-400 text-sm font-bold">Error loading component details: {error}</div>;
  if (!part) return <div className="text-slate-500 text-sm font-semibold">Catalog record not found.</div>;

  return (
    <div className="space-y-8 animate-fadeIn">
      {/* Navigation & Back Action */}
      <Link to="/search" className="inline-flex items-center gap-2 text-xs font-bold text-slate-500 hover:text-blue-400 uppercase tracking-widest transition-colors">
        <ArrowLeft className="w-3.5 h-3.5" />
        Back to Catalog
      </Link>

      {/* Hero Header Card */}
      <div className="glass-panel rounded-2xl p-6 relative overflow-hidden">
        <div className="absolute top-0 right-0 w-80 h-80 bg-gradient-to-bl from-blue-600/5 to-indigo-600/5 rounded-full blur-3xl -z-10 pointer-events-none" />
        
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-6">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <Cpu className="w-5 h-5 text-blue-500 glow-blue rounded" />
              <span className="text-[9px] font-bold uppercase tracking-wider bg-blue-500/10 border border-blue-500/10 px-2.5 py-0.5 rounded-full text-blue-400">
                {part.category || 'Component'}
              </span>
              {part.standard_cert && (
                <span className="text-[9px] font-bold uppercase tracking-wider bg-slate-950/80 border border-slate-850 px-2.5 py-0.5 rounded-full text-slate-400">
                  {part.standard_cert}
                </span>
              )}
            </div>
            
            <h1 className="text-3xl font-black text-white tracking-tight">{part.part_number}</h1>
            <p className="text-slate-400 text-sm max-w-3xl leading-relaxed">{part.description || 'No datasheet description populated in local catalog parameters.'}</p>
          </div>

          <div className="flex flex-wrap gap-2.5 md:self-start shrink-0">
            {part.lifecycle_info && (
              <LifecycleBadge
                status={part.lifecycle_info.lifecycle_status}
                source={part.lifecycle_info.provider}
                lookup_status={part.lifecycle_info.lookup_status}
                retrieved_at={part.lifecycle_info.last_verified}
              />
            )}
            {part.compliance_info && <RoHSBadge status={part.compliance_info.rohs_status || 'Unknown'} />}
          </div>
        </div>
      </div>

      {/* On-Demand Transient DigiKey Product Details Panel */}
      <div className="glass-panel border border-slate-800/80 rounded-2xl p-6 space-y-5 bg-gradient-to-b from-slate-900/50 to-slate-950/70">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <Package className="w-5 h-5 text-emerald-400" />
              <h2 className="text-base font-bold text-white tracking-wide">
                On-Demand DigiKey Product Information (Transient Session View)
              </h2>
              <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-900 border border-slate-700 text-slate-300">
                Not Persisted to DB or Browser Storage
              </span>
            </div>
            <p className="text-xs text-slate-400">
              Explicitly request live DigiKey stock, packaging variations, quantity price breaks, datasheet link, and technical parameters for{' '}
              <span className="font-mono text-slate-200">{part.part_number}</span>{' '}
              ({primaryManufacturer || 'Manufacturer required'}).
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={includePcn}
                onChange={(e) => setIncludePcn(e.target.checked)}
                className="rounded border-slate-700 bg-slate-900 text-emerald-500"
              />
              <span>Check PCNs (if subscribed)</span>
            </label>
            <label className="flex items-center gap-2 text-xs text-slate-400 font-semibold">
              <span>Req Qty:</span>
              <input
                type="number"
                min={1}
                value={requiredQty}
                onChange={(e) => setRequiredQty(Math.max(1, parseInt(e.target.value || '1', 10) || 1))}
                className="w-20 bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200 font-mono"
              />
            </label>
            <button
              type="button"
              onClick={handleFetchLiveProductDetails}
              disabled={productLoading || !primaryManufacturer || !token}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-extrabold uppercase tracking-wider transition-all ${
                productLoading || !primaryManufacturer || !token
                  ? 'bg-slate-800 text-slate-500 cursor-not-allowed border border-slate-700'
                  : 'bg-emerald-600 hover:bg-emerald-500 text-white border border-emerald-400/30 shadow-lg shadow-emerald-500/20 cursor-pointer'
              }`}
            >
              {productLoading ? (
                <>
                  <RefreshCw className="w-4 h-4 animate-spin" />
                  Fetching DigiKey Details...
                </>
              ) : (
                <>
                  <ShieldCheck className="w-4 h-4" />
                  Fetch Live DigiKey Product Details
                </>
              )}
            </button>
          </div>
        </div>

        {productError && (
          <div className="p-3 bg-red-500/10 border border-red-500/20 rounded-xl text-red-400 text-xs flex items-center gap-2">
            <XCircle className="w-4 h-4 shrink-0" />
            <span>{productError}</span>
          </div>
        )}

        {productDetails && (() => {
          const stockDisplay = formatStockAvailabilityDisplay(
            productDetails.stock_status,
            productDetails.available_stock,
            productDetails.shortage_quantity
          );
          const safeDatasheet = isSafeHttpUrl(productDetails.datasheet_url);
          const safeProductUrl = isSafeHttpUrl(productDetails.product_url);
          const selectedVar =
            productDetails.variations.find(
              (v) => v.package_type === productDetails.selected_package_type
            ) || productDetails.variations[0];

          return (
            <div className="space-y-5 pt-4 border-t border-slate-800/80 animate-fadeIn">
              <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
                  <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">Availability</div>
                  <div className="mt-1">
                    <span className={`inline-flex px-2 py-0.5 rounded-full text-[10px] font-bold border ${stockDisplay.badgeClass}`}>
                      {stockDisplay.label}
                    </span>
                  </div>
                </div>
                <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
                  <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">Buy Qty / MOQ</div>
                  <div className="text-sm font-black text-white mt-1">
                    {productDetails.purchase_quantity} units
                    <span className="text-[11px] font-normal text-slate-400">
                      {' '}(MOQ {productDetails.minimum_order_quantity ?? 'N/A'}, Inc {productDetails.order_increment ?? 'N/A'})
                    </span>
                  </div>
                </div>
                <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
                  <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">Unit &amp; Ext Price</div>
                  <div className="text-sm font-black text-emerald-400 mt-1 font-mono">
                    {productDetails.unit_price
                      ? `${productDetails.unit_price} ${productDetails.currency || ''} ea`
                      : 'Unavailable'}
                    {productDetails.extended_line_cost
                      ? ` (${productDetails.extended_line_cost} ${productDetails.currency || ''})`
                      : ''}
                  </div>
                </div>
                <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
                  <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">RoHS &amp; Compliance</div>
                  <div className="text-xs font-bold text-slate-200 mt-1">
                    {productDetails.rohs_status || 'Unknown'}
                    {productDetails.moisture_sensitivity_level ? ` • MSL ${productDetails.moisture_sensitivity_level}` : ''}
                    {productDetails.export_control_class_number ? ` • ECCN ${productDetails.export_control_class_number}` : ''}
                    {productDetails.htsus_code ? ` • HTSUS ${productDetails.htsus_code}` : ''}
                  </div>
                </div>
                <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-3">
                  <div className="text-[10px] text-slate-500 font-bold uppercase tracking-wider">External Links</div>
                  <div className="flex flex-wrap gap-2 mt-1 text-xs">
                    {safeDatasheet && productDetails.datasheet_url && (
                      <a
                        href={productDetails.datasheet_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-blue-400 hover:text-blue-300 underline"
                      >
                        <FileText className="w-3.5 h-3.5" /> Datasheet
                      </a>
                    )}
                    {safeProductUrl && productDetails.product_url && (
                      <a
                        href={productDetails.product_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-emerald-400 hover:text-emerald-300 underline"
                      >
                        <ExternalLink className="w-3.5 h-3.5" /> View on DigiKey
                      </a>
                    )}
                    {!safeDatasheet && !safeProductUrl && (
                      <span className="text-slate-500 italic">No verified HTTPS links</span>
                    )}
                  </div>
                </div>
              </div>

              {productDetails.variations.length > 0 && (
                <div className="space-y-2">
                  <h4 className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                    Packaging Variations ({productDetails.variations.length})
                  </h4>
                  <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/60">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-slate-800 text-[10px] uppercase text-slate-500">
                          <th className="py-2 px-3">DigiKey PN</th>
                          <th className="py-2 px-3">Package</th>
                          <th className="py-2 px-3">Available Stock</th>
                          <th className="py-2 px-3">MOQ</th>
                          <th className="py-2 px-3">Order Inc</th>
                          <th className="py-2 px-3">Unit Price Tiers</th>
                          <th className="py-2 px-3">DigiReel Fee</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/50 text-slate-300">
                        {productDetails.variations.map((v, idx) => (
                          <tr key={idx} className={v.package_type === productDetails.selected_package_type ? 'bg-emerald-500/5' : ''}>
                            <td className="py-2 px-3 font-mono">{v.digikey_product_number || '—'}</td>
                            <td className="py-2 px-3 font-semibold">{v.package_type || 'Standard'}</td>
                            <td className="py-2 px-3">{v.available_stock !== null ? v.available_stock : 'Unknown'}</td>
                            <td className="py-2 px-3">{v.minimum_order_quantity ?? '—'}</td>
                            <td className="py-2 px-3">{v.order_increment ?? '—'}</td>
                            <td className="py-2 px-3 font-mono text-[11px]">
                              {v.pricing_tiers.length > 0
                                ? v.pricing_tiers.slice(0, 3).map((t) => `${t.break_quantity}+: ${t.unit_price} ${t.currency}`).join(' | ')
                                : '—'}
                            </td>
                            <td className="py-2 px-3">{v.digireel_fee || '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                {selectedVar && selectedVar.pricing_tiers.length > 0 && (
                  <div className="space-y-2">
                    <h4 className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                      Quantity Price Breaks ({selectedVar.package_type || 'Selected Packaging'})
                    </h4>
                    <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/60">
                      <table className="w-full text-left text-xs font-mono">
                        <thead>
                          <tr className="border-b border-slate-800 text-[10px] uppercase text-slate-500 font-sans">
                            <th className="py-2 px-3">Break Qty</th>
                            <th className="py-2 px-3">Unit Price</th>
                            <th className="py-2 px-3">Break Total</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/50 text-slate-300">
                          {selectedVar.pricing_tiers.map((t, idx) => (
                            <tr key={idx} className={t.break_quantity === productDetails.applied_break_quantity ? 'bg-blue-500/10 text-blue-300' : ''}>
                              <td className="py-1.5 px-3">{t.break_quantity}+</td>
                              <td className="py-1.5 px-3">{t.unit_price} {t.currency}</td>
                              <td className="py-1.5 px-3">{t.total_price ? `${t.total_price} ${t.currency}` : '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {productDetails.parameters.length > 0 && (
                  <div className="space-y-2">
                    <h4 className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                      DigiKey Parametric Technical Specifications ({productDetails.parameters.length})
                    </h4>
                    <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs max-h-56 overflow-y-auto">
                      {productDetails.parameters.map((p, idx) => (
                        <div key={idx} className="flex justify-between gap-2 border-b border-slate-800/60 py-1">
                          <span className="text-slate-500 truncate">{p.parameter_text}</span>
                          <span className="text-slate-200 font-semibold truncate">{p.value_text}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-[11px] font-bold uppercase tracking-wider text-slate-300">
                    EOL, Obsolescence &amp; Product Change Notifications (DigiKey V4 Evidence)
                  </h4>
                  <LifecycleBadge
                    status={productDetails.lifecycle_status}
                    source={productDetails.source}
                    lookup_status="SUCCESS"
                    verification_status="VERIFIED"
                    is_discontinued={productDetails.is_discontinued}
                    lifecycle_conflict_detected={productDetails.lifecycle_conflict_detected}
                    last_time_buy_date={productDetails.last_time_buy_date}
                    freshness_status="FRESH"
                    is_cached={false}
                    is_live_data={true}
                    retrieved_at={productDetails.retrieved_at}
                  />
                </div>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase font-bold">Raw ProductStatus</div>
                    <div className="text-slate-200 font-semibold mt-0.5">
                      {productDetails.raw_product_status || 'Unavailable'}
                      {productDetails.raw_product_status_id !== null && productDetails.raw_product_status_id !== undefined
                        ? ` (Id ${productDetails.raw_product_status_id})`
                        : ''}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase font-bold">EOL / Discontinued Flags</div>
                    <div className="text-slate-200 font-semibold mt-0.5">
                      EOL: {productDetails.end_of_life_flag === null || productDetails.end_of_life_flag === undefined ? 'Unknown' : productDetails.end_of_life_flag ? 'Yes' : 'No'} • Disc:{' '}
                      {productDetails.is_discontinued === null || productDetails.is_discontinued === undefined ? 'Unknown' : productDetails.is_discontinued ? 'Yes' : 'No'}
                      {productDetails.ncnr ? ' • NCNR' : ''}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase font-bold">Last Time Buy (DateLastBuyChance)</div>
                    <div className="text-slate-200 font-mono mt-0.5">
                      {productDetails.last_time_buy_date
                        ? productDetails.last_time_buy_date.slice(0, 10)
                        : 'Not provided by DigiKey V4'}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase font-bold">EOL / Last Ship Dates</div>
                    <div className="text-slate-300 font-mono mt-0.5">
                      EOL: {productDetails.eol_date ? productDetails.eol_date.slice(0, 10) : 'Not provided'} • Ship:{' '}
                      {productDetails.last_ship_date ? productDetails.last_ship_date.slice(0, 10) : 'Not provided'}
                    </div>
                  </div>
                </div>

                {productDetails.pcn_summary && (
                  <div className="pt-2 border-t border-slate-800/80 space-y-2 text-xs">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                        Product Change Notifications ({productDetails.pcn_summary.status})
                      </span>
                      <span className="text-[11px] text-slate-400">{productDetails.pcn_summary.message}</span>
                    </div>
                    {productDetails.pcn_summary.notifications.length > 0 && (
                      <div className="space-y-1.5">
                        {productDetails.pcn_summary.notifications.map((n, idx) => (
                          <div key={idx} className="flex flex-wrap items-center justify-between gap-2 bg-slate-900/80 border border-slate-800 rounded-lg px-3 py-2">
                            <div className="space-y-0.5">
                              <div className="font-semibold text-slate-200">
                                {n.notification_type}
                                {n.raw_notification_type ? ` (${n.raw_notification_type})` : ''}
                              </div>
                              <div className="text-[11px] text-slate-400">
                                {n.description || 'No description'} • Published:{' '}
                                {n.publication_date ? n.publication_date.slice(0, 10) : 'Unknown'}
                              </div>
                            </div>
                            {isSafeHttpUrl(n.notification_url) && n.notification_url && (
                              <a
                                href={n.notification_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 text-blue-400 hover:text-blue-300 underline text-[11px]"
                              >
                                <ExternalLink className="w-3 h-3" /> Official Notice PDF
                              </a>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="text-[11px] text-slate-400 bg-slate-950/60 border border-slate-800/80 rounded-xl px-3.5 py-2 flex flex-wrap justify-between gap-2">
                <span>
                  Supplied transiently by <strong>DigiKey Product Information V4</strong> ({productDetails.response_source_endpoint || 'product_details'}). {productDetails.inventory_freshness_note}
                  {productDetails.packaging_stock_note ? ` ${productDetails.packaging_stock_note}` : ''}
                </span>
                <span>{productDetails.retrieved_at ? new Date(productDetails.retrieved_at).toLocaleString() : ''}</span>
              </div>
            </div>
          );
        })()}
      </div>

      {/* Details Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        
        {/* Left Side: Technical Details */}
        <div className="lg:col-span-2 space-y-6">
          {/* Tech Specs */}
          <div className="glass-panel rounded-2xl p-6">
            <h3 className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-5 border-b border-slate-800/80 pb-3">
              Technical Specifications
            </h3>
            
            <div className="grid grid-cols-1 md:grid-cols-2 gap-y-5 gap-x-8 text-xs">
              <div className="space-y-1">
                <span className="block text-[10px] text-slate-500 font-bold uppercase tracking-wider">Part Number (MPN)</span>
                <span className="text-sm font-bold text-slate-200 font-mono">{part.part_number}</span>
              </div>
              <div className="space-y-1">
                <span className="block text-[10px] text-slate-500 font-bold uppercase tracking-wider">Classification Category</span>
                <span className="text-sm font-bold text-slate-200">{part.category || 'N/A'}</span>
              </div>
              <div className="space-y-1">
                <span className="block text-[10px] text-slate-500 font-bold uppercase tracking-wider">Package / Form Factor</span>
                <span className="text-sm font-bold text-slate-200">{part.package_type || 'N/A'}</span>
              </div>
              <div className="space-y-1">
                <span className="block text-[10px] text-slate-500 font-bold uppercase tracking-wider">Standard / Certification</span>
                <span className="text-sm font-bold text-slate-200">{part.standard_cert || 'N/A'}</span>
              </div>
              <div className="space-y-1">
                <span className="block text-[10px] text-slate-500 font-bold uppercase tracking-wider">Compliance Status</span>
                <span className="text-sm font-bold text-slate-200">{part.compliance_info?.rohs_status || 'Unknown'}</span>
              </div>
              <div className="space-y-1">
                <span className="block text-[10px] text-slate-500 font-bold uppercase tracking-wider">Lifecycle Status</span>
                <span className="text-sm font-bold text-slate-200">{part.lifecycle_info?.lifecycle_status || 'Unknown'}</span>
              </div>
            </div>
            
            {part.notes && (
              <div className="mt-6 pt-5 border-t border-slate-850">
                <span className="block text-[10px] text-slate-500 font-bold uppercase tracking-wider mb-2">Notes / Internal Remarks</span>
                <p className="text-xs text-slate-400 leading-relaxed italic bg-slate-950/40 p-3 rounded-lg border border-slate-900">{part.notes}</p>
              </div>
            )}
          </div>

          {/* Manufacturers */}
          <div className="glass-panel rounded-2xl p-6">
            <h3 className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-5 border-b border-slate-800/80 pb-3">
              Manufacturers & MPNs
            </h3>
            
            <div className="space-y-4">
              {part.manufacturers.map((pm) => (
                <div key={pm.id} className="flex flex-col sm:flex-row sm:items-center justify-between p-4 bg-slate-950/40 border border-slate-905 rounded-xl gap-4 hover:border-slate-800 transition-colors">
                  <div className="space-y-1.5">
                    <div className="flex items-center gap-2.5">
                      <span className="font-extrabold text-sm text-slate-200">{pm.manufacturer.name}</span>
                      {pm.is_primary && (
                        <span className="text-[9px] bg-blue-500/10 text-blue-400 border border-blue-500/20 px-2 py-0.5 rounded-full font-bold uppercase tracking-wider">
                          Primary
                        </span>
                      )}
                    </div>
                    
                    <div className="flex flex-wrap gap-x-4 gap-y-1 text-[10px] text-slate-500 font-semibold uppercase tracking-wider">
                      <span className="flex items-center gap-1"><Award className="w-3.5 h-3.5 text-slate-500" /> Code: {pm.manufacturer.code || '—'}</span>
                      <span className="flex items-center gap-1"><Globe className="w-3.5 h-3.5 text-slate-500" /> Origin: {pm.manufacturer.country_of_origin || '—'}</span>
                    </div>
                  </div>
                  
                  <div className="flex items-center gap-4">
                    <div className="sm:text-right">
                      <span className="block text-[9px] text-slate-500 font-bold uppercase tracking-wider">Manufacturer MPN</span>
                      <span className="text-xs font-mono font-bold text-blue-400">{pm.manufacturer_part_number}</span>
                    </div>
                    {pm.manufacturer.website && (
                      <a
                        href={pm.manufacturer.website}
                        target="_blank"
                        rel="noreferrer"
                        className="p-2 bg-slate-900 border border-slate-800 hover:bg-slate-800 text-slate-400 hover:text-slate-200 rounded-lg transition-colors cursor-pointer"
                      >
                        <ExternalLink className="w-4 h-4" />
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Right Side: Compliance, Proximity, EOL, Suppliers */}
        <div className="space-y-6">
          {/* EOL Forecast */}
          <div className="glass-panel rounded-2xl p-6">
            <h3 className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-5 border-b border-slate-800/80 pb-3">
              Life Cycle Forecast
            </h3>
            
            {part.lifecycle_info ? (
              <div className="space-y-4 text-xs font-medium text-slate-300">
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">Estimated Years to EOL</span>
                  <span className="text-base font-extrabold text-white">
                    {part.lifecycle_info.years_to_eol !== null 
                      ? `${part.lifecycle_info.years_to_eol} Yrs` 
                      : 'N/A'}
                  </span>
                </div>
                
                <div className="flex items-center justify-between">
                  <span className="text-slate-500">EOL Forecast Date</span>
                  <span className="font-bold text-slate-200">
                    {part.lifecycle_info.eol_date 
                      ? new Date(part.lifecycle_info.eol_date).toLocaleDateString() 
                      : 'N/A'}
                  </span>
                </div>
                
                <div className="text-[10px] text-slate-500 flex items-center gap-1.5 pt-3 border-t border-slate-850">
                  <Calendar className="w-3.5 h-3.5" />
                  <span>
                    Source: {part.lifecycle_info.provider || part.lifecycle_info.source || 'Unknown'}
                    {part.lifecycle_info.last_verified
                      ? ` • Last verified: ${new Date(part.lifecycle_info.last_verified).toLocaleString()}`
                      : ''}
                  </span>
                </div>
              </div>
            ) : (
              <div className="text-xs text-slate-500 italic text-center py-4">No lifecycle logs linked to this part.</div>
            )}
          </div>

          {/* Suppliers list */}
          <div className="glass-panel rounded-2xl p-6">
            <h3 className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-5 border-b border-slate-800/80 pb-3">
              Supplier Channels
            </h3>
            
            {part.suppliers.length === 0 ? (
              <div className="text-xs text-slate-500 italic text-center py-4">No suppliers linked to this component.</div>
            ) : (
              <div className="space-y-4">
                {part.suppliers.map((ps) => (
                  <div key={ps.id} className="p-4 bg-slate-950/40 border border-slate-905 rounded-xl space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-extrabold text-slate-200">{ps.supplier.name}</span>
                      {ps.supplier.is_authorized ? (
                        <span className="text-[8px] bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 px-2 py-0.5 rounded-full font-bold uppercase flex items-center gap-1">
                          <CheckCircle2 className="w-3 h-3" /> Authorized
                        </span>
                      ) : (
                        <span className="text-[8px] bg-red-500/10 text-red-400 border border-red-500/20 px-2 py-0.5 rounded-full font-bold uppercase flex items-center gap-1">
                          <AlertTriangle className="w-3 h-3 animate-pulse" /> Unauthorized
                        </span>
                      )}
                    </div>
                    
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-slate-500 text-[10px]">Supplier PN:</span>
                      <span className="font-mono text-slate-300 font-semibold">{ps.supplier_part_number}</span>
                    </div>
                    
                    <div className="flex justify-between items-center text-[9px] text-slate-500 pt-2 border-t border-slate-900 font-bold uppercase tracking-wider">
                      <span className="flex items-center gap-1"><MapPin className="w-3.5 h-3.5" /> {ps.supplier.location || 'N/A'}</span>
                      {ps.supplier.contact_email && (
                        <a href={`mailto:${ps.supplier.contact_email}`} className="flex items-center gap-1 text-blue-500 hover:text-blue-400 transition-colors">
                          <Mail className="w-3.5 h-3.5" /> Contact
                        </a>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
