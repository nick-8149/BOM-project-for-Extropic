import { useState, useEffect } from 'react';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { FileText, AlertTriangle, ShieldCheck, ExternalLink, Info } from 'lucide-react';
import { Link } from 'react-router-dom';
import RoHSBadge from '../components/RoHSBadge';
import { getTransientVerification } from '../api/identityClient';

interface ComplianceMetrics {
  total_components: number;
  verified_compliant: number;
  non_compliant: number;
  not_applicable: number;
  unknown_unverified: number;
  evidenceless_default_count: number;
}

interface ComplianceItemRow {
  id: string;
  serial_number: number | null;
  part_number: string;
  description: string | null;
  category: string | null;
  matched_part_id: string | null;
  catalog_matched: boolean;
  rohs_status: string;
  raw_rohs_status: string | null;
  evidence_status: string;
  is_verified: boolean;
  evidence_source: string;
  rohs_directive_ref: string | null;
  certificate_link: string | null;
  datasheet_link?: string | null;
  product_link?: string | null;
  verified_at: string | null;
}

interface ComplianceSummaryResponse {
  summary: ComplianceMetrics;
  items: ComplianceItemRow[];
}

export default function CompliancePage() {
  const { token } = useAuth();
  const [data, setData] = useState<ComplianceSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [filterStatus, setFilterStatus] = useState<'ALL' | 'COMPLIANT' | 'NON_COMPLIANT' | 'UNKNOWN' | 'NA'>('ALL');
  const [search, setSearch] = useState('');

  useEffect(() => {
    apiRequest<ComplianceSummaryResponse>('/api/v1/parts/compliance-summary', { token })
      .then(setData)
      .catch((e) => console.error('Compliance load error:', e))
      .finally(() => setLoading(false));
  }, [token]);

  const rawRows = data?.items || [];
  const rows = rawRows.map((row) => {
    const tEv = getTransientVerification(row.part_number, row.id);
    if (tEv && tEv.rohs_status && !row.is_verified) {
      const rLow = tEv.rohs_status.toLowerCase();
      const eff = rLow.includes('non') && rLow.includes('compliant')
        ? 'Non-Compliant'
        : rLow.includes('compliant')
        ? 'Compliant'
        : rLow.includes('exempt') || rLow.includes('not applicable')
        ? 'Not Applicable'
        : row.rohs_status;
      return {
        ...row,
        rohs_status: eff,
        raw_rohs_status: tEv.rohs_status,
        is_verified: eff !== row.rohs_status,
        evidence_status: 'TRANSIENT_DIGIKEY',
        evidence_source: `DigiKey V4 RoHS Attribute (${tEv.rohs_status}) — Transient Session Only${row.certificate_link ? '' : ' (No Separate RoHS Certificate PDF)'}`,
        verified_at: tEv.retrieved_at,
        certificate_link: row.certificate_link || null,
        datasheet_link: tEv.datasheet_url || null,
        product_link: tEv.product_url || null,
      };
    }
    return row;
  });

  const summary = data?.summary
    ? {
        ...data.summary,
        verified_compliant: rows.filter((r) => r.rohs_status.toUpperCase() === 'COMPLIANT').length,
        non_compliant: rows.filter((r) => r.rohs_status.toUpperCase() === 'NON-COMPLIANT').length,
        not_applicable: rows.filter((r) => r.rohs_status.toUpperCase() === 'NOT APPLICABLE').length,
        unknown_unverified: rows.filter((r) => r.rohs_status.toUpperCase().includes('UNKNOWN')).length,
      }
    : undefined;

  const filtered = rows.filter((row) => {
    const q = search.trim().toLowerCase();
    if (
      q &&
      !row.part_number.toLowerCase().includes(q) &&
      !(row.description || '').toLowerCase().includes(q) &&
      !(row.evidence_source || '').toLowerCase().includes(q)
    ) {
      return false;
    }
    const up = row.rohs_status.toUpperCase();
    if (filterStatus === 'COMPLIANT') return up === 'COMPLIANT';
    if (filterStatus === 'NON_COMPLIANT') return up === 'NON-COMPLIANT';
    if (filterStatus === 'NA') return up === 'NOT APPLICABLE';
    if (filterStatus === 'UNKNOWN') return up.includes('UNKNOWN');
    return true;
  });

  return (
    <div className="space-y-8 animate-fadeIn">
      {/* Header */}
      <div className="pb-5 border-b border-slate-800/80 space-y-1">
        <h1 className="text-3xl font-extrabold tracking-tight bg-gradient-to-r from-white via-slate-100 to-slate-400 bg-clip-text text-transparent flex items-center gap-3">
          <ShieldCheck className="w-8 h-8 text-blue-500 glow-blue rounded" />
          RoHS Compliance Audit
        </h1>
        <p className="text-slate-400 text-sm font-medium">
          Evidence-backed RoHS compliance across BOM components. Entries lacking directive references, certificates, or verification dates are marked Unknown (Unverified).
        </p>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="glass-panel rounded-xl p-5 flex items-center gap-4">
          <div className="p-3 bg-emerald-500/10 text-emerald-400 rounded-xl border border-emerald-500/20">
            <ShieldCheck className="w-6 h-6" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{summary?.verified_compliant ?? 0}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">Verified Compliant</div>
          </div>
        </div>

        <div className="glass-panel rounded-xl p-5 flex items-center gap-4">
          <div className="p-3 bg-red-500/10 text-red-400 rounded-xl border border-red-500/20">
            <AlertTriangle className="w-6 h-6" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{summary?.non_compliant ?? 0}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">Non-Compliant</div>
          </div>
        </div>

        <div className="glass-panel rounded-xl p-5 flex items-center gap-4">
          <div className="p-3 bg-amber-500/10 text-amber-400 rounded-xl border border-amber-500/20">
            <FileText className="w-6 h-6" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{summary?.unknown_unverified ?? 0}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">
              Unknown / Unverified
            </div>
            {(summary?.evidenceless_default_count ?? 0) > 0 && (
              <div className="text-[10px] text-amber-400/90 mt-0.5">
                Incl. {summary?.evidenceless_default_count} evidenceless defaults
              </div>
            )}
          </div>
        </div>

        <div className="glass-panel rounded-xl p-5 flex items-center gap-4">
          <div className="p-3 bg-slate-500/10 text-slate-300 rounded-xl border border-slate-700/40">
            <Info className="w-6 h-6" />
          </div>
          <div>
            <div className="text-2xl font-black text-white">{summary?.not_applicable ?? 0}</div>
            <div className="text-[10px] text-slate-400 font-bold uppercase tracking-wider">Not Applicable</div>
          </div>
        </div>
      </div>

      {/* Compliance List Table */}
      <div className="glass-panel rounded-2xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-800/60">
          <div className="flex items-center gap-2">
            <FileText className="w-5 h-5 text-slate-500" />
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
              BOM Compliance &amp; Evidence Audit ({filtered.length} of {rows.length})
            </h3>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter PN, description, evidence..."
              className="bg-slate-950/80 border border-slate-800 rounded-lg px-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-blue-500"
            />
            {(['ALL', 'COMPLIANT', 'NON_COMPLIANT', 'UNKNOWN', 'NA'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setFilterStatus(mode)}
                className={`px-2.5 py-1.5 rounded-lg text-[10px] font-bold uppercase tracking-wider transition-colors cursor-pointer ${
                  filterStatus === mode
                    ? 'bg-blue-600 text-white'
                    : 'bg-slate-950 text-slate-400 border border-slate-800 hover:text-slate-200'
                }`}
              >
                {mode === 'NON_COMPLIANT' ? 'Non-Compliant' : mode === 'NA' ? 'N/A' : mode}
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
          <div className="text-slate-500 text-xs italic text-center py-12">No compliance records match filter criteria.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-800 text-[10px] uppercase font-bold text-slate-500 tracking-wider">
                  <th className="pb-3 pl-3">Line #</th>
                  <th className="pb-3">Part Number</th>
                  <th className="pb-3">Description</th>
                  <th className="pb-3">Effective RoHS</th>
                  <th className="pb-3">Evidence Source</th>
                  <th className="pb-3">Verified Date</th>
                  <th className="pb-3 pr-3 text-right">Evidence / Links</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/40 text-xs text-slate-300">
                {filtered.map((row) => (
                  <tr key={row.id} className="hover:bg-slate-850/30 transition-colors duration-150">
                    <td className="py-3 pl-3 text-slate-500">{row.serial_number ?? '—'}</td>
                    <td className="py-3 font-mono font-bold text-slate-200">
                      {row.matched_part_id ? (
                        <Link to={`/parts/${row.matched_part_id}`} className="text-blue-400 hover:text-blue-300 hover:underline">
                          {row.part_number}
                        </Link>
                      ) : (
                        row.part_number
                      )}
                    </td>
                    <td className="py-3 text-slate-400 max-w-[180px] truncate" title={row.description || ''}>
                      {row.description || '—'}
                    </td>
                    <td className="py-3">
                      <RoHSBadge status={row.rohs_status} />
                    </td>
                    <td className="py-3 text-slate-400 max-w-[260px]">
                      <div className="line-clamp-2">{row.evidence_source}</div>
                      {row.rohs_directive_ref && (
                        <div className="text-[10px] text-slate-500">Ref: {row.rohs_directive_ref}</div>
                      )}
                    </td>
                    <td className="py-3 text-slate-400">
                      {row.verified_at ? new Date(row.verified_at).toLocaleDateString() : 'Unverified'}
                    </td>
                    <td className="py-3 pr-3 text-right">
                      <div className="inline-flex flex-col items-end gap-1">
                        {row.certificate_link ? (
                          <a
                            href={row.certificate_link}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-emerald-400 hover:text-emerald-300 font-bold"
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                            RoHS Certificate
                          </a>
                        ) : (
                          <span className="text-[10px] text-slate-500">No Certificate PDF</span>
                        )}
                        {row.datasheet_link && (
                          <a
                            href={row.datasheet_link}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-[10px] text-blue-400 hover:text-blue-300 underline"
                          >
                            <ExternalLink className="w-3 h-3" />
                            Datasheet
                          </a>
                        )}
                        {row.product_link && (
                          <a
                            href={row.product_link}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-[10px] text-slate-400 hover:text-slate-200 underline"
                          >
                            <ExternalLink className="w-3 h-3" />
                            DigiKey Listing
                          </a>
                        )}
                      </div>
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
