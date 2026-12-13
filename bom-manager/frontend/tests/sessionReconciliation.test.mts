import test from 'node:test';
import assert from 'node:assert/strict';
import type { TransientProductEvaluation } from '../src/api/identityClient.ts';
import {
  clearTransientVerifications,
  getTransientVerification,
  recordTransientVerification,
} from '../src/utils/transientStore.ts';
import {
  reconcileDashboardMetrics,
  reconcileLifecycleRowsAndSummary,
  type LifecycleRowLike,
  type SessionSyncItem,
} from '../src/utils/sessionReconciliation.ts';

function makeTransientEval(overrides?: Partial<TransientProductEvaluation>): TransientProductEvaluation {
  return {
    group_key: 'VERIFIED::murata::BLM18AG102SN1D',
    part_number: 'BLM18AG102SN1D',
    manufacturer: 'Murata Electronics',
    manufacturer_part_number: 'BLM18AG102SN1D',
    digikey_product_number: '490-1015-1-ND',
    product_description: 'FERRITE BEAD 1 KOHM 0603',
    detailed_description: '1 kOhm @ 100 MHz',
    bom_line_ids: [],
    line_count: 1,
    required_quantity: 0,
    purchase_quantity: 0,
    excess_quantity: 0,
    quantity_missing: true,
    minimum_order_quantity: 1,
    order_increment: 1,
    minimum_order_adjusted: false,
    selected_package_type: 'Cut Tape (CT)',
    digireel_fee: null,
    available_stock: 1948870,
    stock_scope: 'variation_specific',
    stock_status: 'IN_STOCK',
    shortage_quantity: 0,
    inventory_shared_across_variations: true,
    unit_price: '12.36',
    extended_line_cost: null,
    applied_break_quantity: 1,
    currency: 'INR',
    priced: false,
    lifecycle_status: 'ACTIVE',
    raw_product_status: 'Active',
    is_obsolete: false,
    is_discontinued: false,
    rohs_status: 'ROHS3 Compliant',
    moisture_sensitivity_level: '1',
    export_control_class_number: null,
    htsus_code: null,
    datasheet_url: 'https://pim.murata.com/datasheet.pdf',
    product_url: 'https://www.digikey.in/en/products/detail/murata-electronics/BLM18AG102SN1D/584226',
    parameters: [],
    variations: [],
    source: 'digikey',
    execution_type: 'ACTUAL_DIGIKEY_REQUEST',
    response_source_endpoint: 'keyword_search',
    is_guaranteed_realtime_inventory: false,
    inventory_freshness_note: 'KeywordSearch cached up to 24h',
    retrieved_at: '2026-12-09T06:00:00Z',
    reason: null,
    transient_risk: {
      bom_item_id: 'item-1',
      overall_risk_score: 35,
      risk_level: 'Low',
      lifecycle_risk: 0,
      eol_risk: 0,
      supplier_risk: 100,
      compliance_risk: 0,
      match_confidence_risk: 100,
      notes: 'Transient live risk evaluated using DigiKey lifecycle data (not persisted).',
      risk_basis: 'TRANSIENT_DIGIKEY',
      is_historical_evidence: false,
      persisted_to_database: false,
    },
    ...overrides,
  };
}

test('Lifecycle reconciliation counts overlapping historical Nexar + transient DigiKey without double counting', () => {
  const rows: LifecycleRowLike[] = [
    {
      bom_item_id: 'item-1',
      bom_id: 'b1',
      bom_name: 'BOM1',
      serial_number: 1,
      part_number: 'BLM18AG102SN1D',
      resolved_mpn: 'BLM18AG102SN1D',
      canonical_manufacturer: 'Murata Electronics',
      description: 'Ferrite bead',
      manufacturer: 'Murata',
      quantity: null,
      matched_part_id: null,
      identity_status: 'RESOLVED',
      identity_lookup_allowed: true,
      lifecycle_status: 'ACTIVE',
      source: 'nexar',
      lookup_status: 'SUCCESS',
      verification_status: 'VERIFIED',
      freshness_status: 'HISTORICAL',
      is_historical_evidence: true,
      eol_date: null,
      years_to_eol: null,
      retrieved_at: '2026-09-24T00:00:00Z',
    },
    {
      bom_item_id: 'item-2',
      bom_id: 'b1',
      bom_name: 'BOM1',
      serial_number: 2,
      part_number: '120214406',
      resolved_mpn: null,
      canonical_manufacturer: null,
      description: 'Seal ring',
      manufacturer: 'Safran, JOINT-FR',
      quantity: null,
      matched_part_id: null,
      identity_status: 'AMBIGUOUS',
      identity_lookup_allowed: false,
      lifecycle_status: 'UNKNOWN',
      source: null,
      lookup_status: 'NOT_AVAILABLE',
      verification_status: 'UNVERIFIED',
      freshness_status: 'UNKNOWN',
      is_historical_evidence: false,
      eol_date: null,
      years_to_eol: null,
      retrieved_at: null,
    },
    {
      bom_item_id: 'item-3',
      bom_id: 'b2',
      bom_name: 'BOM2',
      serial_number: 1,
      part_number: 'LM358P',
      resolved_mpn: 'LM358P',
      canonical_manufacturer: 'Texas Instruments',
      description: 'OpAmp',
      manufacturer: 'TI',
      quantity: 5,
      matched_part_id: null,
      identity_status: 'RESOLVED',
      identity_lookup_allowed: true,
      lifecycle_status: 'UNKNOWN',
      source: null,
      lookup_status: 'NOT_AVAILABLE',
      verification_status: 'UNVERIFIED',
      freshness_status: 'UNKNOWN',
      is_historical_evidence: false,
      eol_date: null,
      years_to_eol: null,
      retrieved_at: null,
    },
  ];

  const transient = makeTransientEval();
  const { summary, rows: effRows } = reconcileLifecycleRowsAndSummary(rows, (r) =>
    r.part_number === 'BLM18AG102SN1D' ? transient : null
  );

  // Mutually exclusive reconciliation invariants
  assert.equal(summary.verified_count + summary.unknown_unverified_count, summary.total_bom_items);
  assert.equal(summary.digikey_count + summary.historical_nexar_count, summary.verified_count);
  assert.equal(
    summary.active_count + summary.nrnd_count + summary.eol_count + summary.obsolete_count + summary.verified_unknown_count,
    summary.verified_count
  );

  // Overlapping historical Nexar line transitioned to DigiKey live without double count
  assert.equal(summary.total_bom_items, 3);
  assert.equal(summary.verified_count, 1);
  assert.equal(summary.digikey_count, 1);
  assert.equal(summary.historical_nexar_count, 0);
  assert.equal(summary.fresh_count, 1);
  assert.equal(summary.unknown_unverified_count, 2);
  assert.equal(summary.blocked_identity_count, 1);
  assert.equal(effRows[0].is_historical_evidence, false);
  assert.equal(effRows[0].source, 'digikey');
});

test('Dashboard reconciliation synchronizes duplicate BOM lines, compliance, risk, and freshness without double counting', () => {
  const syncItems: SessionSyncItem[] = [
    {
      bom_item_id: 'bi-1',
      part_number: 'BLM18AG102SN1D',
      resolved_mpn: 'BLM18AG102SN1D',
      effective_lifecycle_status: 'Active',
      lifecycle_usable: true,
      lifecycle_provider: 'nexar',
      freshness_status: 'HISTORICAL',
      rohs_status: 'UNKNOWN',
      risk_level: 'Medium',
      high_risk: false,
    },
    {
      bom_item_id: 'bi-2',
      part_number: 'LM358P',
      resolved_mpn: 'LM358P',
      effective_lifecycle_status: 'Unknown',
      lifecycle_usable: false,
      lifecycle_provider: null,
      freshness_status: 'UNKNOWN',
      rohs_status: 'UNKNOWN',
      risk_level: 'Medium',
      high_risk: false,
    },
    {
      bom_item_id: 'bi-3',
      part_number: 'LM358P',
      resolved_mpn: 'LM358P',
      effective_lifecycle_status: 'Unknown',
      lifecycle_usable: false,
      lifecycle_provider: null,
      freshness_status: 'UNKNOWN',
      rohs_status: 'UNKNOWN',
      risk_level: 'Medium',
      high_risk: false,
    },
  ];

  const dkBlm = makeTransientEval();
  const dkLm = makeTransientEval({
    part_number: 'LM358P',
    manufacturer_part_number: 'LM358P',
    transient_risk: {
      bom_item_id: 'bi-2',
      overall_risk_score: 35,
      risk_level: 'Low',
      lifecycle_risk: 0,
      eol_risk: 0,
      supplier_risk: 100,
      compliance_risk: 0,
      match_confidence_risk: 100,
      notes: 'Transient live risk evaluated using DigiKey lifecycle data (not persisted).',
      risk_basis: 'TRANSIENT_DIGIKEY',
      is_historical_evidence: false,
      persisted_to_database: false,
    },
  });

  const rec = reconcileDashboardMetrics(
    {
      total_bom_items: 3,
      verified_lifecycle_coverage: 1,
      obsolete_components: 0,
      high_risk_components: 0,
      compliance_issues: 0,
      unverified_compliance_count: 3,
    },
    { Active: 1, NRND: 0, Obsolete: 0, Deprecated: 0, Unknown: 2 },
    { Low: 0, Medium: 3, High: 0, Critical: 0 },
    { compliant: 0, non_compliant: 0, unknown: 3, not_applicable: 0 },
    {
      verified_real_records: 1,
      verified_nexar_records: 1,
      verified_digikey_records: 0,
      freshness_summary: { fresh: 0, stale: 0, historical: 1, expired: 0, unknown: 0 },
    },
    syncItems,
    (row) => (row.part_number === 'BLM18AG102SN1D' ? dkBlm : row.part_number === 'LM358P' ? dkLm : null),
    [dkBlm, dkLm]
  );

  // 3 BOM lines (1 overlapped Nexar + 2 previously unknown duplicates -> 3 verified lines, 3 compliant, 3 Low risk)
  assert.equal(rec.verified_lifecycle_coverage, 3);
  assert.equal(rec.lifecycle_distribution.Active, 3);
  assert.equal(rec.compliance_overview.compliant, 3);
  assert.equal(rec.unverified_compliance_count, 0);
  assert.equal(rec.risk_distribution.Low, 3);
  assert.equal(rec.risk_distribution.Medium, 0);
  // Unique component provenance counts: 2 unique DigiKey session components, 0 remaining historical Nexar, 2 total unique verified
  assert.equal(rec.session_transient_unique_count, 2);
  assert.equal(rec.overlapped_historical_unique, 1);
  assert.equal(rec.effective_historical_nexar_unique, 0);
  assert.equal(rec.effective_verified_real_unique, 2);
  assert.equal(rec.effective_fresh_unique, 2);
});

test('Transient session RAM store isolates distinct manufacturers for the same part number', () => {
  clearTransientVerifications();
  const tiEval = makeTransientEval({
    group_key: 'PART::texasinstruments::LM2901',
    part_number: 'LM2901',
    manufacturer_part_number: 'LM2901',
    manufacturer: 'Texas Instruments',
    canonical_manufacturer: 'Texas Instruments',
    bom_line_ids: ['line-ti'],
    lifecycle_status: 'ACTIVE',
    rohs_status: 'ROHS3 Compliant',
    available_stock: 5000,
    unit_price: '22.00',
  });
  const fcEval = makeTransientEval({
    group_key: 'PART::fairchild::LM2901',
    part_number: 'LM2901',
    manufacturer_part_number: 'LM2901',
    manufacturer: 'Fairchild Semiconductor',
    canonical_manufacturer: 'Fairchild Semiconductor',
    bom_line_ids: ['line-fc'],
    lifecycle_status: 'OBSOLETE',
    rohs_status: 'Non-Compliant',
    available_stock: 0,
    unit_price: '99.00',
  });

  recordTransientVerification(tiEval);
  recordTransientVerification(fcEval);

  assert.equal(getTransientVerification('LM2901', null, 'LM2901', 'Texas Instruments')?.lifecycle_status, 'ACTIVE');
  assert.equal(getTransientVerification('LM2901', null, 'LM2901', 'Fairchild Semiconductor')?.lifecycle_status, 'OBSOLETE');
  assert.equal(getTransientVerification('LM2901', 'line-ti', 'LM2901', 'Texas Instruments')?.rohs_status, 'ROHS3 Compliant');
  assert.equal(getTransientVerification('LM2901', 'line-fc', 'LM2901', 'Fairchild Semiconductor')?.rohs_status, 'Non-Compliant');
  // Unscoped lookup for conflicted multi-OEM PN must NOT silently pick TI or Fairchild
  assert.equal(getTransientVerification('LM2901', null, 'LM2901'), null);

  clearTransientVerifications();
  assert.equal(getTransientVerification('LM2901', null, 'LM2901', 'Texas Instruments'), null);
});
