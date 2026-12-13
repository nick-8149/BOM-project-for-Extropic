import { useState } from 'react';
import {
  createDraftMapping,
  verifyMapping,
  rejectMapping,
  verifyManufacturerCandidate,
  submitManufacturerDecision,
} from '../../api/identityClient';
import type {
  IdentityResolutionRecord,
  ManufacturerCandidate,
  ManufacturerVerifyResponse,
} from '../../api/identityClient';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { X, Check, ShieldAlert, Search, FileQuestion, Ban } from 'lucide-react';
import LifecycleLookupStatus from './LifecycleLookupStatus';
import LifecycleStatusCard from '../Lifecycle/LifecycleStatusCard';

interface Props {
  record: IdentityResolutionRecord;
  onClose: () => void;
  onSuccess: () => void;
}

export default function IdentityActionDialog({ record, onClose, onSuccess }: Props) {
  const { token, user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const { showToast } = useToast();
  const [loading, setLoading] = useState(false);

  // Legacy single-OEM form state
  const [selectedMfr, setSelectedMfr] = useState(record.manufacturers.length === 1 ? record.manufacturers[0].raw : '');
  const [mpnInput, setMpnInput] = useState(record.manufacturer_part_number || record.proposed_mpn || '');
  const [notesInput, setNotesInput] = useState(record.mapping_notes || '');

  // Phase 5A per-manufacturer review state
  const defaultMpn =
    record.part_classification === 'MPN'
      ? (record.manufacturer_part_number || record.internal_part_number || '')
      : (record.manufacturer_part_number || record.proposed_mpn || '');
  const [candidateMpnInputs, setCandidateMpnInputs] = useState<Record<string, string>>(() => {
    const init: Record<string, string> = {};
    for (const m of record.manufacturers) {
      init[m.raw] = m.candidate_mpn || defaultMpn;
    }
    return init;
  });
  const [candidateEvidenceInputs, setCandidateEvidenceInputs] = useState<Record<string, string>>(() => {
    const init: Record<string, string> = {};
    for (const m of record.manufacturers) {
      init[m.raw] = m.verification_evidence || '';
    }
    return init;
  });
  const [checkingMfrKey, setCheckingMfrKey] = useState<string | null>(null);
  const [verifyResults, setVerifyResults] = useState<Record<string, ManufacturerVerifyResponse>>({});

  const isMultiManufacturerReview =
    record.manufacturers.length > 1 ||
    (record.verified_identities?.length ?? 0) > 1 ||
    record.resolution_status === 'REQUIRES_MANUFACTURER_REVIEW';

  const showCandidateInvestigationCards =
    (isMultiManufacturerReview || Boolean(record.suggested_mpn_clue)) && record.manufacturers.length > 0;

  const handleSaveDraft = async () => {
    if (!token) return;
    if (!selectedMfr || !mpnInput.trim()) {
      showToast('Manufacturer and MPN are required to create a mapping.', 'error');
      return;
    }

    try {
      setLoading(true);
      await createDraftMapping(token, {
        internal_part_number: record.internal_part_number!,
        manufacturer_name: selectedMfr,
        manufacturer_part_number: mpnInput.trim(),
        mapping_source: 'MANUAL_UI',
        notes: notesInput.trim() || undefined,
      });
      showToast('Mapping created in DRAFT status (awaiting administrator verification).', 'success');
      onSuccess();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleVerify = async () => {
    if (!token || !record.mapping_id) return;
    try {
      setLoading(true);
      await verifyMapping(token, record.mapping_id);
      showToast('Mapping is now verified and eligible for lookup.', 'success');
      onSuccess();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleReject = async () => {
    if (!token || !record.mapping_id) return;
    try {
      setLoading(true);
      await rejectMapping(token, record.mapping_id);
      showToast('Mapping has been rejected.', 'success');
      onSuccess();
    } catch (err: any) {
      showToast(err.message, 'error');
    } finally {
      setLoading(false);
    }
  };

  const handleCheckDigiKeyCandidate = async (m: ManufacturerCandidate) => {
    if (!token) return;
    const proposedMpn = (candidateMpnInputs[m.raw] || '').trim();
    try {
      setCheckingMfrKey(m.raw);
      const res = await verifyManufacturerCandidate(token, record.id, {
        raw_manufacturer: m.raw,
        canonical_manufacturer: m.canonical,
        proposed_mpn: proposedMpn || undefined,
      });
      setVerifyResults((prev) => ({ ...prev, [m.raw]: res }));
      if (res.verification_outcome === 'BLOCKED_OFFLINE') {
        showToast(res.reason, 'error');
      }
    } catch (err: any) {
      showToast(err.message || 'Candidate verification failed.', 'error');
    } finally {
      setCheckingMfrKey(null);
    }
  };

  const handleCandidateDecision = async (
    m: ManufacturerCandidate,
    action: 'ACCEPT' | 'REJECT' | 'UNRESOLVED' | 'REQUEST_COMPANY_DOCS',
    saveAsDraft = false
  ) => {
    if (!token) return;
    const proposedMpn = (candidateMpnInputs[m.raw] || '').trim();
    const evidence = (candidateEvidenceInputs[m.raw] || '').trim();
    if (action === 'ACCEPT' && !saveAsDraft && !evidence) {
      showToast('Provide independent verification evidence (datasheet, QPL, or provider evidence) before accepting.', 'error');
      return;
    }
    const vRes = verifyResults[m.raw];
    const topMatchCls = vRes?.candidates?.[0]?.match_classification || m.match_classification || undefined;

    try {
      setLoading(true);
      const res = await submitManufacturerDecision(token, record.id, {
        raw_manufacturer: m.raw,
        canonical_manufacturer: m.canonical,
        manufacturer_part_number: proposedMpn || undefined,
        action,
        verification_evidence: evidence || undefined,
        match_classification: topMatchCls,
        save_as_draft: saveAsDraft,
      });
      showToast(res.message, 'success');
      onSuccess();
    } catch (err: any) {
      showToast(err.message || 'Failed to save manufacturer decision.', 'error');
    } finally {
      setLoading(false);
    }
  };

  const isVerified = record.verification_status === 'VERIFIED';
  const isDraft = record.verification_status === 'DRAFT';

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-slate-900 border border-slate-700 rounded-xl max-w-3xl w-full shadow-2xl flex flex-col max-h-[90vh]">
        <div className="flex items-center justify-between p-4 border-b border-slate-800">
          <h2 className="text-lg font-bold text-slate-100">Review Part Identity</h2>
          <button onClick={onClose} className="p-2 text-slate-400 hover:text-white rounded-lg hover:bg-slate-800 transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 overflow-y-auto space-y-6">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <div className="text-xs text-slate-500 uppercase font-semibold">Part Number (BOM)</div>
              <div className="text-lg font-mono text-slate-200 mt-1">{record.internal_part_number || 'Missing'}</div>
              <div className="text-xs mt-1 text-slate-400">
                Classified as: <span className="text-blue-400">{record.part_classification}</span>
              </div>
              {record.description && (
                <div className="text-xs text-slate-400 mt-1">{record.description}</div>
              )}
            </div>
            <div>
              <div className="text-xs text-slate-500 uppercase font-semibold">Current Resolution</div>
              <div className={`mt-1 text-sm font-semibold uppercase ${record.resolution_status === 'RESOLVED' ? 'text-emerald-400' : 'text-amber-400'}`}>
                {record.resolution_status.replace(/_/g, ' ')}
              </div>
              {record.manufacturer_raw && (
                <div className="text-xs text-slate-400 mt-1">Original Manufacturer Text: {record.manufacturer_raw}</div>
              )}
            </div>
          </div>

          <div className="border-t border-slate-800 pt-4 grid grid-cols-2 gap-4">
             <LifecycleLookupStatus record={record} />
             {record.internal_part_number && (
               <LifecycleStatusCard
                 internalPartNumber={record.internal_part_number}
                 resolvedMpn={record.manufacturer_part_number || record.proposed_mpn || record.internal_part_number}
                 canonicalManufacturer={
                   record.canonical_manufacturer ||
                   (record.manufacturers.length === 1 ? (record.manufacturers[0].canonical || record.manufacturers[0].raw) : null)
                 }
                 lookupAllowed={record.lifecycle_lookup_allowed}
               />
             )}
          </div>

          {(record.verified_identities?.length ?? 0) > 0 && (
            <div className="bg-emerald-950/20 border border-emerald-800/50 p-4 rounded-lg space-y-2">
              <div className="text-xs font-semibold uppercase tracking-wider text-emerald-400">
                Verified Manufacturer Identities ({record.verified_identities!.length} Separated OEM{record.verified_identities!.length > 1 ? 's' : ''})
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                {record.verified_identities!.map((v, i) => (
                  <div key={i} className="bg-slate-950/80 border border-emerald-800/40 rounded p-2.5 text-xs space-y-1">
                    <div className="font-semibold text-emerald-300">{v.canonical_manufacturer}</div>
                    <div className="font-mono text-white">MPN: {v.manufacturer_part_number}</div>
                    {v.verification_evidence && (
                      <div className="text-slate-400 truncate" title={v.verification_evidence}>
                        Evidence: {v.verification_evidence}
                      </div>
                    )}
                    <div className="text-[10px] text-slate-500">
                      Lifecycle/compliance/stock remain isolated to this OEM.
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {record.suggested_mpn_clue && !isVerified && (
            <div className="bg-blue-950/30 border border-blue-500/30 p-3.5 rounded-lg space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs text-blue-200 flex flex-wrap items-center gap-1.5">
                  <strong className="text-blue-300">Description MPN Clue (Unverified):</strong>
                  <span className="font-mono font-bold text-white">{record.suggested_mpn_clue}</span>
                  {record.clue_raw && record.clue_raw.toUpperCase() !== record.suggested_mpn_clue.toUpperCase() && (
                    <span className="text-[11px] text-slate-300">(Raw: {record.clue_raw})</span>
                  )}
                  {record.clue_classification && (
                    <span className="px-1.5 py-0.5 rounded bg-amber-900/50 border border-amber-700/50 text-[10px] font-semibold text-amber-200">
                      {record.clue_classification.replace(/_/g, ' ')}
                    </span>
                  )}
                </div>
                {!isDraft && (
                  <button
                    type="button"
                    onClick={() => {
                      const clueVal = record.suggested_mpn_clue || '';
                      setMpnInput(clueVal);
                      setCandidateMpnInputs((prev) => {
                        const next = { ...prev };
                        for (const m of record.manufacturers) {
                          if (!next[m.raw]) next[m.raw] = clueVal;
                        }
                        return next;
                      });
                    }}
                    className="px-2.5 py-1 rounded bg-blue-600/80 hover:bg-blue-500 text-white text-[11px] font-semibold shrink-0 cursor-pointer"
                  >
                    Use Clue for Candidate Check
                  </button>
                )}
              </div>
              {record.clue_extraction_reason && (
                <div className="text-[11px] text-blue-200/85">{record.clue_extraction_reason}</div>
              )}
              {record.clue_evidence_requirements && record.clue_evidence_requirements.length > 0 && (
                <div className="text-[11px] text-slate-300 bg-slate-950/70 border border-slate-800 rounded p-2 space-y-0.5">
                  <div className="font-semibold text-amber-300">Required Independent Evidence Before Approval:</div>
                  {record.clue_evidence_requirements.map((reqText, rIdx) => (
                    <div key={rIdx}>• {reqText}</div>
                  ))}
                </div>
              )}
            </div>
          )}

          {showCandidateInvestigationCards && (
            <div className="bg-amber-950/20 border border-amber-800/40 p-4 rounded-lg space-y-4">
              <div>
                <h3 className="text-amber-300 font-semibold text-sm flex items-center gap-2">
                  <ShieldAlert className="w-4 h-4" />
                  Per-Manufacturer Identity Investigation ({record.manufacturers.length} Candidates)
                </h3>
                <p className="text-xs text-amber-200/75 mt-1">
                  Inspect each manufacturer separately. Provider results never auto-approve uncertain mappings and never overwrite another manufacturer&apos;s verified identity.
                </p>
              </div>

              <div className="space-y-3">
                {record.manufacturers.map((m, idx) => {
                  const vRes = verifyResults[m.raw];
                  const isBusy = checkingMfrKey === m.raw || loading;
                  const alreadyVerified = m.verification_status === 'VERIFIED';

                  return (
                    <div key={idx} className="bg-slate-950/80 border border-slate-800 rounded-lg p-3.5 space-y-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="text-sm font-semibold text-slate-100">{m.raw}</div>
                          <div className="text-xs text-slate-400">
                            Canonical: <span className="text-blue-300">{m.canonical || m.raw}</span>{' '}
                            <span className="ml-2 px-1.5 py-0.5 rounded bg-slate-800 text-[10px] text-slate-300">
                              {m.status.replace(/_/g, ' ')}
                            </span>
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          {m.decision_action && (
                            <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                              Action: {m.decision_action.replace(/_/g, ' ')}
                            </span>
                          )}
                          {m.verification_status && (
                            <span
                              className={`text-[10px] px-2 py-0.5 rounded font-semibold ${
                                alreadyVerified
                                  ? 'bg-emerald-900/50 text-emerald-300'
                                  : m.verification_status === 'REJECTED'
                                  ? 'bg-rose-900/50 text-rose-300'
                                  : 'bg-blue-900/50 text-blue-300'
                              }`}
                            >
                              {m.verification_status}
                            </span>
                          )}
                        </div>
                      </div>

                      {m.ambiguity_reason && (
                        <div className="text-xs text-amber-300/90 bg-amber-950/30 border border-amber-800/30 rounded px-2.5 py-1.5">
                          {m.ambiguity_reason}
                        </div>
                      )}

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                        <div>
                          <label className="block text-[11px] text-slate-400 mb-1">Candidate / Verified MPN</label>
                          <input
                            type="text"
                            disabled={alreadyVerified}
                            value={candidateMpnInputs[m.raw] ?? ''}
                            onChange={(e) => setCandidateMpnInputs((p) => ({ ...p, [m.raw]: e.target.value }))}
                            placeholder="MPN to check/verify..."
                            className="w-full bg-slate-900 border border-slate-700 rounded px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-60"
                          />
                        </div>
                        <div>
                          <label className="block text-[11px] text-slate-400 mb-1">Verification Evidence / AML / Spec Ref</label>
                          <input
                            type="text"
                            disabled={alreadyVerified}
                            value={candidateEvidenceInputs[m.raw] ?? ''}
                            onChange={(e) => setCandidateEvidenceInputs((p) => ({ ...p, [m.raw]: e.target.value }))}
                            placeholder="e.g. Company AML doc, datasheet URL, QPL listing..."
                            className="w-full bg-slate-900 border border-slate-700 rounded px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-60"
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                        <button
                          type="button"
                          disabled={isBusy || m.eligible_for_provider_check === false}
                          onClick={() => handleCheckDigiKeyCandidate(m)}
                          className="px-2.5 py-1.5 bg-indigo-900/50 hover:bg-indigo-800/70 border border-indigo-700/50 text-indigo-200 rounded text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-40 cursor-pointer"
                        >
                          <Search className="w-3.5 h-3.5" />
                          {checkingMfrKey === m.raw ? 'Checking...' : 'Check DigiKey (Candidate Only)'}
                        </button>

                        {!alreadyVerified && (
                          <div className="flex flex-wrap gap-1.5">
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => handleCandidateDecision(m, 'UNRESOLVED')}
                              className="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded text-xs disabled:opacity-50 cursor-pointer"
                            >
                              Leave Unresolved
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => handleCandidateDecision(m, 'REQUEST_COMPANY_DOCS')}
                              className="px-2.5 py-1 bg-amber-900/50 hover:bg-amber-800/70 text-amber-200 rounded text-xs inline-flex items-center gap-1 disabled:opacity-50 cursor-pointer"
                            >
                              <FileQuestion className="w-3 h-3" />
                              Request Docs
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => handleCandidateDecision(m, 'REJECT')}
                              className="px-2.5 py-1 bg-rose-900/50 hover:bg-rose-800/70 text-rose-200 rounded text-xs inline-flex items-center gap-1 disabled:opacity-50 cursor-pointer"
                            >
                              <Ban className="w-3 h-3" />
                              Reject
                            </button>
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => handleCandidateDecision(m, 'ACCEPT', !isAdmin)}
                              className="px-2.5 py-1 bg-emerald-700 hover:bg-emerald-600 text-white rounded text-xs font-medium inline-flex items-center gap-1 disabled:opacity-50 cursor-pointer"
                            >
                              <Check className="w-3 h-3" />
                              {isAdmin ? 'Accept & Verify' : 'Save Draft'}
                            </button>
                          </div>
                        )}
                      </div>

                      {vRes && (
                        <div className="bg-slate-900 border border-slate-700/70 rounded p-2.5 text-xs space-y-1.5">
                          <div className="flex items-center justify-between text-slate-300">
                            <span>
                              Provider Check: <strong className="text-white">{vRes.verification_outcome}</strong>
                              {vRes.is_clue_discovery && (
                                <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-amber-900/50 text-amber-200">
                                  Clue Candidate Only ({vRes.clue_classification || 'UNVERIFIED'})
                                </span>
                              )}
                            </span>
                            <span className="text-[10px] text-slate-400">
                              Auto-approved: No | Persisted: No
                            </span>
                          </div>
                          {vRes.clue_search_note && (
                            <div className="text-[11px] text-amber-300/90">{vRes.clue_search_note}</div>
                          )}
                          <div className="text-slate-400">{vRes.reason}</div>
                          {vRes.candidates.length > 0 && (
                            <div className="space-y-1 pt-1">
                              {vRes.candidates.map((cand, cIdx) => (
                                <div key={cIdx} className="bg-slate-950/70 border border-slate-800 rounded px-2 py-1.5 flex flex-wrap justify-between gap-2">
                                  <div>
                                    <span className="font-mono text-slate-200">{cand.candidate_mpn || '-'}</span>{' '}
                                    <span className="text-slate-400">({cand.candidate_manufacturer || 'Unknown'})</span>
                                    <div className="text-[10px] text-slate-500">{cand.match_reason}</div>
                                  </div>
                                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-200 h-fit">
                                    {cand.match_classification}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {!showCandidateInvestigationCards && !isVerified && !isDraft && (record.resolution_status === 'REQUIRES_MPN_MAPPING' || record.resolution_status === 'AMBIGUOUS') && (
            <div className="space-y-4">
               {record.manufacturers.length === 0 && (
                 <div>
                   <label className="block text-sm font-medium text-slate-300 mb-1">Manufacturer (OEM)</label>
                   <input
                     type="text"
                     value={selectedMfr}
                     onChange={(e) => setSelectedMfr(e.target.value)}
                     placeholder="Enter verified OEM name..."
                     className="w-full bg-slate-950 border border-slate-700 rounded-lg px-4 py-2 text-slate-200 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
                   />
                 </div>
               )}
               <div>
                  <label className="block text-sm font-medium text-slate-300 mb-1">Manufacturer Part Number (MPN)</label>
                  <input
                    type="text"
                    value={mpnInput}
                    onChange={(e) => setMpnInput(e.target.value)}
                    placeholder="Enter explicit verified MPN (never guessed)..."
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-4 py-2 text-slate-200 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
                  />
               </div>
               <div>
                  <label className="block text-sm font-medium text-slate-300 mb-1">Engineering Evidence / Datasheet Reference</label>
                  <textarea
                    rows={2}
                    value={notesInput}
                    onChange={(e) => setNotesInput(e.target.value)}
                    placeholder="Optional datasheet URL, OEM spec note, or verification basis..."
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-4 py-2 text-sm text-slate-200 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
                  />
               </div>
               <div className="flex justify-end">
                  <button 
                    onClick={handleSaveDraft}
                    disabled={loading || !mpnInput || !selectedMfr}
                    className="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-lg disabled:opacity-50 flex items-center font-medium"
                  >
                    Save as DRAFT Mapping
                  </button>
               </div>
            </div>
          )}

          {isDraft && (
            <div className="bg-slate-950 p-4 rounded-lg border border-slate-800 space-y-4">
              <h3 className="text-slate-200 font-bold">Mapping Verification</h3>
              <p className="text-sm text-slate-400">
                You are verifying that IPN <span className="text-white font-mono">{record.internal_part_number}</span> explicitly corresponds to MPN{' '}
                <span className="text-white font-mono">{record.manufacturer_part_number || record.proposed_mpn || 'N/A'}</span>.
              </p>
              {record.mapping_notes && (
                <div className="text-xs text-slate-300 bg-slate-900 border border-slate-800 rounded p-2.5">
                  Evidence ({record.mapping_source || 'MANUAL'}): {record.mapping_notes}
                </div>
              )}
              {isAdmin ? (
                <div className="flex justify-end space-x-3 pt-2">
                  <button
                    onClick={handleReject}
                    disabled={loading}
                    className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-lg disabled:opacity-50 font-medium"
                  >
                    Reject Mapping
                  </button>
                  <button
                    onClick={handleVerify}
                    disabled={loading}
                    className="px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg disabled:opacity-50 flex items-center font-medium"
                  >
                    <Check className="w-4 h-4 mr-2" />
                    Verify Mapping
                  </button>
                </div>
              ) : (
                <div className="text-xs text-amber-400 bg-amber-500/10 border border-amber-500/20 rounded-lg px-3 py-2">
                  Administrator privileges are required to verify or reject draft mappings.
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
