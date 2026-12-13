import test from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

import {
  formatFreshnessDisplay,
  formatLifecycleErrorMessage,
  formatProviderLabel,
  formatQuotaSummary,
  formatStockAvailabilityDisplay,
  formatVerifiedTimestamp,
  getExecutionTypeDisplay,
  getLiveApiCallCount,
  getProviderStatusSummary,
  isSafeHttpUrl,
  isSyntheticProvider,
} from '../src/utils/lifecycleProvider.ts';
import type {
  BatchLifecycleSummary,
  DashboardProvenance,
  LifecycleDataResponse,
  LifecycleProviderInfo,
} from '../src/api/identityClient.ts';

test('1-2, 10-11: Provider labels & trust separation (Nexar, DigiKey, Mock, Seed, Demo, Unknown)', () => {
  assert.equal(formatProviderLabel('digikey'), 'DigiKey');
  assert.equal(formatProviderLabel('DigiKey'), 'DigiKey');
  assert.equal(formatProviderLabel('nexar'), 'Nexar');
  assert.equal(formatProviderLabel('mock'), 'Mock / Test Data');
  assert.equal(formatProviderLabel('seed'), 'Seed Data');
  assert.equal(formatProviderLabel('seed/demo'), 'Seed Data');
  assert.equal(formatProviderLabel('demo'), 'Demo Data');
  assert.equal(formatProviderLabel('unknown'), 'Unknown Source');
  assert.equal(formatProviderLabel(''), 'Unknown Source');
  assert.equal(formatProviderLabel(null), 'Unknown Source');
  assert.equal(formatProviderLabel('arbitrary_untrusted'), 'Unknown Source');

  assert.equal(isSyntheticProvider('mock'), true);
  assert.equal(isSyntheticProvider('seed/demo'), true);
  assert.equal(isSyntheticProvider('digikey'), false);
  assert.equal(isSyntheticProvider('nexar'), false);
});

test('1-2, 18: Active provider summary handles Nexar, DigiKey, and legacy API compatibility', () => {
  const nexarActive: LifecycleProviderInfo = {
    active_provider: 'nexar',
    provider_display_name: 'Nexar',
    is_live_provider_active: true,
    provider_configured: true,
    available_providers: ['mock', 'nexar', 'digikey'],
    is_nexar_active: true,
    nexar_configured: true,
    is_digikey_active: false,
    digikey_configured: true,
  };
  assert.deepEqual(getProviderStatusSummary(nexarActive), {
    activeKey: 'nexar',
    displayName: 'Nexar',
    isLiveProvider: true,
    isConfigured: true,
    missingCredentials: false,
  });

  const digikeyActive: LifecycleProviderInfo = {
    active_provider: 'digikey',
    provider_display_name: 'DigiKey',
    is_live_provider_active: true,
    provider_configured: true,
    available_providers: ['mock', 'nexar', 'digikey'],
    is_nexar_active: false,
    nexar_configured: false,
    is_digikey_active: true,
    digikey_configured: true,
  };
  assert.deepEqual(getProviderStatusSummary(digikeyActive), {
    activeKey: 'digikey',
    displayName: 'DigiKey',
    isLiveProvider: true,
    isConfigured: true,
    missingCredentials: false,
  });

  const digikeyMissingCreds: LifecycleProviderInfo = {
    ...digikeyActive,
    provider_configured: false,
    digikey_configured: false,
  };
  assert.equal(getProviderStatusSummary(digikeyMissingCreds).missingCredentials, true);

  // Legacy response omitting new provider-neutral booleans
  const legacyOnly: LifecycleProviderInfo = {
    active_provider: 'nexar',
    available_providers: ['mock', 'nexar'],
    is_nexar_active: true,
    nexar_configured: true,
  };
  assert.equal(getProviderStatusSummary(legacyOnly).displayName, 'Nexar');
  assert.equal(getProviderStatusSummary(legacyOnly).isLiveProvider, true);
  assert.equal(getProviderStatusSummary(legacyOnly).isConfigured, true);
});

test('5-9, 15, 19: Execution types, live counters exclude DB hits, and error messages sanitize secrets', () => {
  assert.equal(getExecutionTypeDisplay('ACTUAL_DIGIKEY_REQUEST').isLiveRequest, true);
  assert.equal(getExecutionTypeDisplay('ACTUAL_NEXAR_REQUEST').isLiveRequest, true);
  assert.equal(getExecutionTypeDisplay('DATABASE_HIT').isLiveRequest, false);
  assert.equal(getExecutionTypeDisplay('BLOCKED_BY_GATEKEEPER').isLiveRequest, false);
  assert.equal(getExecutionTypeDisplay('MOCK_RESULT').isLiveRequest, false);
  assert.equal(getExecutionTypeDisplay('FAILED').isLiveRequest, false);

  const batchSummary: BatchLifecycleSummary = {
    total_items: 10,
    unique_parts: 6,
    database_hits: 3,
    blocked_identities: 1,
    mock_results: 0,
    actual_provider_requests: 2,
    actual_nexar_requests: 0,
    actual_digikey_requests: 2,
    failed_requests: 0,
  };
  assert.equal(getLiveApiCallCount(batchSummary), 2);

  // Legacy summary without actual_provider_requests
  const legacySummary: BatchLifecycleSummary = {
    total_items: 5,
    unique_parts: 4,
    database_hits: 2,
    blocked_identities: 1,
    mock_results: 0,
    actual_nexar_requests: 1,
    failed_requests: 0,
  };
  assert.equal(getLiveApiCallCount(legacySummary), 1);

  const authErr = formatLifecycleErrorMessage('Bearer SECRET_TOKEN_12345 rejected', 'authentication');
  assert.equal(authErr.includes('SECRET_TOKEN_12345'), false);
  const quotaErr = formatLifecycleErrorMessage('Daily quota hit', 'quota_exhausted');
  assert.match(quotaErr, /quota is exhausted/i);
  const fallbackScrub = formatLifecycleErrorMessage('Error with client_secret=TOPSECRET Bearer XYZ999', null);
  assert.equal(fallbackScrub.includes('TOPSECRET'), false);
  assert.equal(fallbackScrub.includes('XYZ999'), false);
});

test('12-15: Quota display never fabricates 1000, distinguishes observed vs unknown vs exhausted', () => {
  const beforeHeaders = formatQuotaSummary(null, 'process_local');
  assert.equal(beforeHeaders.hasObservedHeaders, false);
  assert.equal(beforeHeaders.limitText, 'Not Available');
  assert.equal(beforeHeaders.remainingText, 'Unknown');
  assert.equal(beforeHeaders.isExhausted, false);
  assert.match(beforeHeaders.scopeLabel, /Process-local/);

  const observed = formatQuotaSummary(
    {
      daily_limit: 1000,
      daily_remaining: 997,
      burst_limit: null,
      burst_remaining: null,
      retry_after_seconds: null,
      daily_quota_exhausted: false,
      last_updated_at: '2026-12-01T12:00:00Z',
    },
    'process_local'
  );
  assert.equal(observed.hasObservedHeaders, true);
  assert.equal(observed.limitText, '1000');
  assert.equal(observed.remainingText, '997');
  assert.equal(observed.isExhausted, false);

  const exhausted = formatQuotaSummary(
    {
      daily_limit: 1000,
      daily_remaining: 0,
      burst_limit: null,
      burst_remaining: null,
      retry_after_seconds: 3600,
      daily_quota_exhausted: true,
      last_updated_at: '2026-12-01T12:00:00Z',
    },
    'process_local'
  );
  assert.equal(exhausted.isExhausted, true);
  assert.equal(exhausted.remainingText, '0');
});

test('12, 16-17, 20: Optional DigiKey metadata types & DashboardProvenance tolerance', () => {
  const metadataPayload: LifecycleDataResponse = {
    lifecycle_status: 'ACTIVE',
    product_status: 'Active',
    is_obsolete: false,
    is_discontinued: false,
    end_of_life_date: null,
    availability_status: 'Unknown',
    match_type: 'EXACT_MATCH',
    stock_quantity: 0,
    unit_price: 31.39,
    currency: 'INR',
    datasheet_url: 'https://www.ti.com/lit/ds/symlink/lm358.pdf',
    product_url: 'https://www.digikey.in/en/products/detail/ti/LM358P/277042',
    rohs_status: 'ROHS3 Compliant',
  };
  assert.equal(metadataPayload.lifecycle_status, 'ACTIVE');
  assert.equal(metadataPayload.stock_quantity, 0);
  assert.equal(metadataPayload.end_of_life_date, null);

  const provenance: DashboardProvenance = {
    verified_real_records: 23,
    verified_nexar_records: 21,
    verified_digikey_records: 2,
    failed_lookup_records: 1,
    blocked_lookup_records: 41,
    active_provider: 'digikey',
    provider_display_name: 'DigiKey',
    is_live_provider_active: true,
    is_nexar_active: false,
    is_digikey_active: true,
    counter_scope: 'process_local',
    provider_metrics: {
      auth_requests: 1,
      product_requests: 2,
      keyword_search_requests: 2,
      product_details_requests: 0,
      retries_attempted: 0,
      rate_limit_hits: 0,
      auth_failures: 0,
    },
    rate_limit: null,
  };
  assert.equal(provenance.verified_nexar_records, 21);
  assert.equal(provenance.verified_digikey_records, 2);
});

test('3-4, 10, 16: LifecycleBadge renders historical Nexar, verified DigiKey, EOL, Discontinued-at-DigiKey, and Demo safely', async () => {
  const vite = await createServer({
    server: { middlewareMode: true },
    appType: 'custom',
    optimizeDeps: { noDiscovery: true },
  });
  try {
    const mod = await vite.ssrLoadModule('/src/components/LifecycleBadge.tsx');
    const LifecycleBadge = mod.default;

    // Verified DigiKey Active with 0 stock -> Active, DigiKey, VERIFIED, never Obsolete
    const dkActiveHtml = renderToStaticMarkup(
      React.createElement(LifecycleBadge, {
        status: 'ACTIVE',
        source: 'digikey',
        lookup_status: 'SUCCESS',
        verification_status: 'VERIFIED',
      })
    );
    assert.match(dkActiveHtml, /ACTIVE/);
    assert.match(dkActiveHtml, /DigiKey/);
    assert.match(dkActiveHtml, /VERIFIED/);
    assert.equal(dkActiveHtml.includes('OBSOLETE'), false);

    // Historical Nexar record preserved alongside DigiKey
    const nxHtml = renderToStaticMarkup(
      React.createElement(LifecycleBadge, {
        status: 'NRND',
        source: 'nexar',
        lookup_status: 'SUCCESS',
        verification_status: 'VERIFIED',
      })
    );
    assert.match(nxHtml, /NRND/);
    assert.match(nxHtml, /Nexar/);
    assert.match(nxHtml, /VERIFIED/);

    // Distributor discontinued -> UNKNOWN -> must show UNAVAILABLE + Distributor Discontinued, NEVER Obsolete
    const distDiscHtml = renderToStaticMarkup(
      React.createElement(LifecycleBadge, {
        status: 'UNKNOWN',
        source: 'digikey',
        lookup_status: 'SUCCESS',
        verification_status: 'VERIFIED',
        is_discontinued: true,
      })
    );
    assert.match(distDiscHtml, /UNAVAILABLE/);
    assert.match(distDiscHtml, /Distributor Discontinued/);
    assert.equal(distDiscHtml.includes('OBSOLETE'), false);

    // Mock/demo source must not render VERIFIED production status even if string says VERIFIED
    const mockHtml = renderToStaticMarkup(
      React.createElement(LifecycleBadge, {
        status: 'OBSOLETE',
        source: 'mock',
        verification_status: 'VERIFIED',
      })
    );
    assert.match(mockHtml, /Mock \/ Test Data/);
    assert.match(mockHtml, /Unverified Demo/);

    // Phase 8B: Freshness helpers and expired ACTIVE protection (never rendered as OBSOLETE or live)
    const staleInfo = formatFreshnessDisplay('STALE', { refreshRequired: true, isCached: true });
    assert.equal(staleInfo.status, 'STALE');
    assert.equal(staleInfo.sourceModeLabel, 'Cached (Stale)');
    assert.equal(staleInfo.refreshRequired, true);

    assert.match(formatVerifiedTimestamp('2026-12-01T10:30:00Z'), /2026-12-01 10:30 UTC/);
    assert.equal(formatVerifiedTimestamp(null), 'Not yet verified');

    const expiredActiveHtml = renderToStaticMarkup(
      React.createElement(LifecycleBadge, {
        status: 'ACTIVE',
        source: 'digikey',
        lookup_status: 'SUCCESS',
        verification_status: 'VERIFIED',
        freshness_status: 'EXPIRED',
        is_cached: true,
        refresh_required: true,
        retrieved_at: '2026-11-28T10:00:00Z',
      })
    );
    assert.match(expiredActiveHtml, /UNAVAILABLE \(EXPIRED\)/);
    assert.match(expiredActiveHtml, /Expired • Refresh Required/);
    assert.equal(expiredActiveHtml.includes('ACTIVE'), false);
    assert.equal(expiredActiveHtml.includes('OBSOLETE'), false);

    // Phase 8C: Historical Nexar record must never show FRESH, must render HISTORICAL — Not Recently Verified
    const historicalInfo = formatFreshnessDisplay('HISTORICAL', { refreshRequired: true, isCached: true });
    assert.equal(historicalInfo.status, 'HISTORICAL');
    assert.equal(historicalInfo.label, 'Historical — Not Recently Verified');
    assert.equal(historicalInfo.refreshRequired, true);

    const historicalNexarHtml = renderToStaticMarkup(
      React.createElement(LifecycleBadge, {
        status: 'ACTIVE',
        source: 'nexar',
        lookup_status: 'SUCCESS',
        verification_status: 'VERIFIED',
        freshness_status: 'HISTORICAL',
        is_cached: true,
        refresh_required: true,
        retrieved_at: '2026-04-01T10:00:00Z',
      })
    );
    assert.match(historicalNexarHtml, /Historical — Not Recently Verified/);
    assert.equal(historicalNexarHtml.includes('>Fresh<'), false);

    // Phase 8C: Stock availability helpers & URL safety validation
    const inStock = formatStockAvailabilityDisplay('IN_STOCK', 250, 0);
    assert.equal(inStock.status, 'IN_STOCK');
    assert.match(inStock.label, /In Stock \(250\)/);

    const oos = formatStockAvailabilityDisplay('OUT_OF_STOCK', 0, 10);
    assert.equal(oos.status, 'OUT_OF_STOCK');
    assert.equal(oos.label, 'Out of Stock (0)');

    const insufficient = formatStockAvailabilityDisplay('INSUFFICIENT_STOCK', 4, 6);
    assert.equal(insufficient.status, 'INSUFFICIENT_STOCK');
    assert.match(insufficient.label, /Shortage \(-6\)/);

    const unknownStock = formatStockAvailabilityDisplay('UNKNOWN', null, null);
    assert.equal(unknownStock.status, 'UNKNOWN');
    assert.equal(unknownStock.label, 'Unknown Stock');

    assert.equal(isSafeHttpUrl('https://www.digikey.com/en/products/detail/ti/LM358/123'), true);
    assert.equal(isSafeHttpUrl('http://example.com/datasheet.pdf'), true);
    assert.equal(isSafeHttpUrl('javascript:alert(1)'), false);
    assert.equal(isSafeHttpUrl('data:text/html,<script>alert(1)</script>'), false);
    assert.equal(isSafeHttpUrl(''), false);
    assert.equal(isSafeHttpUrl(null), false);

    // Phase 8D: LifecycleBadge renders LTB date pill and conflict warning cleanly
    const ltbEolHtml = renderToStaticMarkup(
      React.createElement(LifecycleBadge, {
        status: 'EOL',
        source: 'digikey',
        lookup_status: 'SUCCESS',
        verification_status: 'VERIFIED',
        last_time_buy_date: '2026-11-27T00:00:00Z',
        freshness_status: 'FRESH',
        is_live_data: true,
        retrieved_at: '2026-12-07T10:00:00Z',
      })
    );
    assert.match(ltbEolHtml, /EOL/);
    assert.match(ltbEolHtml, /LTB: 2026-11-27/);

    const conflictHtml = renderToStaticMarkup(
      React.createElement(LifecycleBadge, {
        status: 'UNKNOWN',
        source: 'digikey',
        lookup_status: 'SUCCESS',
        verification_status: 'VERIFIED',
        lifecycle_conflict_detected: true,
        freshness_status: 'FRESH',
      })
    );
    assert.match(conflictHtml, /Status Conflict/);

    // Phase 9: AIComparisonModal renders deterministic SI ParameterComparison rows cleanly
    const { AIComparisonModal } = await vite.ssrLoadModule('/src/components/AIComparisonModal.tsx');
    const comparisonHtml = renderToStaticMarkup(
      React.createElement(AIComparisonModal, {
        isOpen: true,
        onClose: () => {},
        original: {
          part_id: 'p1',
          part_number: 'RC0603FR-0710KL',
          manufacturer: 'YAGEO',
          description: 'RES 10K OHM 1% 1/10W 0603',
          category: 'RESISTOR',
          package_type: '0603',
          lifecycle_status: 'EOL',
          rohs_status: 'RoHS Compliant',
          extracted_specs: { resistance: '10 kOhm' },
          missing_critical_specs: [],
          original_digikey_verified: true,
        },
        candidate: {
          candidate_key: 'cand-1',
          suggested_mpn: 'ERJ-3EKF1002V',
          suggested_manufacturer: 'Panasonic',
          verified_mpn: 'ERJ-3EKF1002V',
          verified_manufacturer: 'Panasonic Electronic Components',
          product_description: 'RES 10K OHM 1% 1/10W 0603',
          package_type: '0603',
          category: 'RESISTOR',
          identity_status: 'IDENTITY_VERIFIED',
          match_classification: 'EXACT_MATCH',
          identity_message: 'Verified exact match on DigiKey.',
          source_provider: 'digikey',
          compatibility_classification: 'VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS',
          technical_compatibility_score: 100,
          evidence_completeness_pct: 100,
          matched_critical_count: 5,
          total_critical_count: 5,
          matched_optional_count: 1,
          total_optional_count: 1,
          is_drop_in_claim_blocked: true,
          ai_explanation: 'Standard 0603 thick-film 10k 1% resistor.',
          ai_advantages: [],
          ai_differences: [],
          critical_mismatches: [],
          missing_critical_specs: [],
          non_critical_differences: [],
          engineering_checks_required: ['Confirm pulse load derating'],
          limitations: [],
          parameter_comparisons: [
            {
              parameter_key: 'resistance',
              display_name: 'Resistance',
              critical: true,
              rule_type: 'exact_nominal',
              status: 'MATCH',
              original_value: '10 kOhm',
              candidate_value: '10000 Ohm',
              original_normalized: '10000 ohm',
              candidate_normalized: '10000 ohm',
              explanation: 'Exact resistance nominal match.',
            },
          ],
          lifecycle: {
            lifecycle_status: 'ACTIVE',
            raw_product_status: 'Active',
            raw_product_status_id: 0,
            end_of_life_flag: false,
            is_obsolete: false,
            is_discontinued: false,
            ncnr: false,
            backorder_not_allowed: false,
            lifecycle_conflict_detected: false,
            last_time_buy_date: null,
            end_of_life_date: null,
            last_ship_date: null,
            eol_evidence_available: false,
            pcn_status: null,
            pcn_message: null,
            is_obsolete_or_eol: false,
          },
          procurement: {
            digikey_product_number: 'P10.0KHCT-ND',
            stock_status: 'IN_STOCK',
            available_stock: 5000,
            required_quantity: 10,
            purchase_quantity: 10,
            minimum_order_quantity: 1,
            order_increment: 1,
            selected_package_type: 'Cut Tape (CT)',
            unit_price: '0.10000',
            extended_line_cost: '1.0000',
            currency: 'USD',
            priced: true,
            rohs_status: 'RoHS Compliant',
            datasheet_url: 'https://example.com/ds.pdf',
            product_url: 'https://www.digikey.com/en/products/detail/test/1',
            source_endpoint: 'keyword_search',
            inventory_freshness_note: null,
            retrieved_at: null,
          },
          rank: 1,
          rank_tier: 1,
          rank_reason: 'Verified identity, ACTIVE, IN_STOCK.',
          recommended_for_review: true,
        },
      })
    );
    assert.match(comparisonHtml, /Side-by-Side Technical Specification Comparison/);
    assert.match(comparisonHtml, /10000 ohm/);
    assert.match(comparisonHtml, /ERJ-3EKF1002V/);
  } finally {
    await vite.close();
  }
});
