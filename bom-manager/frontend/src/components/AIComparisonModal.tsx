import { X, AlertTriangle, CheckCircle, Info, ShieldAlert } from 'lucide-react';
import type {
  OriginalPartVerifiedSummaryOut,
  VerifiedReplacementCandidateOut,
} from '../api/identityClient';

interface AIComparisonModalProps {
  isOpen: boolean;
  onClose: () => void;
  original: OriginalPartVerifiedSummaryOut | Record<string, any>;
  candidate: VerifiedReplacementCandidateOut | Record<string, any>;
  compatibility?: Record<string, any>;
}

function isVerifiedCandidate(c: any): c is VerifiedReplacementCandidateOut {
  return Boolean(c && Array.isArray(c.parameter_comparisons));
}

export function AIComparisonModal({
  isOpen,
  onClose,
  original,
  candidate,
  compatibility = {},
}: AIComparisonModalProps) {
  if (!isOpen) return null;

  const renderDeterministicStatus = (status?: string) => {
    switch (status) {
      case 'MATCH':
      case 'match':
        return <CheckCircle className="w-4 h-4 text-emerald-400" />;
      case 'PARTIAL_MATCH':
      case 'partial_match':
        return <AlertTriangle className="w-4 h-4 text-amber-400" />;
      case 'INCOMPATIBLE':
      case 'incompatible':
        return <X className="w-4 h-4 text-red-400" />;
      default:
        return <span className="text-slate-500 text-xs font-mono">UNKNOWN</span>;
    }
  };

  if (isVerifiedCandidate(candidate)) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm animate-fadeIn">
        <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-5xl max-h-[90vh] flex flex-col shadow-2xl">
          <div className="p-4 border-b border-slate-800 flex items-center justify-between">
            <div>
              <h2 className="text-lg font-bold text-slate-100 flex items-center gap-2">
                <Info className="w-5 h-5 text-blue-400" />
                Side-by-Side Technical Specification Comparison
              </h2>
              <p className="text-xs text-slate-400 mt-0.5">
                {original.part_number} vs {candidate.verified_mpn || candidate.suggested_mpn} ({candidate.category})
              </p>
            </div>
            <button onClick={onClose} className="p-1 hover:bg-slate-800 rounded-lg text-slate-400 hover:text-white transition-colors">
              <X className="w-5 h-5" />
            </button>
          </div>

          <div className="p-6 overflow-y-auto space-y-6">
            <div className="grid grid-cols-12 gap-4 text-xs font-bold uppercase tracking-wider text-slate-500 pb-2 border-b border-slate-800">
              <div className="col-span-3">Parameter</div>
              <div className="col-span-3 text-blue-400">Original ({original.part_number})</div>
              <div className="col-span-2 text-center">Deterministic Status</div>
              <div className="col-span-4 text-indigo-400">Candidate ({candidate.verified_mpn || candidate.suggested_mpn})</div>
            </div>

            {candidate.parameter_comparisons.length === 0 ? (
              <div className="p-6 bg-slate-950 rounded-xl border border-slate-800 text-xs text-slate-400 text-center">
                No verified parametric comparison rows available ({candidate.identity_status}).
              </div>
            ) : (
              <div className="space-y-1.5">
                {candidate.parameter_comparisons.map((row) => (
                  <div
                    key={row.parameter_key}
                    className={`grid grid-cols-12 gap-4 text-sm py-3 px-3 rounded-xl border ${
                      row.status === 'INCOMPATIBLE'
                        ? 'bg-red-500/5 border-red-500/20'
                        : row.status === 'MATCH'
                        ? 'bg-slate-950/40 border-slate-800/60'
                        : 'bg-slate-950/60 border-slate-800/80'
                    }`}
                  >
                    <div className="col-span-3">
                      <div className="font-semibold text-slate-200 flex items-center gap-1.5">
                        <span>{row.display_name}</span>
                        {row.critical && (
                          <span className="text-[9px] px-1.5 py-0.5 rounded bg-blue-500/15 text-blue-300 border border-blue-500/30 uppercase">
                            Critical
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 mt-1">{row.explanation}</div>
                    </div>

                    <div className="col-span-3 font-mono text-xs text-slate-300 break-words">
                      <div>{row.original_value || <span className="text-slate-600 italic">Unknown</span>}</div>
                      {row.original_normalized && (
                        <div className="text-[10px] text-slate-500 mt-0.5">SI: {row.original_normalized}</div>
                      )}
                    </div>

                    <div className="col-span-2 flex flex-col items-center justify-center gap-1">
                      {renderDeterministicStatus(row.status)}
                      <span className="text-[10px] font-bold text-slate-400">{row.status}</span>
                    </div>

                    <div className="col-span-4 font-mono text-xs text-slate-300 break-words">
                      <div>{row.candidate_value || <span className="text-slate-600 italic">Unknown</span>}</div>
                      {row.candidate_normalized && (
                        <div className="text-[10px] text-slate-500 mt-0.5">SI: {row.candidate_normalized}</div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="p-4 bg-slate-950 border border-slate-800 rounded-xl">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                  Procurement & Lifecycle Comparison
                </h3>
                <ul className="text-xs text-slate-300 space-y-1.5">
                  <li>Verification: <span className="font-mono">{candidate.identity_status}</span> ({candidate.match_classification || 'N/A'})</li>
                  <li>Lifecycle: <span className="font-mono">{candidate.lifecycle.lifecycle_status}</span> {candidate.lifecycle.raw_product_status ? `(${candidate.lifecycle.raw_product_status})` : ''}</li>
                  <li>Stock Status: <span className="font-mono">{candidate.procurement.stock_status}</span> {candidate.procurement.available_stock !== null ? `(${candidate.procurement.available_stock} units)` : ''}</li>
                  <li>
                    Estimated Extended Cost:{' '}
                    <span className="font-mono">
                      {candidate.procurement.priced && candidate.procurement.extended_line_cost
                        ? `${candidate.procurement.currency || 'USD'} ${candidate.procurement.extended_line_cost}`
                        : 'Pricing unavailable (not $0.00)'}
                    </span>
                  </li>
                </ul>
              </div>

              <div className="p-4 bg-amber-500/5 border border-amber-500/20 rounded-xl">
                <h3 className="text-xs font-bold uppercase tracking-wider text-amber-400 mb-2 flex items-center gap-1.5">
                  <ShieldAlert className="w-4 h-4" /> Mandatory Engineering Checks
                </h3>
                <ul className="text-xs text-amber-200/80 space-y-1">
                  {candidate.engineering_checks_required.map((chk, idx) => (
                    <li key={idx}>• {chk}</li>
                  ))}
                  {candidate.engineering_checks_required.length === 0 && (
                    <li>• Verify datasheet pinout, transient behavior, and PCB footprint manually.</li>
                  )}
                </ul>
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // Legacy fallback view for plain DB candidates
  const fields = [
    { key: 'part_number', label: 'Part Number', dim: null },
    { key: 'category', label: 'Category', dim: 'category' },
    { key: 'package_type', label: 'Package Type', dim: 'package' },
    { key: 'standard_cert', label: 'Standard/Cert', dim: null },
    { key: 'lifecycle_status', label: 'Lifecycle', dim: 'lifecycle' },
    { key: 'rohs_status', label: 'RoHS Status', dim: 'compliance' },
  ];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm animate-fadeIn">
      <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-4xl max-h-[90vh] flex flex-col shadow-2xl">
        <div className="p-4 border-b border-slate-800 flex items-center justify-between">
          <h2 className="text-lg font-bold text-slate-100 flex items-center gap-2">
            <Info className="w-5 h-5 text-blue-400" />
            Component Comparison
          </h2>
          <button onClick={onClose} className="p-1 hover:bg-slate-800 rounded-lg text-slate-400 hover:text-white transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 overflow-y-auto">
          <div className="grid grid-cols-12 gap-4 text-xs font-bold uppercase tracking-wider text-slate-500 mb-4 pb-2 border-b border-slate-800">
            <div className="col-span-3">Specification</div>
            <div className="col-span-4 text-blue-400">Original</div>
            <div className="col-span-1 text-center">Status</div>
            <div className="col-span-4 text-indigo-400">Candidate</div>
          </div>

          <div className="space-y-1">
            {fields.map((f) => {
              const compStatus = f.dim ? compatibility[f.dim]?.status : null;
              const compExp = f.dim ? compatibility[f.dim]?.explanation : '';

              return (
                <div key={f.key} className="grid grid-cols-12 gap-4 text-sm py-3 px-2 rounded-lg hover:bg-slate-800/50 transition-colors group">
                  <div className="col-span-3 font-semibold text-slate-400">{f.label}</div>
                  <div className="col-span-4 font-mono text-slate-300 break-words">
                    {(original as Record<string, any>)[f.key] || <span className="text-slate-600 italic">Unknown</span>}
                  </div>
                  <div className="col-span-1 flex items-center justify-center" title={compExp}>
                    {renderDeterministicStatus(compStatus)}
                  </div>
                  <div className="col-span-4 font-mono text-slate-300 break-words">
                    {(candidate as Record<string, any>)[f.key] || <span className="text-slate-600 italic">Unknown</span>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
