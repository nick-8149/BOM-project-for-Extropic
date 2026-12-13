import { apiRequest } from './client';
import {
  recordTransientVerification,
  getTransientVerification,
  getAllTransientVerifications,
  clearTransientVerifications,
  setTransientLineEvaluation,
} from '../utils/transientStore';

export interface IdentityResolutionSummary {
  total_rows: number;
  total_mpns: number;
  total_ipns: number;
  total_custom?: number;
  resolved: number;
  requires_mpn_mapping: number;
  ambiguous: number;
  missing_data: number;
  requires_manufacturer_review: number;
}

export interface ManufacturerCandidate {
  raw: string;
  canonical: string | null;
  status: 'CONFIRMED_ALIAS' | 'POSSIBLE_ALIAS' | 'DISTINCT';
  ambiguity_reason?: string | null;
  candidate_mapping_id?: string | null;
  candidate_mpn?: string | null;
  verification_status?: string | null;
  match_classification?: string | null;
  verification_evidence?: string | null;
  decision_action?: string | null;
  eligible_for_provider_check?: boolean;
}

export interface VerifiedManufacturerIdentity {
  mapping_id?: string | null;
  canonical_manufacturer: string;
  raw_manufacturer?: string | null;
  manufacturer_part_number: string;
  verification_status: string;
  verification_evidence?: string | null;
  mapping_source: string;
}

export interface ManufacturerVerifyRequest {
  raw_manufacturer: string;
  canonical_manufacturer?: string | null;
  proposed_mpn?: string | null;
}

export interface ManufacturerProviderCandidateItem {
  candidate_mpn: string | null;
  candidate_manufacturer: string | null;
  canonical_manufacturer: string | null;
  match_classification: string;
  match_reason: string;
  digikey_product_number: string | null;
  product_description: string | null;
  lifecycle_status: string | null;
  rohs_status: string | null;
  requires_alias_review: boolean;
}

export interface ManufacturerVerifyResponse {
  bom_item_id: string;
  original_part_number: string;
  selected_manufacturer: string;
  canonical_manufacturer: string;
  queried_mpn: string;
  verification_outcome: string;
  auto_approved: boolean;
  persisted_to_database: boolean;
  existing_mapping_status: string | null;
  is_clue_discovery?: boolean;
  clue_classification?: string | null;
  clue_search_note?: string | null;
  reason: string;
  candidates: ManufacturerProviderCandidateItem[];
}

export interface ManufacturerDecisionRequest {
  raw_manufacturer: string;
  canonical_manufacturer?: string | null;
  manufacturer_part_number?: string | null;
  action: 'ACCEPT' | 'REJECT' | 'UNRESOLVED' | 'REQUEST_COMPANY_DOCS';
  verification_evidence?: string | null;
  match_classification?: string | null;
  save_as_draft?: boolean;
}

export interface ManufacturerDecisionResponse {
  mapping_id: string;
  internal_part_number: string;
  canonical_manufacturer: string;
  manufacturer_part_number: string;
  verification_status: string;
  decision_action: string;
  verification_evidence: string | null;
  persisted_table: string;
  message: string;
}

export interface IdentityResolutionRecord {
  id: string;
  internal_part_number: string | null;
  manufacturer_raw: string | null;
  manufacturers: ManufacturerCandidate[];
  distributors?: string[];
  part_classification: 'IPN' | 'MPN' | 'CUSTOM' | 'UNKNOWN';
  manufacturer_part_number: string | null;
  resolution_status:
    | 'RESOLVED'
    | 'REQUIRES_MPN_MAPPING'
    | 'AMBIGUOUS'
    | 'MISSING_DATA'
    | 'REQUIRES_MANUFACTURER_REVIEW';
  verification_status: 'DRAFT' | 'VERIFIED' | 'REJECTED' | null;
  mapping_id: string | null;
  proposed_mpn?: string | null;
  mapping_notes?: string | null;
  mapping_source?: string | null;
  description?: string | null;
  suggested_mpn_clue?: string | null;
  clue_raw?: string | null;
  clue_classification?: string | null;
  clue_extraction_reason?: string | null;
  clue_requires_suffix_review?: boolean;
  clue_evidence_requirements?: string[];
  canonical_manufacturer?: string | null;
  bom_id?: string | null;
  bom_name?: string | null;
  verified_manufacturer_count?: number;
  verified_identities?: VerifiedManufacturerIdentity[];
  lifecycle_lookup_allowed: boolean;
  lifecycle_block_reason: string | null;
}

export interface IdentityResolutionListResponse {
  items: IdentityResolutionRecord[];
  total: number;
  page: number;
  page_size: number;
  has_next: boolean;
}

export interface DraftMappingPayload {
  internal_part_number: string;
  manufacturer_part_number: string;
  manufacturer_id?: string;
  manufacturer_name?: string;
  mapping_source: string;
  notes?: string;
}

export async function fetchIdentitySummary(token: string, bomId?: string): Promise<IdentityResolutionSummary> {
  const qs = bomId ? `?bom_id=${encodeURIComponent(bomId)}` : '';
  return apiRequest<IdentityResolutionSummary>(`/api/v1/identity-resolution/summary${qs}`, {
    token,
  });
}

export async function fetchIdentityRecords(
  token: string,
  params: Record<string, string | number | boolean | null | undefined>
): Promise<IdentityResolutionListResponse> {
  const searchParams = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      searchParams.append(key, String(value));
    }
  }
  return apiRequest<IdentityResolutionListResponse>(
    `/api/v1/identity-resolution/records?${searchParams.toString()}`,
    {
      token,
    }
  );
}

export async function createDraftMapping(token: string, payload: DraftMappingPayload) {
  return apiRequest('/api/v1/part-mappings/', {
    method: 'POST',
    body: payload,
    token,
  });
}

export async function updateDraftMapping(
  token: string,
  mappingId: string,
  payload: Partial<DraftMappingPayload>
) {
  return apiRequest(`/api/v1/part-mappings/${mappingId}`, {
    method: 'PUT',
    body: payload,
    token,
  });
}

export async function verifyMapping(token: string, mappingId: string) {
  return apiRequest(`/api/v1/part-mappings/${mappingId}/verify`, {
    method: 'POST',
    body: { verification_status: 'VERIFIED' },
    token,
  });
}

export async function rejectMapping(token: string, mappingId: string) {
  return apiRequest(`/api/v1/part-mappings/${mappingId}/verify`, {
    method: 'POST',
    body: { verification_status: 'REJECTED' },
    token,
  });
}

// ─── Lifecycle API & Telemetry Contracts ─────────────────────────

export interface ProviderRequestMetrics {
  auth_requests: number;
  product_requests: number;
  keyword_search_requests: number;
  product_details_requests: number;
  pcn_requests?: number;
  attempted_requests?: number;
  blocked_requests?: number;
  transmitted_requests?: number;
  retries_attempted: number;
  rate_limit_hits: number;
  auth_failures: number;
}

export interface ProviderChangeNotification {
  notification_id: string | null;
  notification_type: string;
  raw_notification_type: string | null;
  manufacturer: string | null;
  affected_mpn: string | null;
  digikey_part_number: string | null;
  publication_date: string | null;
  effective_date: string | null;
  last_time_buy_date: string | null;
  last_shipment_date: string | null;
  description: string | null;
  notification_url: string | null;
  source_provider: string;
  retrieved_at: string;
  verification_status: string;
}

export interface PcnLookupResult {
  status: string;
  message: string;
  notifications: ProviderChangeNotification[];
  subscription_confirmed: boolean;
  source_provider: string;
  retrieved_at: string | null;
}

export interface ProviderRateLimitState {
  daily_limit: number | null;
  daily_remaining: number | null;
  burst_limit: number | null;
  burst_remaining: number | null;
  retry_after_seconds: number | null;
  daily_quota_exhausted: boolean;
  last_updated_at: string | null;
}

export interface OutboundGuardCounts {
  attempted: number;
  blocked: number;
  transmitted: number;
}

export interface ProviderTelemetry {
  counter_scope: string;
  metrics: ProviderRequestMetrics | null;
  rate_limit: ProviderRateLimitState | null;
  outbound_guard?: Record<string, OutboundGuardCounts>;
}

export interface LifecycleDataResponse {
  lifecycle_status: string | null;
  product_status: string | null;
  is_obsolete: boolean | null;
  is_discontinued: boolean | null;
  end_of_life_date: string | null;
  last_time_buy_date?: string | null;
  last_ship_date?: string | null;
  eol_announcement_date?: string | null;
  discontinuation_date?: string | null;
  eol_evidence_available?: boolean;
  lifecycle_conflict_detected?: boolean;
  availability_status: string | null;
  match_type?: string | null;
  stock_quantity?: number | null;
  unit_price?: number | null;
  currency?: string | null;
  datasheet_url?: string | null;
  product_url?: string | null;
  rohs_status?: string | null;
}

export type FreshnessStatus = 'FRESH' | 'STALE' | 'EXPIRED' | 'HISTORICAL' | 'UNKNOWN';
export type StockAvailabilityStatus = 'IN_STOCK' | 'OUT_OF_STOCK' | 'INSUFFICIENT_STOCK' | 'UNKNOWN';

export interface CachePolicySummary {
  persistent_storage_confirmed: boolean;
  retention_compliance_status: string;
  indefinite_caching_enabled: boolean;
  fresh_hours: number;
  max_retention_hours: number;
  configured_ttl_days: number | null;
  historical_nexar_preserved: boolean;
  historical_nexar_stale_days: number | null;
  requires_portal_agreement_review: boolean;
}

export interface FreshnessSummary {
  fresh: number;
  stale: number;
  historical?: number;
  expired: number;
  unknown: number;
}

export interface LifecycleLookupResponse {
  internal_part_number: string;
  manufacturer: string | null;
  manufacturer_part_number: string | null;
  lookup_status: 'NOT_REQUESTED' | 'PENDING' | 'SUCCESS' | 'BLOCKED' | 'FAILED' | 'NOT_AVAILABLE';
  lifecycle: LifecycleDataResponse | null;
  reason: string | null;
  source: string | null;
  active_provider?: string | null;
  retrieved_at: string | null;
  match_type?: string | null;
  verification_status?: string | null;
  freshness_status?: FreshnessStatus;
  freshness_reason?: string | null;
  refresh_required?: boolean;
  retention_expired?: boolean;
  retention_policy?: string | null;
  age_hours?: number | null;
  is_cached?: boolean;
  is_live_data?: boolean;
  data_unavailable?: boolean;
}

export interface BatchLifecycleSummary {
  total_items: number;
  unique_parts: number;
  total_unique_parts?: number;
  database_hits: number;
  blocked_identities: number;
  mock_results: number;
  actual_provider_requests?: number;
  actual_nexar_requests: number;
  actual_digikey_requests?: number;
  failed_requests: number;
  not_available?: number;
  risk_assessments_refreshed?: number;
  digikey_writes_blocked?: number;
}

export interface BatchLifecycleDetail {
  part_number: string;
  manufacturer: string;
  lookup_status: string;
  execution_type: string;
  source?: string | null;
  reason: string | null;
  error_category?: string | null;
  freshness_status?: FreshnessStatus | string;
  is_cached?: boolean;
  refresh_required?: boolean;
  retrieved_at?: string | null;
  stale_evidence_preserved?: boolean;
}

export interface BatchTransientLifecycleEntry {
  source: string;
  manufacturer?: string | null;
  manufacturer_part_number?: string | null;
  match_type?: string | null;
  lifecycle_status: string | null;
  product_status?: string | null;
  availability_status?: string | null;
  is_obsolete?: boolean | null;
  is_discontinued?: boolean | null;
  eol_date?: string | null;
  last_time_buy_date?: string | null;
  last_ship_date?: string | null;
  eol_announcement_date?: string | null;
  discontinuation_date?: string | null;
  eol_evidence_available?: boolean;
  rohs_status?: string | null;
  datasheet_url?: string | null;
  product_url?: string | null;
  retrieved_at?: string | null;
  is_cached?: boolean;
  freshness_status?: string | null;
  bom_line_ids?: string[];
}

export interface BatchLifecycleResponse {
  status: string;
  bom_id: string;
  provider: string;
  storage_mode?: string;
  persisted_to_database?: boolean;
  chunk_start?: number;
  chunk_end?: number;
  limit?: number | null;
  total_unique_parts?: number;
  has_more?: boolean;
  next_offset?: number | null;
  summary: BatchLifecycleSummary;
  provider_telemetry?: ProviderTelemetry;
  transient_risk_assessments?: Record<string, TransientRiskBreakdown>;
  transient_lifecycles?: Record<string, BatchTransientLifecycleEntry>;
  details: BatchLifecycleDetail[];
}

export interface LifecycleProviderInfo {
  active_provider: string;
  provider_display_name?: string;
  is_live_provider_active?: boolean;
  provider_configured?: boolean;
  trusted_providers?: string[];
  historical_trusted_providers?: string[];
  available_providers: string[];
  counter_scope?: string;
  metrics?: ProviderRequestMetrics | null;
  rate_limit?: ProviderRateLimitState | null;
  outbound_guard?: Record<string, OutboundGuardCounts>;
  pcn_subscription_confirmed?: boolean;
  block_external_apis?: boolean;
  cache_policy?: CachePolicySummary;
  is_nexar_active: boolean;
  nexar_configured: boolean;
  is_digikey_active?: boolean;
  digikey_configured?: boolean;
}

export interface DashboardProvenance {
  verified_real_records?: number;
  verified_nexar_records: number;
  verified_digikey_records?: number;
  failed_lookup_records?: number;
  blocked_lookup_records?: number;
  demo_catalog_records?: number;
  active_provider: string;
  provider_display_name?: string;
  is_live_provider_active?: boolean;
  is_nexar_active: boolean;
  is_digikey_active?: boolean;
  counter_scope?: string;
  provider_metrics?: ProviderRequestMetrics | null;
  rate_limit?: ProviderRateLimitState | null;
  freshness_summary?: FreshnessSummary;
  cache_policy?: CachePolicySummary;
}

export async function fetchLifecycleForPart(
  token: string,
  internalPartNumber: string
): Promise<LifecycleLookupResponse> {
  return apiRequest<LifecycleLookupResponse>(
    `/api/v1/lifecycle/${encodeURIComponent(internalPartNumber)}`,
    {
      token,
    }
  );
}

export interface PricingTierOut {
  break_quantity: number;
  unit_price: string;
  total_price: string | null;
  currency: string;
}

export interface PackagingVariationSummary {
  digikey_product_number: string | null;
  package_type: string | null;
  available_stock: number | null;
  minimum_order_quantity: number | null;
  order_increment: number | null;
  standard_package: number | null;
  digireel_fee: string | null;
  pricing_tiers: PricingTierOut[];
}

export interface DigiKeyParameterOut {
  parameter_id?: number | null;
  parameter_text: string | null;
  parameter_type?: string | null;
  value_id?: string | null;
  value_text: string | null;
}

export interface TransientRiskBreakdown {
  bom_item_id: string;
  overall_risk_score: number;
  risk_level: string;
  lifecycle_risk: number;
  eol_risk: number;
  supplier_risk: number;
  compliance_risk: number;
  match_confidence_risk: number;
  notes: string;
  risk_basis: string;
  is_historical_evidence: boolean;
  evidence_provider?: string | null;
  evidence_retrieved_at?: string | null;
  persisted_to_database: boolean;
}

export interface TransientProductEvaluation {
  group_key: string;
  part_number: string;
  manufacturer: string | null;
  canonical_manufacturer?: string | null;
  manufacturer_part_number: string | null;
  digikey_product_number: string | null;
  product_description: string | null;
  detailed_description: string | null;
  bom_line_ids: string[];
  line_count: number;
  required_quantity: number;
  purchase_quantity: number;
  excess_quantity: number;
  quantity_missing?: boolean;
  minimum_order_quantity: number | null;
  order_increment: number | null;
  minimum_order_adjusted: boolean;
  selected_package_type: string | null;
  digireel_fee: string | null;
  available_stock: number | null;
  stock_scope: string;
  stock_status: StockAvailabilityStatus;
  shortage_quantity: number;
  inventory_shared_across_variations?: boolean;
  packaging_stock_note?: string | null;
  unit_price: string | null;
  extended_line_cost: string | null;
  applied_break_quantity: number | null;
  currency: string | null;
  priced: boolean;
  lifecycle_status: string | null;
  raw_product_status: string | null;
  raw_product_status_id?: number | null;
  end_of_life_flag?: boolean | null;
  is_obsolete: boolean | null;
  is_discontinued: boolean | null;
  ncnr?: boolean | null;
  backorder_not_allowed?: boolean | null;
  lifecycle_conflict_detected?: boolean;
  eol_date?: string | null;
  last_time_buy_date?: string | null;
  last_ship_date?: string | null;
  eol_announcement_date?: string | null;
  discontinuation_date?: string | null;
  eol_evidence_available?: boolean;
  pcn_summary?: PcnLookupResult | null;
  rohs_status: string | null;
  moisture_sensitivity_level: string | null;
  export_control_class_number: string | null;
  htsus_code: string | null;
  datasheet_url: string | null;
  product_url: string | null;
  parameters: DigiKeyParameterOut[];
  variations: PackagingVariationSummary[];
  source: string;
  execution_type: string;
  response_source_endpoint: string | null;
  is_guaranteed_realtime_inventory: boolean;
  inventory_freshness_note: string | null;
  retrieved_at: string | null;
  reason: string | null;
  transient_risk: TransientRiskBreakdown | null;
}

export interface TransientBOMProductReport {
  bom_id: string;
  bom_name: string;
  provider: string;
  storage_mode: string;
  persisted_to_database: boolean;
  persisted_to_browser_storage: boolean;
  estimate_completeness: 'COMPLETE' | 'PARTIAL' | 'UNAVAILABLE';
  currency: string | null;
  mixed_currency_conflict: boolean;
  total_estimated_cost: string | null;
  total_line_items: number;
  unique_components: number;
  priced_components: number;
  unpriced_components: number;
  in_stock_components: number;
  out_of_stock_components: number;
  stock_shortage_components: number;
  unknown_availability_components: number;
  moq_adjusted_components: number;
  blocked_identities: number;
  failed_requests: number;
  actual_digikey_requests: number;
  historical_nexar_preserved_count: number;
  missing_quantity_components?: number;
  total_required_quantity: number;
  total_purchase_quantity: number;
  total_excess_quantity: number;
  pricing_disclaimer: string;
  provider_telemetry?: ProviderTelemetry | null;
  items: TransientProductEvaluation[];
}

function _recordBatchTransientLifecycles(res: BatchLifecycleResponse): void {
  const entries = Object.entries(res.transient_lifecycles || {});
  for (const [ipn, tl] of entries) {
    if (!tl || !tl.lifecycle_status) continue;
    const src = (tl.source || '').trim().toLowerCase();
    if (src !== 'digikey') continue;
    const lineIds = tl.bom_line_ids || [];
    const ev: TransientProductEvaluation = {
      group_key: `BATCH::${tl.manufacturer || ''}::${tl.manufacturer_part_number || ipn}`,
      part_number: ipn,
      manufacturer: tl.manufacturer || null,
      canonical_manufacturer: tl.manufacturer || null,
      manufacturer_part_number: tl.manufacturer_part_number || ipn,
      digikey_product_number: null,
      product_description: null,
      detailed_description: null,
      bom_line_ids: lineIds,
      line_count: lineIds.length || 1,
      required_quantity: 0,
      purchase_quantity: 0,
      excess_quantity: 0,
      minimum_order_quantity: null,
      order_increment: null,
      minimum_order_adjusted: false,
      selected_package_type: null,
      digireel_fee: null,
      available_stock: null,
      stock_scope: 'UNKNOWN',
      stock_status: 'UNKNOWN',
      shortage_quantity: 0,
      unit_price: null,
      extended_line_cost: null,
      applied_break_quantity: null,
      currency: null,
      priced: false,
      lifecycle_status: tl.lifecycle_status,
      raw_product_status: tl.product_status || null,
      is_obsolete: tl.is_obsolete ?? null,
      is_discontinued: tl.is_discontinued ?? null,
      eol_date: tl.eol_date || null,
      last_time_buy_date: tl.last_time_buy_date || null,
      last_ship_date: tl.last_ship_date || null,
      eol_announcement_date: tl.eol_announcement_date || null,
      discontinuation_date: tl.discontinuation_date || null,
      eol_evidence_available: Boolean(tl.eol_evidence_available),
      rohs_status: tl.rohs_status || null,
      moisture_sensitivity_level: null,
      export_control_class_number: null,
      htsus_code: null,
      datasheet_url: tl.datasheet_url || null,
      product_url: tl.product_url || null,
      parameters: [],
      variations: [],
      source: tl.source,
      execution_type: tl.is_cached ? 'DATABASE_HIT' : 'ACTUAL_DIGIKEY_REQUEST',
      response_source_endpoint: 'keyword_search',
      is_guaranteed_realtime_inventory: false,
      inventory_freshness_note: null,
      retrieved_at: tl.retrieved_at || null,
      reason: null,
      transient_risk: null,
    };
    recordTransientVerification(ev);
    for (const lid of lineIds) {
      if (lid) setTransientLineEvaluation(lid, ev);
    }
  }
}

export async function triggerBatchLifecycle(
  token: string,
  bomId: string,
  forceRefresh = false,
  options?: { offset?: number; limit?: number; refreshRisk?: boolean }
): Promise<BatchLifecycleResponse> {
  const params = new URLSearchParams();
  if (forceRefresh) params.set('force_refresh', 'true');
  if (options?.offset !== undefined) params.set('offset', String(options.offset));
  if (options?.limit !== undefined) params.set('limit', String(options.limit));
  if (options?.refreshRisk !== undefined) params.set('refresh_risk', String(options.refreshRisk));
  const qs = params.toString() ? `?${params.toString()}` : '';
  const res = await apiRequest<BatchLifecycleResponse>(`/api/v1/lifecycle/batch/${bomId}${qs}`, {
    method: 'POST',
    token,
  });
  _recordBatchTransientLifecycles(res);
  return res;
}

export async function triggerBatchLifecycleIncremental(
  token: string,
  bomId: string,
  options?: {
    forceRefresh?: boolean;
    batchSize?: number;
    refreshToken?: (currentToken: string) => Promise<string | null>;
    onChunk?: (
      accumulated: BatchLifecycleResponse,
      progress: { processedUnique: number; totalUnique: number; chunkIndex: number }
    ) => void;
  }
): Promise<{ result: BatchLifecycleResponse; activeToken: string }> {
  const batchSize = Math.max(1, options?.batchSize ?? 50);
  const forceRefresh = Boolean(options?.forceRefresh);
  let activeToken = token;
  let offset = 0;
  let chunkIndex = 0;
  let accumulated: BatchLifecycleResponse | null = null;

  while (true) {
    if (options?.refreshToken && (chunkIndex === 0 || chunkIndex % 4 === 0)) {
      try {
        const refreshed = await options.refreshToken(activeToken);
        if (refreshed) activeToken = refreshed;
      } catch {
        // If already unauthorized (401), apiRequest inside refreshToken notifies logout cleanly
        break;
      }
    }

    const chunk = await triggerBatchLifecycle(activeToken, bomId, forceRefresh, {
      offset,
      limit: batchSize,
    });

    if (!accumulated) {
      const next: BatchLifecycleResponse = {
        ...chunk,
        summary: { ...chunk.summary },
        transient_lifecycles: { ...(chunk.transient_lifecycles ?? {}) },
        transient_risk_assessments: { ...(chunk.transient_risk_assessments ?? {}) },
        details: [...(chunk.details ?? [])],
      };
      accumulated = next;
    } else {
      const prev: BatchLifecycleResponse = accumulated;
      const next: BatchLifecycleResponse = {
        ...prev,
        provider_telemetry: chunk.provider_telemetry ?? prev.provider_telemetry,
        chunk_end: chunk.chunk_end,
        has_more: chunk.has_more,
        next_offset: chunk.next_offset,
        summary: {
          ...prev.summary,
          total_items: chunk.summary.total_items,
          unique_parts: prev.summary.unique_parts + chunk.summary.unique_parts,
          total_unique_parts: chunk.total_unique_parts ?? chunk.summary.total_unique_parts,
          database_hits: prev.summary.database_hits + chunk.summary.database_hits,
          blocked_identities: prev.summary.blocked_identities + chunk.summary.blocked_identities,
          mock_results: prev.summary.mock_results + chunk.summary.mock_results,
          actual_provider_requests:
            (prev.summary.actual_provider_requests ?? 0) +
            (chunk.summary.actual_provider_requests ?? 0),
          actual_nexar_requests:
            prev.summary.actual_nexar_requests + chunk.summary.actual_nexar_requests,
          actual_digikey_requests:
            (prev.summary.actual_digikey_requests ?? 0) +
            (chunk.summary.actual_digikey_requests ?? 0),
          failed_requests: prev.summary.failed_requests + chunk.summary.failed_requests,
          not_available: (prev.summary.not_available ?? 0) + (chunk.summary.not_available ?? 0),
          risk_assessments_refreshed: Math.max(
            prev.summary.risk_assessments_refreshed ?? 0,
            chunk.summary.risk_assessments_refreshed ?? 0
          ),
          digikey_writes_blocked:
            (prev.summary.digikey_writes_blocked ?? 0) +
            (chunk.summary.digikey_writes_blocked ?? 0),
        },
        transient_lifecycles: {
          ...(prev.transient_lifecycles ?? {}),
          ...(chunk.transient_lifecycles ?? {}),
        },
        transient_risk_assessments: {
          ...(prev.transient_risk_assessments ?? {}),
          ...(chunk.transient_risk_assessments ?? {}),
        },
        details: [...prev.details, ...(chunk.details ?? [])],
      };
      accumulated = next;
    }

    const latest = accumulated;
    const totalUnique = chunk.total_unique_parts ?? latest.summary.total_unique_parts ?? latest.summary.unique_parts;
    const processedUnique = chunk.chunk_end ?? latest.summary.unique_parts;
    options?.onChunk?.(latest, { processedUnique, totalUnique, chunkIndex });

    if (!chunk.has_more || chunk.next_offset === null || chunk.next_offset === undefined) {
      break;
    }
    offset = chunk.next_offset;
    chunkIndex += 1;
  }

  return {
    result: accumulated!,
    activeToken,
  };
}

// RAM-only session store for transient DigiKey results (zero localStorage/sessionStorage/DB writes).
// Automatically cleared on logout / auth-unauthorized.
export {
  recordTransientVerification,
  getTransientVerification,
  getAllTransientVerifications,
  clearTransientVerifications,
};

export async function verifyManufacturerCandidate(
  token: string,
  bomItemId: string,
  payload: ManufacturerVerifyRequest
): Promise<ManufacturerVerifyResponse> {
  return apiRequest<ManufacturerVerifyResponse>(
    `/api/v1/identity-resolution/records/${encodeURIComponent(bomItemId)}/verify-manufacturer`,
    {
      method: 'POST',
      body: payload,
      token,
    }
  );
}

export async function submitManufacturerDecision(
  token: string,
  bomItemId: string,
  payload: ManufacturerDecisionRequest
): Promise<ManufacturerDecisionResponse> {
  return apiRequest<ManufacturerDecisionResponse>(
    `/api/v1/identity-resolution/records/${encodeURIComponent(bomItemId)}/manufacturer-decision`,
    {
      method: 'POST',
      body: payload,
      token,
    }
  );
}

export async function fetchBomProductInfo(
  token: string,
  bomId: string,
  options?: { force_refresh?: boolean; max_components?: number; preferred_variations?: Record<string, string> }
): Promise<TransientBOMProductReport> {
  const report = await apiRequest<TransientBOMProductReport>(`/api/v1/product-info/bom/${bomId}`, {
    method: 'POST',
    body: {
      force_refresh: Boolean(options?.force_refresh),
      max_components: options?.max_components ?? 25,
      preferred_variations: options?.preferred_variations ?? {},
    },
    token,
  });
  for (const ev of report.items || []) {
    recordTransientVerification(ev);
  }
  return report;
}

export async function fetchSinglePartProductDetails(
  token: string,
  payload: {
    part_number: string;
    manufacturer: string;
    product_number?: string;
    required_quantity?: number | null;
    quantity_missing?: boolean;
    bom_item_id?: string | null;
    preferred_variation?: string;
    use_product_details_endpoint?: boolean;
    include_pcn?: boolean;
  }
): Promise<TransientProductEvaluation> {
  const ev = await apiRequest<TransientProductEvaluation>('/api/v1/product-info/part/details', {
    method: 'POST',
    body: payload,
    token,
  });
  recordTransientVerification(ev);
  if (payload.bom_item_id) {
    setTransientLineEvaluation(payload.bom_item_id, ev);
  }
  return ev;
}

export async function getLifecycleProviderInfo(token: string): Promise<LifecycleProviderInfo> {
  return apiRequest<LifecycleProviderInfo>('/api/v1/lifecycle/provider/info', {
    token,
  });
}

// --- Phase 9 Verified AI Replacement & Deterministic Compatibility Types ---

export type CandidateIdentityStatus =
  | 'AI_GENERATED_UNVERIFIED'
  | 'IDENTITY_VERIFIED'
  | 'VERIFICATION_FAILED'
  | 'VERIFICATION_UNAVAILABLE';

export type CompatibilityClassification =
  | 'VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS'
  | 'POTENTIALLY_COMPATIBLE'
  | 'INCOMPATIBLE'
  | 'INSUFFICIENT_INFORMATION'
  | 'UNVERIFIED_CANDIDATE';

export interface ParameterComparisonOut {
  parameter_key: string;
  display_name: string;
  critical: boolean;
  rule_type: string;
  status: 'MATCH' | 'PARTIAL_MATCH' | 'INCOMPATIBLE' | 'UNKNOWN';
  original_value: string | null;
  candidate_value: string | null;
  original_normalized: string | null;
  candidate_normalized: string | null;
  explanation: string;
}

export interface CandidateLifecycleOut {
  lifecycle_status: string;
  raw_product_status: string | null;
  raw_product_status_id: number | null;
  end_of_life_flag: boolean | null;
  is_obsolete: boolean | null;
  is_discontinued: boolean | null;
  ncnr: boolean | null;
  backorder_not_allowed: boolean | null;
  lifecycle_conflict_detected: boolean;
  last_time_buy_date: string | null;
  end_of_life_date: string | null;
  last_ship_date: string | null;
  eol_evidence_available: boolean;
  pcn_status: string | null;
  pcn_message: string | null;
  is_obsolete_or_eol: boolean;
}

export interface CandidateProcurementOut {
  digikey_product_number: string | null;
  stock_status: string;
  available_stock: number | null;
  required_quantity: number;
  purchase_quantity: number;
  minimum_order_quantity: number | null;
  order_increment: number | null;
  selected_package_type: string | null;
  unit_price: string | null;
  extended_line_cost: string | null;
  currency: string | null;
  priced: boolean;
  rohs_status: string | null;
  datasheet_url: string | null;
  product_url: string | null;
  source_endpoint: string | null;
  inventory_freshness_note: string | null;
  retrieved_at: string | null;
}

export interface VerifiedReplacementCandidateOut {
  candidate_key: string;
  suggested_mpn: string;
  suggested_manufacturer: string | null;
  verified_mpn: string | null;
  verified_manufacturer: string | null;
  product_description: string | null;
  package_type: string | null;
  category: string;
  identity_status: CandidateIdentityStatus;
  match_classification: string | null;
  identity_message: string;
  source_provider: string | null;
  compatibility_classification: CompatibilityClassification;
  technical_compatibility_score: number | null;
  evidence_completeness_pct: number;
  matched_critical_count: number;
  total_critical_count: number;
  matched_optional_count: number;
  total_optional_count: number;
  is_drop_in_claim_blocked: boolean;
  ai_explanation: string;
  ai_advantages: string[];
  ai_differences: string[];
  critical_mismatches: string[];
  missing_critical_specs: string[];
  non_critical_differences: string[];
  engineering_checks_required: string[];
  limitations: string[];
  parameter_comparisons: ParameterComparisonOut[];
  lifecycle: CandidateLifecycleOut;
  procurement: CandidateProcurementOut;
  rank: number;
  rank_tier: number;
  rank_reason: string;
  recommended_for_review: boolean;
}

export interface OriginalPartVerifiedSummaryOut {
  part_id: string;
  part_number: string;
  manufacturer: string | null;
  description: string | null;
  category: string;
  package_type: string | null;
  lifecycle_status: string | null;
  rohs_status: string | null;
  extracted_specs: Record<string, string | null>;
  missing_critical_specs: string[];
  original_digikey_verified: boolean;
}

export interface VerifyReplaceResponse {
  original_part: OriginalPartVerifiedSummaryOut;
  storage_mode: string;
  persisted_to_database: boolean;
  persisted_to_browser_storage: boolean;
  digikey_data_sent_to_gemini: boolean;
  ai_provider_status: string;
  ai_summary: string;
  ai_warnings: string[];
  top_candidate_mpn: string | null;
  candidates: VerifiedReplacementCandidateOut[];
  attribution_notice: string;
  limitations_notice: string;
}

export interface HumanReplacementReviewPayload {
  original_part_id: string;
  candidate_mpn: string;
  candidate_manufacturer?: string | null;
  decision: 'approved' | 'rejected' | 'needs_testing';
  acknowledged_limitations: boolean;
  comments: string;
  identity_status: CandidateIdentityStatus;
  compatibility_classification: CompatibilityClassification;
  limitations_summary: string[];
  candidate_record_id?: string | null;
}

export interface HumanReplacementReviewResponse {
  audit_log_id: string;
  original_part_id: string;
  candidate_mpn: string;
  candidate_manufacturer: string | null;
  decision: string;
  action_taken: string;
  acknowledged_limitations: boolean;
  bom_auto_modified: boolean;
  digikey_specs_persisted: boolean;
  reviewed_by: string | null;
  review_timestamp: string;
  comments: string | null;
}

export async function runVerifiedAIReplacement(
  token: string,
  partId: string,
  payload: {
    replacement_goal: string;
    required_quantity?: number;
    max_candidates?: number;
    include_pcn?: boolean;
    explicit_specs?: Record<string, string>;
  }
): Promise<VerifyReplaceResponse> {
  return apiRequest<VerifyReplaceResponse>(`/api/v1/replacements/ai-verify-replace/${partId}`, {
    method: 'POST',
    body: {
      replacement_goal: payload.replacement_goal,
      required_quantity: payload.required_quantity ?? 1,
      max_candidates: payload.max_candidates ?? 5,
      include_pcn: Boolean(payload.include_pcn),
      explicit_specs: payload.explicit_specs ?? {},
    },
    token,
  });
}

export async function submitHumanReplacementReview(
  token: string,
  payload: HumanReplacementReviewPayload
): Promise<HumanReplacementReviewResponse> {
  return apiRequest<HumanReplacementReviewResponse>('/api/v1/replacements/human-review', {
    method: 'POST',
    body: payload,
    token,
  });
}
