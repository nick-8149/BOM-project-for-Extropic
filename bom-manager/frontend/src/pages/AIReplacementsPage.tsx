import { useState, useEffect } from 'react';
import {
  Brain,
  Search,
  Target,
  ShieldAlert,
  Cpu,
  Bot,
  ChevronDown,
  AlertTriangle,
  ExternalLink,
  CheckCircle2,
  XCircle,
  Lock,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import {
  runVerifiedAIReplacement,
  type CandidateIdentityStatus,
  type CompatibilityClassification,
  type HumanReplacementReviewResponse,
  type VerifiedReplacementCandidateOut,
  type VerifyReplaceResponse,
} from '../api/identityClient';
import { isSafeHttpUrl } from '../utils/lifecycleProvider';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { AIComparisonModal } from '../components/AIComparisonModal';
import { AIExplanationChat } from '../components/AIExplanationChat';
import { AIReviewModal } from '../components/AIReviewModal';

interface Part {
  id: string;
  part_number: string;
  description?: string;
  category?: string;
  package_type?: string;
  lifecycle_status?: string;
  rohs_status?: string;
}

const IDENTITY_BADGE_STYLES: Record<CandidateIdentityStatus, { label: string; className: string }> = {
  IDENTITY_VERIFIED: {
    label: 'Identity Verified',
    className: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  },
  AI_GENERATED_UNVERIFIED: {
    label: 'AI-Generated Unverified',
    className: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  },
  VERIFICATION_FAILED: {
    label: 'Verification Failed',
    className: 'bg-red-500/15 text-red-300 border-red-500/30',
  },
  VERIFICATION_UNAVAILABLE: {
    label: 'Verification Unavailable',
    className: 'bg-slate-700/60 text-slate-300 border-slate-600',
  },
};

const COMPAT_BADGE_STYLES: Record<CompatibilityClassification, { label: string; className: string }> = {
  VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS: {
    label: 'Verified Compatible (Known Specs)',
    className: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  },
  POTENTIALLY_COMPATIBLE: {
    label: 'Potentially Compatible',
    className: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  },
  INCOMPATIBLE: {
    label: 'Incompatible',
    className: 'bg-red-500/15 text-red-300 border-red-500/30',
  },
  INSUFFICIENT_INFORMATION: {
    label: 'Insufficient Information',
    className: 'bg-slate-700/60 text-slate-300 border-slate-600',
  },
  UNVERIFIED_CANDIDATE: {
    label: 'Unverified Candidate',
    className: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  },
};

export default function AIReplacementsPage() {
  const { token } = useAuth();
  const { showToast } = useToast();

  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<Part[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [showDropdown, setShowDropdown] = useState(false);

  const [selectedPart, setSelectedPart] = useState<Part | null>(null);
  const [replacementGoal, setReplacementGoal] = useState('eol');
  const [requiredQuantity, setRequiredQuantity] = useState<number>(10);

  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [verifyResult, setVerifyResult] = useState<VerifyReplaceResponse | null>(null);

  // Modals & transient human review state (kept strictly in React memory; zero browser storage)
  const [compareCandidate, setCompareCandidate] = useState<VerifiedReplacementCandidateOut | null>(null);
  const [showChat, setShowChat] = useState(false);
  const [reviewCandidate, setReviewCandidate] = useState<VerifiedReplacementCandidateOut | null>(null);
  const [submittedReviews, setSubmittedReviews] = useState<Record<string, HumanReplacementReviewResponse>>({});

  useEffect(() => {
    if (searchQuery.length < 2) {
      setSearchResults([]);
      return;
    }

    const delay = setTimeout(() => {
      setIsSearching(true);
      apiRequest<Part[]>(`/api/v1/parts/search?q=${encodeURIComponent(searchQuery)}`, { token })
        .then((data) => {
          setSearchResults(data);
          setShowDropdown(true);
        })
        .catch(() => showToast('Failed to search parts', 'error'))
        .finally(() => setIsSearching(false));
    }, 300);

    return () => clearTimeout(delay);
  }, [searchQuery, token, showToast]);

  const handleSelectPart = (part: Part) => {
    setSelectedPart(part);
    setSearchQuery(part.part_number);
    setShowDropdown(false);
    setVerifyResult(null);
    setSubmittedReviews({});
  };

  const handleAnalyze = async () => {
    if (!selectedPart || !token) return;

    setIsAnalyzing(true);
    setVerifyResult(null);

    try {
      const data = await runVerifiedAIReplacement(token, selectedPart.id, {
        replacement_goal: replacementGoal,
        required_quantity: Math.max(1, requiredQuantity || 1),
        max_candidates: 5,
      });
      setVerifyResult(data);
      showToast('Verified replacement evaluation completed (transient memory only).', 'success');
    } catch {
      showToast('Failed to execute verified replacement workflow.', 'error');
    } finally {
      setIsAnalyzing(false);
    }
  };

  return (
    <div className="space-y-6 animate-fadeIn pb-12">
      {/* Header */}
      <div className="pb-5 border-b border-slate-800/80 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <h1 className="text-3xl font-extrabold tracking-tight bg-gradient-to-r from-blue-400 via-indigo-400 to-purple-400 bg-clip-text text-transparent flex items-center gap-3">
            <Brain className="w-8 h-8 text-blue-500 glow-blue rounded" />
            Verified AI Replacement & Compatibility Engine
          </h1>
          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-bold bg-slate-900 border border-slate-700 text-slate-300">
            <Lock className="w-3.5 h-3.5 text-emerald-400" />
            Manual Trigger Only • Zero Auto-Persistence
          </span>
        </div>

        <div className="bg-amber-500/10 border border-amber-500/20 rounded-lg p-3 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-amber-500 shrink-0 mt-0.5" />
          <p className="text-xs text-amber-200/85 leading-relaxed font-medium">
            <span className="font-bold text-amber-400">ENGINEERING DECISION SUPPORT ONLY: </span>
            AI suggests candidate MPNs strictly from local customer catalog descriptors without seeing DigiKey product payloads. Every candidate is verified against DigiKey Identity &amp; Product specs and scored deterministically. Automated compatibility never proves pinout, timing curves, thermal dissipation, or PCB drop-in equivalence.
          </p>
        </div>
      </div>

      {/* Control Panel */}
      <div className="glass-panel rounded-2xl p-6 grid grid-cols-1 md:grid-cols-12 gap-5 relative z-30">
        {/* Search */}
        <div className="md:col-span-4 space-y-2 relative">
          <label className="text-[10px] font-bold uppercase tracking-widest text-slate-400 flex items-center gap-2">
            <Search className="w-3.5 h-3.5" /> Component Search
          </label>
          <div className="relative">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search by part number or description..."
              className="w-full bg-slate-950 border border-slate-800 rounded-xl pl-4 pr-10 py-3 text-sm text-slate-200 placeholder:text-slate-600 focus:outline-none focus:border-blue-500 transition-colors"
            />
            {isSearching && (
              <div className="absolute right-3 top-3.5 w-4 h-4 border-2 border-blue-500/30 border-t-blue-500 rounded-full animate-spin" />
            )}
          </div>

          {showDropdown && searchResults.length > 0 && (
            <div className="absolute top-full left-0 right-0 mt-2 bg-slate-900 border border-slate-700 rounded-xl shadow-2xl max-h-60 overflow-y-auto z-50">
              {searchResults.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => handleSelectPart(p)}
                  className="w-full text-left p-3 hover:bg-slate-800 border-b border-slate-800/50 last:border-0 transition-colors flex items-center justify-between"
                >
                  <div>
                    <div className="font-mono text-sm font-bold text-blue-400">{p.part_number}</div>
                    <div className="text-[10px] text-slate-400 truncate max-w-[280px]">{p.description || p.category}</div>
                  </div>
                  <div className="text-[9px] font-bold uppercase tracking-wider text-slate-500">{p.lifecycle_status}</div>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Goal Selection */}
        <div className="md:col-span-4 space-y-2 relative">
          <label className="text-[10px] font-bold uppercase tracking-widest text-slate-400 flex items-center gap-2">
            <Target className="w-3.5 h-3.5" /> Replacement Goal
          </label>
          <div className="relative">
            <select
              value={replacementGoal}
              onChange={(e) => setReplacementGoal(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-xl pl-4 pr-10 py-3 text-sm text-slate-200 appearance-none focus:outline-none focus:border-blue-500 transition-colors cursor-pointer"
            >
              <option value="eol">End of Life (EOL) Replacement</option>
              <option value="compliance">RoHS / Compliance Fix</option>
              <option value="risk_mitigation">Supply Chain Risk Mitigation</option>
              <option value="cost_reduction">Cost Reduction Alternative</option>
            </select>
            <ChevronDown className="absolute right-4 top-3.5 w-4 h-4 text-slate-500 pointer-events-none" />
          </div>
        </div>

        {/* Required Qty */}
        <div className="md:col-span-2 space-y-2">
          <label className="text-[10px] font-bold uppercase tracking-widest text-slate-400">
            Required Qty
          </label>
          <input
            type="number"
            min={1}
            max={1000000}
            value={requiredQuantity}
            onChange={(e) => setRequiredQuantity(Math.max(1, Number(e.target.value) || 1))}
            className="w-full bg-slate-950 border border-slate-800 rounded-xl px-4 py-3 text-sm font-mono text-slate-200 focus:outline-none focus:border-blue-500 transition-colors"
          />
        </div>

        {/* Explicit Action Trigger */}
        <div className="md:col-span-2 flex items-end">
          <button
            type="button"
            onClick={handleAnalyze}
            disabled={!selectedPart || isAnalyzing}
            className="w-full h-11 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 disabled:cursor-not-allowed text-white font-bold text-sm rounded-xl transition-all shadow-lg shadow-blue-600/20 flex items-center justify-center gap-2 group"
          >
            {isAnalyzing ? (
              <>
                <Bot className="w-4 h-4 animate-pulse text-blue-200" />
                <span>Verifying...</span>
              </>
            ) : (
              <>
                <Brain className="w-4 h-4 group-hover:scale-110 transition-transform" />
                <span>Analyze &amp; Verify</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Loading */}
      {isAnalyzing && (
        <div className="glass-panel rounded-2xl p-12 flex flex-col items-center justify-center space-y-4">
          <div className="relative">
            <div className="w-16 h-16 border-4 border-blue-500/20 border-t-blue-500 rounded-full animate-spin" />
            <Brain className="w-6 h-6 text-blue-400 absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 animate-pulse" />
          </div>
          <div className="text-sm font-bold text-slate-300">Generating AI candidates &amp; running DigiKey + deterministic verification...</div>
          <p className="text-xs text-slate-500 max-w-md text-center">
            Enforcing strict MPN/manufacturer checks, SI-normalized specification comparison, and transient retention policies.
          </p>
        </div>
      )}

      {/* Verified Results */}
      {!isAnalyzing && verifyResult && (
        <div className="space-y-6 animate-fadeInUp">
          {/* Storage & Provenance Notice */}
          <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs">
            <div className="space-y-1">
              <div className="font-bold text-slate-200">{verifyResult.attribution_notice}</div>
              <div className="text-slate-400">{verifyResult.limitations_notice}</div>
            </div>
            <div className="flex flex-wrap gap-2 shrink-0">
              <span className="px-2.5 py-1 rounded-lg bg-slate-950 border border-slate-800 font-mono text-[11px] text-emerald-300">
                Mode: {verifyResult.storage_mode}
              </span>
              <span className="px-2.5 py-1 rounded-lg bg-slate-950 border border-slate-800 font-mono text-[11px] text-blue-300">
                Gemini DigiKey Leak: {verifyResult.digikey_data_sent_to_gemini ? 'YES' : 'NO'}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* Left Column: Original Component & AI Summary */}
            <div className="lg:col-span-4 space-y-6">
              <div className="glass-panel rounded-2xl overflow-hidden">
                <div className="p-5 border-b border-slate-800/60 flex items-center justify-between bg-slate-900/30">
                  <h3 className="text-xs font-bold uppercase tracking-widest text-slate-400 flex items-center gap-2">
                    <Cpu className="w-4 h-4" /> Original Component
                  </h3>
                  <span className={`text-[10px] px-2 py-0.5 rounded border font-bold ${verifyResult.original_part.original_digikey_verified ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30' : 'bg-slate-800 text-slate-400 border-slate-700'}`}>
                    {verifyResult.original_part.original_digikey_verified ? 'DigiKey Verified Baseline' : 'Local Catalog Baseline'}
                  </span>
                </div>
                <div className="p-5 space-y-4">
                  <div>
                    <div className="font-mono text-xl font-black text-white">{verifyResult.original_part.part_number}</div>
                    <div className="text-xs text-slate-400 mt-0.5">Mfr: {verifyResult.original_part.manufacturer || 'Unknown'}</div>
                    <div className="text-xs text-slate-400 mt-1">{verifyResult.original_part.description}</div>
                  </div>

                  <div className="grid grid-cols-2 gap-3 pt-3 border-t border-slate-800/60 text-xs">
                    <div>
                      <div className="text-[9px] text-slate-500 uppercase font-bold tracking-wider mb-1">Detected Family</div>
                      <div className="font-semibold text-slate-200">{verifyResult.original_part.category}</div>
                    </div>
                    <div>
                      <div className="text-[9px] text-slate-500 uppercase font-bold tracking-wider mb-1">Package</div>
                      <div className="font-semibold text-slate-200">{verifyResult.original_part.package_type || 'Unknown'}</div>
                    </div>
                    <div>
                      <div className="text-[9px] text-slate-500 uppercase font-bold tracking-wider mb-1">Catalog Lifecycle</div>
                      <div className="font-semibold text-slate-200">{verifyResult.original_part.lifecycle_status || 'Unknown'}</div>
                    </div>
                    <div>
                      <div className="text-[9px] text-slate-500 uppercase font-bold tracking-wider mb-1">RoHS</div>
                      <div className="font-semibold text-slate-200">{verifyResult.original_part.rohs_status || 'Unknown'}</div>
                    </div>
                  </div>

                  {verifyResult.original_part.missing_critical_specs.length > 0 && (
                    <div className="bg-slate-950 rounded-xl p-3 border border-slate-800">
                      <div className="text-[10px] font-bold uppercase tracking-widest text-amber-400 mb-1.5">
                        Missing Critical Baseline Specs
                      </div>
                      <ul className="space-y-1 text-xs text-slate-400">
                        {verifyResult.original_part.missing_critical_specs.map((spec) => (
                          <li key={spec}>• {spec}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              </div>

              {/* AI Qualitative Evaluation */}
              <div className="glass-panel rounded-2xl overflow-hidden border-blue-500/20">
                <div className="p-5 border-b border-slate-800/60 flex items-center justify-between bg-blue-950/30">
                  <h3 className="text-xs font-bold uppercase tracking-widest text-blue-400 flex items-center gap-2">
                    <Bot className="w-4 h-4" /> AI Suggestion Context
                  </h3>
                  <span className="text-[10px] px-2.5 py-1 rounded-full border bg-slate-900 border-slate-700 text-slate-300 font-bold">
                    {verifyResult.ai_provider_status}
                  </span>
                </div>

                <div className="p-5 space-y-4">
                  <p className="text-xs text-slate-300 leading-relaxed">
                    {verifyResult.ai_summary || 'AI generated MPN candidates strictly for verification below.'}
                  </p>

                  {verifyResult.ai_warnings.length > 0 && (
                    <div className="bg-slate-950 rounded-xl p-3 border border-slate-800">
                      <h4 className="text-[10px] font-bold uppercase tracking-widest text-slate-500 mb-1.5">Workflow &amp; AI Warnings</h4>
                      <ul className="space-y-1 text-xs text-slate-400">
                        {verifyResult.ai_warnings.map((w, i) => (
                          <li key={i}>• {w}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <button
                    type="button"
                    onClick={() => setShowChat(true)}
                    className="w-full py-2.5 bg-indigo-500/10 hover:bg-indigo-500/20 text-indigo-400 text-xs font-bold rounded-xl border border-indigo-500/30 transition-colors flex items-center justify-center gap-2"
                  >
                    <Brain className="w-4 h-4" /> Ask AI Explanation Chat
                  </button>
                </div>
              </div>
            </div>

            {/* Right Column: Verified & Deterministically Ranked Candidates */}
            <div className="lg:col-span-8 space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-200 flex items-center gap-2">
                  Ranked Replacement Candidates
                  <span className="bg-slate-800 text-slate-300 px-2 py-0.5 rounded-full text-[10px]">
                    {verifyResult.candidates.length}
                  </span>
                </h3>
                {verifyResult.top_candidate_mpn ? (
                  <span className="text-xs text-emerald-400 font-semibold">
                    Top Recommended for Engineer Review: <span className="font-mono">{verifyResult.top_candidate_mpn}</span>
                  </span>
                ) : (
                  <span className="text-xs text-amber-400 font-semibold">
                    No candidate qualifies for automatic recommendation
                  </span>
                )}
              </div>

              {verifyResult.candidates.length === 0 ? (
                <div className="glass-panel p-12 text-center rounded-2xl border-dashed border-slate-700">
                  <span className="text-slate-500 text-sm font-medium">
                    No valid replacement candidates remained after validation filtering.
                  </span>
                </div>
              ) : (
                verifyResult.candidates.map((candidate) => {
                  const idBadge = IDENTITY_BADGE_STYLES[candidate.identity_status];
                  const compatBadge = COMPAT_BADGE_STYLES[candidate.compatibility_classification];
                  const recordedReview = submittedReviews[candidate.candidate_key];

                  return (
                    <div
                      key={candidate.candidate_key}
                      className={`glass-panel rounded-2xl p-5 relative overflow-hidden transition-all ${
                        candidate.recommended_for_review && candidate.rank === 1
                          ? 'border-emerald-500/40 shadow-[0_0_20px_rgba(16,185,129,0.06)]'
                          : candidate.compatibility_classification === 'INCOMPATIBLE' || candidate.lifecycle.lifecycle_status === 'OBSOLETE'
                          ? 'border-red-500/30'
                          : ''
                      }`}
                    >
                      <div className={`absolute top-0 left-0 w-8 h-8 rounded-br-2xl flex items-center justify-center font-black text-sm ${candidate.recommended_for_review && candidate.rank === 1 ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-slate-400'}`}>
                        {candidate.rank}
                      </div>

                      <div className="ml-8 space-y-4">
                        {/* Title + Badges + Separated Metrics */}
                        <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                          <div className="space-y-1.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono font-bold text-lg text-blue-400">
                                {candidate.verified_mpn || candidate.suggested_mpn}
                              </span>
                              <span className={`text-[10px] px-2 py-0.5 rounded-full border font-bold ${idBadge.className}`}>
                                {idBadge.label}
                              </span>
                              <span className={`text-[10px] px-2 py-0.5 rounded-full border font-bold ${compatBadge.className}`}>
                                {compatBadge.label}
                              </span>
                            </div>
                            <div className="text-xs text-slate-400">
                              OEM: <span className="text-slate-200 font-medium">{candidate.verified_manufacturer || candidate.suggested_manufacturer || 'Unknown'}</span>
                              {candidate.product_description && ` — ${candidate.product_description}`}
                            </div>
                            <div className="text-[11px] text-slate-500">{candidate.identity_message}</div>
                          </div>

                          {/* Distinct Technical Compatibility Score vs Evidence Completeness */}
                          <div className="flex gap-4 shrink-0 bg-slate-950/70 border border-slate-800 rounded-xl px-4 py-2.5">
                            <div className="text-right">
                              <div className="text-xl font-black text-slate-100">
                                {candidate.technical_compatibility_score !== null ? `${candidate.technical_compatibility_score}%` : 'N/A'}
                              </div>
                              <div className="text-[9px] text-slate-500 font-bold uppercase tracking-wider">Tech Spec Match</div>
                            </div>
                            <div className="border-l border-slate-800 pl-4 text-right">
                              <div className="text-xl font-black text-indigo-300">
                                {candidate.evidence_completeness_pct}%
                              </div>
                              <div className="text-[9px] text-slate-500 font-bold uppercase tracking-wider">
                                Evidence ({candidate.matched_critical_count}/{candidate.total_critical_count} crit)
                              </div>
                            </div>
                          </div>
                        </div>

                        {/* Separated Lifecycle / Stock / Pricing Strip */}
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 bg-slate-950/60 border border-slate-800/80 rounded-xl p-3 text-xs">
                          <div>
                            <div className="text-[9px] text-slate-500 uppercase font-bold">Lifecycle Status</div>
                            <div className={`font-bold flex items-center gap-1 mt-0.5 ${candidate.lifecycle.is_obsolete_or_eol ? 'text-red-400' : candidate.lifecycle.lifecycle_status === 'ACTIVE' ? 'text-emerald-400' : 'text-amber-300'}`}>
                              {candidate.lifecycle.is_obsolete_or_eol && <ShieldAlert className="w-3.5 h-3.5" />}
                              {candidate.lifecycle.lifecycle_status}
                            </div>
                            {candidate.lifecycle.last_time_buy_date && (
                              <div className="text-[10px] text-amber-400 mt-0.5">LTB: {candidate.lifecycle.last_time_buy_date.slice(0, 10)}</div>
                            )}
                          </div>

                          <div>
                            <div className="text-[9px] text-slate-500 uppercase font-bold">Stock Availability</div>
                            <div className={`font-bold mt-0.5 ${candidate.procurement.stock_status === 'IN_STOCK' ? 'text-emerald-400' : candidate.procurement.stock_status === 'OUT_OF_STOCK' ? 'text-red-400' : 'text-amber-300'}`}>
                              {candidate.procurement.stock_status}
                            </div>
                            <div className="text-[10px] text-slate-400">
                              {candidate.procurement.available_stock !== null ? `${candidate.procurement.available_stock} available` : 'Qty unknown'}
                            </div>
                          </div>

                          <div>
                            <div className="text-[9px] text-slate-500 uppercase font-bold">Est. Purchase Cost</div>
                            <div className="font-mono font-bold text-slate-200 mt-0.5">
                              {candidate.procurement.priced && candidate.procurement.extended_line_cost
                                ? `${candidate.procurement.currency || 'USD'} ${candidate.procurement.extended_line_cost}`
                                : 'Pricing unavailable'}
                            </div>
                            <div className="text-[10px] text-slate-400">
                              {candidate.procurement.unit_price ? `@ ${candidate.procurement.unit_price}/ea (qty ${candidate.procurement.purchase_quantity})` : 'Not $0.00'}
                            </div>
                          </div>

                          <div>
                            <div className="text-[9px] text-slate-500 uppercase font-bold">RoHS &amp; Links</div>
                            <div className="font-semibold text-slate-300 mt-0.5">{candidate.procurement.rohs_status || 'Unknown'}</div>
                            <div className="flex gap-2 mt-1">
                              {isSafeHttpUrl(candidate.procurement.datasheet_url) && (
                                <a
                                  href={candidate.procurement.datasheet_url!}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex items-center gap-0.5 text-[10px] text-blue-400 hover:underline"
                                >
                                  Datasheet <ExternalLink className="w-2.5 h-2.5" />
                                </a>
                              )}
                              {isSafeHttpUrl(candidate.procurement.product_url) && (
                                <a
                                  href={candidate.procurement.product_url!}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex items-center gap-0.5 text-[10px] text-indigo-400 hover:underline"
                                >
                                  DigiKey <ExternalLink className="w-2.5 h-2.5" />
                                </a>
                              )}
                            </div>
                          </div>
                        </div>

                        {/* AI Explanation */}
                        {candidate.ai_explanation && (
                          <div className="text-xs text-slate-300 bg-slate-950/40 p-3 rounded-xl border border-slate-800/50">
                            <span className="font-bold text-slate-400 uppercase text-[10px] tracking-wider mr-2">AI Explanation:</span>
                            {candidate.ai_explanation}
                          </div>
                        )}

                        {/* Critical Mismatches & Limitations */}
                        {candidate.critical_mismatches.length > 0 && (
                          <div className="bg-red-500/10 border border-red-500/20 rounded-xl p-3">
                            <div className="text-[10px] font-bold uppercase tracking-wider text-red-400 mb-1 flex items-center gap-1">
                              <XCircle className="w-3.5 h-3.5" /> Critical Mismatches
                            </div>
                            <ul className="text-xs text-red-200/85 space-y-0.5">
                              {candidate.critical_mismatches.map((m, i) => (
                                <li key={i}>• {m}</li>
                              ))}
                            </ul>
                          </div>
                        )}

                        {candidate.limitations.length > 0 && (
                          <div className="bg-amber-500/5 border border-amber-500/20 rounded-xl p-3">
                            <div className="text-[10px] font-bold uppercase tracking-wider text-amber-400 mb-1">
                              Engineering Limitations &amp; Warnings
                            </div>
                            <ul className="text-xs text-slate-400 space-y-0.5">
                              {candidate.limitations.map((lim, i) => (
                                <li key={i}>• {lim}</li>
                              ))}
                            </ul>
                          </div>
                        )}

                        {recordedReview && (
                          <div className="bg-emerald-500/10 border border-emerald-500/30 rounded-xl p-3 flex items-center justify-between text-xs text-emerald-300">
                            <span className="flex items-center gap-1.5 font-semibold">
                              <CheckCircle2 className="w-4 h-4" />
                              Review Recorded: {recordedReview.action_taken} ({recordedReview.decision})
                            </span>
                            <span className="font-mono text-[10px] text-emerald-400/80">Audit: {recordedReview.audit_log_id.slice(0, 8)}</span>
                          </div>
                        )}

                        {/* Actions */}
                        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-800/70">
                          <span className="text-[11px] text-slate-500">{candidate.rank_reason}</span>
                          <div className="flex gap-2">
                            <button
                              type="button"
                              onClick={() => setCompareCandidate(candidate)}
                              className="px-4 py-2 bg-slate-900 hover:bg-slate-800 text-slate-200 text-xs font-bold rounded-xl border border-slate-700 transition-colors"
                            >
                              Compare Specs
                            </button>
                            <button
                              type="button"
                              onClick={() => setReviewCandidate(candidate)}
                              className="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold rounded-xl shadow-lg shadow-blue-500/20 transition-colors"
                            >
                              Submit Engineering Review
                            </button>
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      {/* Modals */}
      {compareCandidate && verifyResult && (
        <AIComparisonModal
          isOpen={true}
          onClose={() => setCompareCandidate(null)}
          original={verifyResult.original_part}
          candidate={compareCandidate}
        />
      )}

      {reviewCandidate && verifyResult && (
        <AIReviewModal
          isOpen={true}
          onClose={() => setReviewCandidate(null)}
          originalPartId={verifyResult.original_part.part_id}
          partNumber={reviewCandidate.verified_mpn || reviewCandidate.suggested_mpn}
          candidateManufacturer={reviewCandidate.verified_manufacturer || reviewCandidate.suggested_manufacturer}
          identityStatus={reviewCandidate.identity_status}
          compatibilityClassification={reviewCandidate.compatibility_classification}
          limitationsSummary={reviewCandidate.limitations}
          onSuccess={(rev) => {
            if (rev) {
              setSubmittedReviews((prev) => ({
                ...prev,
                [reviewCandidate.candidate_key]: rev,
              }));
            }
          }}
        />
      )}

      <AIExplanationChat
        isOpen={showChat}
        onClose={() => setShowChat(false)}
        partId={selectedPart?.id || ''}
        analysisSummary={verifyResult?.ai_summary || ''}
      />
    </div>
  );
}
