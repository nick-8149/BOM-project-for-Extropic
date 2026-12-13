import type { TransientProductEvaluation } from '../api/identityClient';

export interface LifecycleRowLike {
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

export interface EffectiveLifecycleRow extends LifecycleRowLike {
  has_live_digikey: boolean;
  effective_verified: boolean;
  transient_eval?: TransientProductEvaluation | null;
}

export interface ReconciledLifecycleSummary {
  total_bom_items: number;
  verified_count: number;
  verified_unknown_count: number;
  digikey_count: number;
  historical_nexar_count: number;
  unknown_unverified_count: number;
  blocked_identity_count: number;
  obsolete_count: number;
  nrnd_count: number;
  eol_count: number;
  active_count: number;
  near_eol_count: number;
  fresh_count: number;
  coverage_pct: number;
}

export interface SessionSyncItem {
  bom_item_id: string;
  part_number: string;
  resolved_mpn?: string | null;
  canonical_manufacturer?: string | null;
  effective_lifecycle_status: string;
  lifecycle_usable: boolean;
  lifecycle_provider: string | null;
  freshness_status: string;
  rohs_status: string;
  risk_level: string;
  high_risk: boolean;
}

export function isUsableTransientEvaluation(ev?: TransientProductEvaluation | null): boolean {
  if (!ev) return false;
  if (
    ev.execution_type === 'FAILED' ||
    ev.execution_type === 'BLOCKED_BY_GATEKEEPER' ||
    ev.execution_type === 'BOUND_LIMIT_SKIPPED'
  ) {
    return false;
  }
  return Boolean(ev.lifecycle_status);
}

export function classifyTransientRohsStatus(rawRohs?: string | null): 'COMPLIANT' | 'NON-COMPLIANT' | 'NOT APPLICABLE' | null {
  if (!rawRohs) return null;
  const low = rawRohs.trim().toLowerCase();
  if (!low) return null;
  if (low.includes('non') && low.includes('compliant')) return 'NON-COMPLIANT';
  if (low.includes('compliant')) return 'COMPLIANT';
  if (low.includes('exempt') || low.includes('not applicable')) return 'NOT APPLICABLE';
  return null;
}

export function reconcileLifecycleRowsAndSummary<T extends LifecycleRowLike>(
  rows: T[],
  resolveTransient: (row: T) => TransientProductEvaluation | null
): { rows: (T & EffectiveLifecycleRow)[]; summary: ReconciledLifecycleSummary } {
  let verified_count = 0;
  let verified_unknown_count = 0;
  let digikey_count = 0;
  let historical_nexar_count = 0;
  let unknown_unverified_count = 0;
  let blocked_identity_count = 0;
  let obsolete_count = 0;
  let nrnd_count = 0;
  let eol_count = 0;
  let active_count = 0;
  let near_eol_count = 0;
  let fresh_count = 0;

  const today = new Date();
  const effectiveRows: (T & EffectiveLifecycleRow)[] = rows.map((r) => {
    if (!r.identity_lookup_allowed) {
      blocked_identity_count += 1;
    }
    const tEv = resolveTransient(r);
    const hasLiveDk = isUsableTransientEvaluation(tEv);
    const effectiveStatus = (hasLiveDk ? tEv?.lifecycle_status || 'UNKNOWN' : r.lifecycle_status || 'UNKNOWN')
      .trim()
      .toUpperCase();
    const effectiveSource = hasLiveDk ? 'digikey' : r.source;
    const effectiveLookupStatus = hasLiveDk ? 'SUCCESS' : r.lookup_status;
    const effectiveVerificationStatus = hasLiveDk ? 'VERIFIED' : r.verification_status;
    const effectiveFreshness = hasLiveDk ? 'FRESH' : r.freshness_status;
    const effectiveIsHistorical = hasLiveDk ? false : Boolean(r.is_historical_evidence);
    const effectiveRetrievedAt = hasLiveDk ? tEv?.retrieved_at || r.retrieved_at : r.retrieved_at;
    const effectiveEol = hasLiveDk ? tEv?.eol_date || tEv?.last_time_buy_date || null : r.eol_date;

    let effectiveYearsToEol = hasLiveDk ? null : r.years_to_eol;
    if (hasLiveDk && effectiveEol) {
      const eolDate = new Date(effectiveEol);
      if (!Number.isNaN(eolDate.getTime())) {
        effectiveYearsToEol = Math.round(((eolDate.getTime() - today.getTime()) / (1000 * 60 * 60 * 24 * 365.25)) * 100) / 100;
      }
    }

    const srcNorm = (effectiveSource || '').trim().toLowerCase();
    const isPersistedUsable =
      r.lookup_status === 'SUCCESS' &&
      r.freshness_status !== 'EXPIRED' &&
      (srcNorm === 'nexar' || srcNorm === 'digikey');
    const isVerified = hasLiveDk || isPersistedUsable;

    if (effectiveFreshness === 'FRESH' && isVerified) {
      fresh_count += 1;
    }

    if (isVerified) {
      verified_count += 1;
      if (srcNorm === 'digikey') {
        digikey_count += 1;
      } else if (srcNorm === 'nexar') {
        historical_nexar_count += 1;
      }

      if (effectiveStatus === 'OBSOLETE') {
        obsolete_count += 1;
      } else if (effectiveStatus === 'NRND') {
        nrnd_count += 1;
      } else if (effectiveStatus === 'EOL' || effectiveStatus === 'DEPRECATED') {
        eol_count += 1;
      } else if (effectiveStatus === 'ACTIVE') {
        active_count += 1;
      } else {
        verified_unknown_count += 1;
      }

      if (effectiveYearsToEol !== null && effectiveYearsToEol !== undefined && effectiveYearsToEol <= 2.0) {
        near_eol_count += 1;
      }
    } else {
      unknown_unverified_count += 1;
    }

    return {
      ...r,
      lifecycle_status: effectiveStatus,
      source: effectiveSource,
      lookup_status: effectiveLookupStatus,
      verification_status: effectiveVerificationStatus,
      freshness_status: effectiveFreshness,
      is_historical_evidence: effectiveIsHistorical,
      retrieved_at: effectiveRetrievedAt,
      eol_date: effectiveEol,
      years_to_eol: effectiveYearsToEol,
      has_live_digikey: hasLiveDk,
      effective_verified: isVerified,
      transient_eval: tEv,
    };
  });

  const total_bom_items = effectiveRows.length;
  const coverage_pct = total_bom_items > 0 ? Math.round((verified_count / total_bom_items) * 1000) / 10 : 0.0;

  return {
    rows: effectiveRows,
    summary: {
      total_bom_items,
      verified_count,
      verified_unknown_count,
      digikey_count,
      historical_nexar_count,
      unknown_unverified_count,
      blocked_identity_count,
      obsolete_count,
      nrnd_count,
      eol_count,
      active_count,
      near_eol_count,
      fresh_count,
      coverage_pct,
    },
  };
}

export interface ReconciledDashboardMetrics {
  lifecycle_distribution: Record<string, number>;
  risk_distribution: Record<string, number>;
  compliance_overview: {
    compliant: number;
    non_compliant: number;
    unknown: number;
    not_applicable: number;
  };
  verified_lifecycle_coverage: number;
  verified_lifecycle_pct: number;
  obsolete_components: number;
  high_risk_components: number;
  compliance_issues: number;
  unverified_compliance_count: number;
  session_transient_unique_count: number;
  effective_verified_real_unique: number;
  effective_historical_nexar_unique: number;
  effective_fresh_unique: number;
  overlapped_historical_unique: number;
}

export function reconcileDashboardMetrics(
  baseSummary: {
    total_bom_items?: number;
    verified_lifecycle_coverage?: number;
    verified_lifecycle_pct?: number;
    obsolete_components: number;
    high_risk_components: number;
    compliance_issues: number;
    unverified_compliance_count?: number;
  },
  baseLifecycleDist: Record<string, number>,
  baseRiskDist: Record<string, number>,
  baseCompliance: { compliant: number; non_compliant: number; unknown: number; not_applicable?: number },
  provenance:
    | {
        verified_real_records?: number;
        verified_nexar_records?: number;
        verified_digikey_records?: number;
        freshness_summary?: { fresh: number; stale: number; historical?: number; expired: number; unknown: number };
      }
    | undefined,
  syncItems: SessionSyncItem[] | undefined,
  resolveTransient: (row: SessionSyncItem) => TransientProductEvaluation | null,
  allTransientList: TransientProductEvaluation[]
): ReconciledDashboardMetrics {
  const usableAll = allTransientList.filter((ev) => isUsableTransientEvaluation(ev));
  const uniqueTransientKeys = new Set(
    usableAll.map((ev) => (ev.manufacturer_part_number || ev.part_number || '').trim().toUpperCase()).filter(Boolean)
  );

  if (!syncItems || syncItems.length === 0) {
    const dbDigikey = provenance?.verified_digikey_records ?? 0;
    const dbNexar = provenance?.verified_nexar_records ?? 0;
    const baseFresh = provenance?.freshness_summary?.fresh ?? 0;
    return {
      lifecycle_distribution: { ...baseLifecycleDist },
      risk_distribution: { ...baseRiskDist },
      compliance_overview: {
        compliant: baseCompliance.compliant,
        non_compliant: baseCompliance.non_compliant,
        unknown: baseCompliance.unknown,
        not_applicable: baseCompliance.not_applicable ?? 0,
      },
      verified_lifecycle_coverage: baseSummary.verified_lifecycle_coverage ?? 0,
      verified_lifecycle_pct: baseSummary.verified_lifecycle_pct ?? 0,
      obsolete_components: baseSummary.obsolete_components ?? 0,
      high_risk_components: baseSummary.high_risk_components ?? 0,
      compliance_issues: baseSummary.compliance_issues ?? 0,
      unverified_compliance_count: baseSummary.unverified_compliance_count ?? baseCompliance.unknown,
      session_transient_unique_count: uniqueTransientKeys.size,
      effective_verified_real_unique: dbDigikey + dbNexar + uniqueTransientKeys.size,
      effective_historical_nexar_unique: dbNexar,
      effective_fresh_unique: baseFresh + uniqueTransientKeys.size,
      overlapped_historical_unique: 0,
    };
  }

  const lifecycle_distribution: Record<string, number> = {
    Active: 0,
    NRND: 0,
    Obsolete: 0,
    Deprecated: 0,
    Unknown: 0,
  };
  const risk_distribution: Record<string, number> = {
    Low: 0,
    Medium: 0,
    High: 0,
    Critical: 0,
  };
  const compliance_overview = {
    compliant: 0,
    non_compliant: 0,
    unknown: 0,
    not_applicable: 0,
  };

  let verified_lifecycle_coverage = 0;
  let obsolete_components = 0;
  let high_risk_components = 0;
  let compliance_issues = 0;
  const overlappedHistorical = new Set<string>();
  const matchedTransient = new Set<string>();

  for (const row of syncItems) {
    const tEv = resolveTransient(row);
    const hasLiveDk = isUsableTransientEvaluation(tEv);

    if (hasLiveDk && tEv) {
      const tKey = (tEv.manufacturer_part_number || tEv.part_number || row.part_number).trim().toUpperCase();
      if (tKey) matchedTransient.add(tKey);
      if (row.lifecycle_provider === 'nexar') {
        overlappedHistorical.add(row.part_number.trim().toUpperCase());
      }
      verified_lifecycle_coverage += 1;
      const st = (tEv.lifecycle_status || 'UNKNOWN').trim().toUpperCase();
      if (st === 'ACTIVE') lifecycle_distribution.Active += 1;
      else if (st === 'NRND') lifecycle_distribution.NRND += 1;
      else if (st === 'OBSOLETE') {
        lifecycle_distribution.Obsolete += 1;
        obsolete_components += 1;
      } else if (st === 'DEPRECATED' || st === 'EOL') lifecycle_distribution.Deprecated += 1;
      else lifecycle_distribution.Unknown += 1;
    } else {
      if (row.lifecycle_usable) {
        verified_lifecycle_coverage += 1;
      }
      const st = row.effective_lifecycle_status || 'Unknown';
      if (st in lifecycle_distribution) {
        lifecycle_distribution[st] += 1;
        if (st === 'Obsolete') obsolete_components += 1;
      } else {
        lifecycle_distribution.Unknown += 1;
      }
    }

    // Compliance
    let effRohs = (row.rohs_status || 'UNKNOWN').toUpperCase();
    if (hasLiveDk && tEv && effRohs !== 'COMPLIANT' && effRohs !== 'NON-COMPLIANT' && effRohs !== 'NOT APPLICABLE') {
      const mapped = classifyTransientRohsStatus(tEv.rohs_status);
      if (mapped) effRohs = mapped;
    }
    if (effRohs === 'NON-COMPLIANT') {
      compliance_overview.non_compliant += 1;
      compliance_issues += 1;
    } else if (effRohs === 'COMPLIANT') {
      compliance_overview.compliant += 1;
    } else if (effRohs === 'NOT APPLICABLE') {
      compliance_overview.not_applicable += 1;
    } else {
      compliance_overview.unknown += 1;
    }

    // Risk
    const trScore = hasLiveDk ? tEv?.transient_risk?.overall_risk_score : undefined;
    let rLevel = row.risk_level || 'Medium';
    let isHigh = row.high_risk;
    if (typeof trScore === 'number') {
      if (trScore >= 85.0) {
        rLevel = 'Critical';
        isHigh = true;
      } else if (trScore >= 70.0) {
        rLevel = 'High';
        isHigh = true;
      } else if (trScore >= 40.0) {
        rLevel = 'Medium';
        isHigh = false;
      } else {
        rLevel = 'Low';
        isHigh = false;
      }
    }
    risk_distribution[rLevel] = (risk_distribution[rLevel] || 0) + 1;
    if (isHigh) high_risk_components += 1;
  }

  const totalItems = syncItems.length;
  const dbDigikey = provenance?.verified_digikey_records ?? 0;
  const dbNexar = provenance?.verified_nexar_records ?? 0;
  const baseFresh = provenance?.freshness_summary?.fresh ?? 0;
  const sessionUniqueCount = Math.max(uniqueTransientKeys.size, matchedTransient.size);
  const overlapCount = overlappedHistorical.size;
  const effectiveHistoricalUnique = Math.max(0, dbNexar - overlapCount);

  return {
    lifecycle_distribution,
    risk_distribution,
    compliance_overview,
    verified_lifecycle_coverage,
    verified_lifecycle_pct: totalItems > 0 ? Math.round((verified_lifecycle_coverage / totalItems) * 1000) / 10 : 0.0,
    obsolete_components,
    high_risk_components,
    compliance_issues,
    unverified_compliance_count: compliance_overview.unknown,
    session_transient_unique_count: sessionUniqueCount,
    effective_verified_real_unique: dbDigikey + effectiveHistoricalUnique + sessionUniqueCount,
    effective_historical_nexar_unique: effectiveHistoricalUnique,
    effective_fresh_unique: baseFresh + sessionUniqueCount,
    overlapped_historical_unique: overlapCount,
  };
}
