# Phase 4 — Backend Migration & Provider Generalization Report

**Date:** 2026-12-01  
**Scope:** Phase 4 Only — Backend Provider Generalization, Trusted-Provider Policy, Test Isolation Fix, and Offline Mocked Integration Verification  
**Active Provider (`backend/.env`):** `nexar` (Unchanged)

---

## 1. Backend Architecture After Migration

The backend lifecycle subsystem now separates provider-specific transport/normalization (`nexar_*`, `digikey_*`, `mock_*`) from core domain rules via a centralized trust policy (`app/services/lifecycle/trust_policy.py`), provider-independent `LifecycleData` DTO (`models.py`), generalized orchestration (`LifecycleService`), risk scoring (`risk_engine.py`), dashboard analytics (`endpoints/dashboard.py`), and API diagnostics (`endpoints/lifecycle.py`):

- **Selection:** `provider_registry.get_default_provider()` resolves `settings.LIFECYCLE_PROVIDER` lazily (`mock`, `nexar`, `digikey`).
- **Gatekeeping:** `IdentityResolver` blocks unresolved, unmapped IPNs, ambiguous manufacturers, and qualification variants (`BLOCKED_BY_GATEKEEPER`).
- **Database-First Cache:** Trusted, verified, fresh `PartIdentityLifecycle` records from any allowlisted real provider (`"nexar"` or `"digikey"`) return `DATABASE_HIT` with zero outbound HTTP calls and original provenance preserved.
- **Shutdown Cleanup:** FastAPI `lifespan` in `app/main.py` invokes `await provider_registry.aclose_all()` to close `httpx.AsyncClient` resources cleanly.

---

## 2. Trusted-Provider Policy

Created `backend/app/services/lifecycle/trust_policy.py` as the single source of truth for provider trust and telemetry inspection:

- **`TRUSTED_REAL_PROVIDERS`:** `frozenset({"nexar", "digikey"})`
- **`UNTRUSTED_OR_SYNTHETIC_PROVIDERS`:** `frozenset({"mock", "seed/demo", "catalog_seed_unverified", "unknown", ""})`
- **`ALLOWED_VERIFIED_MATCH_TYPES`:** `frozenset({"EXACT_MATCH", "VERIFIED_ALIAS"})`
- **Trust & Verification Rules (`is_verified_lifecycle_record`):**
  1. Provider must belong to `TRUSTED_REAL_PROVIDERS`.
  2. `lookup_status` must equal `"SUCCESS"`.
  3. `verification_status` must equal `"VERIFIED"`.
  4. `match_type` (strictly required in DB-first cache hits; checked if present elsewhere) must be in `{"EXACT_MATCH", "VERIFIED_ALIAS"}`.
  5. Optional TTL freshness (`is_record_fresh`) passes.
- Arbitrary provider strings, `"mock"`, and `"seed/demo"` records are never accepted as verified production lifecycle evidence.

---

## 3. `LifecycleService` Integration

Updated `backend/app/services/lifecycle/service.py`:

- Generalized DB-first lookup via `is_verified_lifecycle_record(record, require_match_type=True, ttl_days=settings.LIFECYCLE_CACHE_TTL_DAYS)`.
- Generalized verified-mapping guard (`if not is_trusted_real_provider(self.provider.source_name): return NOT_AVAILABLE`) so neither `"mock"` nor untrusted providers fabricate results when a verified IPN->MPN mapping lacks real data.
- Mapped execution types via `get_provider_execution_type()`: `"nexar"` -> `"ACTUAL_NEXAR_REQUEST"` (backward compatibility), `"digikey"` -> `"ACTUAL_DIGIKEY_REQUEST"`, other trusted -> `"ACTUAL_PROVIDER_REQUEST"`, untrusted/mock -> `"MOCK_RESULT"`.
- Preserved failure isolation: errors raise `FAILED` with no automatic fallback to `nexar`, `mock`, or `secondary_provider`. Only genuine `NO_MATCH` (`None` return with no exception) considers an explicitly wired `secondary_provider` (default `None`).
- Deduplicated BOM items by `(PN, MFR)` and within-batch IPN cache (`in_batch_results`), sharing a single provider/client token cache across the batch.

---

## 4. Identity Safety Gatekeeper Preservation

- `IdentityResolver.can_lookup_lifecycle()` remains untouched and mandatory prior to DB cache or external lookup.
- Unmapped IPNs, `DRAFT`/`REJECTED` mappings, `AMBIGUOUS` multi-manufacturer rows, `MISSING_DATA`, and `REQUIRES_MANUFACTURER_REVIEW` items remain blocked (`BLOCKED_BY_GATEKEEPER`).
- Reviewed Phase 3 manufacturer normalization in `digikey_client.py` (`_canonicalize_manufacturer`):
  - Runs `ManufacturerCanonicalizer.canonicalize()` first, preserves pre-suffix keys if corporate-suffix stripping (`Inc`, `Corp`, `Ltd`, `LLC`, `GmbH`, `AG`, `NV`, `BV`, `SA`, `Co`, `Company`, `LP`) would ever reduce a name to an empty string, and restricts industry abbreviation normalization strictly to exact `"ti" -> "texas instruments"`.
  - `_deduplicate_candidates()` in `digikey_client.py` merges identical products appearing in both `ExactMatches[]` and `Products[]` while keeping candidates with differing `ProductUrl` or `ProductStatus` distinct so `_select_best_match` rejects true ambiguity.
- Close matches (`LM358PT`, wrong manufacturer, conflicting duplicates) return `None` from `DigiKeyLifecycleProvider` and never become `VERIFIED`.
- No mappings or aliases are automatically verified from DigiKey search outputs.

---

## 5. Verified Alias Handling

- `LifecycleService._fetch_verified_aliases()` queries `PartNumberAlias` for rows where `verification_status == "VERIFIED"`, `variant_type != "QUALIFICATION_VARIANT"`, and `requested_mpn` matches the target IPN/MPN AND `requested_manufacturer` canonicalizes to the identity's manufacturer.
- `LifecycleService._call_provider_lookup()` forwards `verified_aliases` only when non-empty and accepted by the provider's `lookup()` signature.
- `digikey_client._evaluate_candidate_match()` now accepts both `str` aliases and `PartNumberAlias`-style `dict` aliases (`returned_mpn`, `returned_manufacturer`, enforcing manufacturer equality and blocking unverified or `QUALIFICATION_VARIANT` entries).
- `LifecycleData.match_type` and `PartIdentityLifecycle.match_type` now persist `data.match_type or "EXACT_MATCH"` instead of hardcoding `"EXACT_MATCH"`, fixing `VERIFIED_ALIAS` provenance loss.

---

## 6. Database & Provenance Handling

- Inspected `PartIdentityLifecycle` (`app/models/lifecycle.py`): existing schema already supports `provider="digikey"`, `match_type`, `verification_status`, `lookup_status`, `end_of_life_date`, `availability_status`, `is_obsolete`, `is_discontinued`. **No schema migrations were needed or applied.**
- All 21 historical `provider="nexar"` records remain intact with original `provider`, `retrieved_at`, `match_type`, and `verification_status`.
- Cross-provider and failure overwrite guards added in `process_bom_lifecycle()`:
  - Verified real-provider records are never overwritten by `MOCK` or untrusted data.
  - Failed refresh attempts (`FAILED` / `NOT_AVAILABLE`) never erase existing verified real-provider lifecycle data.
  - Still-fresh verified records from one trusted provider (e.g., `"nexar"`) are protected against accidental overwrite by another provider.
- **Schema Limitation Noted (Documented for Future Reference Only):** `part_identity_lifecycle.internal_part_number` currently has `unique=True` (1 row per IPN). Storing simultaneous multi-provider snapshots per IPN in the future would require a non-destructive migration to `UNIQUE(internal_part_number, provider)`.

---

## 7. Cache Behavior & Retention Boundaries

- Verified DB hits (`DATABASE_HIT`) preserve original `source=record.provider` and `retrieved_at`, and do **not** increment live API request counters.
- Added optional `settings.LIFECYCLE_CACHE_TTL_DAYS: Optional[int] = None` (`config.py`): defaults to `None` so existing October 2026 Nexar records stay valid, while allowing configurable expiration checks (`is_record_fresh`) where expired rows miss the cache cleanly rather than serving stale entries.
- Failed lookups are never treated as verified cache hits (`is_verified_lifecycle_record` returns `False`).
- Per DigiKey API Terms of Use, Phase 4 does **not** persist raw DigiKey JSON responses or pricing/catalog dumps into `PartIdentityLifecycle` or `lifecycle_info`; only minimal normalized BOM verification status fields (and transient in-memory `LifecycleData` fields) are used.

---

## 8. Risk Engine Compatibility

Updated `backend/app/services/risk_engine.py`:
- Uses `is_verified_lifecycle_record(pil_record)` so verified `"nexar"` and `"digikey"` rows receive equal priority over `catalog_seed_unverified` demo data.
- Preserved all existing risk weights (`lifecycle*0.25 + eol*0.20 + supplier*0.15 + compliance*0.20 + match_confidence*0.20`), thresholds, and classification bands (`Low`, `Medium`, `High`).
- Assessment notes dynamically name the verified provider (`"Risk evaluated using verified Nexar lifecycle data."` or `"Risk evaluated using verified DigiKey lifecycle data."`).
- Verified active-zero-stock (`0.0` lifecycle/eol risk), missing stock (`Unknown`, never obsolete), `UNKNOWN` status (`50.0` uncertainty baseline), and untrusted `mock` record rejection (never scored as verified).

---

## 9. API Route & Schema Changes

Updated `backend/app/api/v1/endpoints/lifecycle.py`:
- Removed eager module-import instantiation (`_lifecycle_service = get_lifecycle_service()`), preventing import-time startup failures if an active provider lacks credentials.
- Handled `ProviderNotConfiguredError` / `UnknownProviderError` on `POST /batch/{bom_id}` cleanly as `HTTP 503`.
- **`GET /api/v1/lifecycle/provider/info`:** Returns provider-neutral fields (`active_provider`, `provider_display_name`, `is_live_provider_active`, `provider_configured`, `trusted_providers`, `available_providers`, `counter_scope`, `metrics`, `rate_limit`) alongside backward-compatible legacy keys (`is_nexar_active`, `nexar_configured`, `is_digikey_active`, `digikey_configured`). Never leaks credentials or fabricates quota before API headers are received.
- **`GET /api/v1/lifecycle/{internal_part_number}`:** Generalizes unavailable fallback reason (`"Real verified lifecycle data is unavailable for this verified identity."`) and reports accurate `source` / `active_provider`.
- **`LifecycleData` (`app/services/lifecycle/models.py`):** Added optional `match_type`, `stock_quantity`, `unit_price`, `currency`, `datasheet_url`, `product_url`, `rohs_status` (all default `None`).

---

## 10. Dashboard & Counter Changes

Updated `backend/app/api/v1/endpoints/dashboard.py` and `LifecycleService.process_bom_lifecycle()`:
- `GET /api/v1/dashboard/overview` filters `PartIdentityLifecycle` with `is_verified_lifecycle_record(p)` (including both historical `"nexar"` and new `"digikey"` records, excluding `"mock"`/untrusted rows).
- Emits accurate split counters under `"provenance"`:
  - `verified_real_records`, `verified_nexar_records` (historical/Nexar only), `verified_digikey_records`, `failed_lookup_records`, `blocked_lookup_records`, `active_provider`, `provider_display_name`, `is_live_provider_active`, `counter_scope: "process_local"`, `provider_metrics`, `rate_limit`, plus legacy `is_nexar_active` / new `is_digikey_active`.
- Attention table sets `provenance` dynamically from `normalize_provider_name(pil.provider)` (`"nexar"` or `"digikey"`).
- `process_bom_lifecycle()` summary returns `actual_provider_requests`, `actual_digikey_requests`, `actual_nexar_requests`, `database_hits`, `blocked_identities`, `mock_results`, `failed_requests`, `not_available`, and `provider_telemetry` (`counter_scope: "process_local"`).

---

## 11. Error Handling & Quota Protection

- `LifecycleService.lookup_identity()` captures typed `DigiKeyClientError` categories (`quota_exhausted`, `rate_limit`, `authentication`, `client_error`, `server_error`, `timeout`, `network`, `invalid_response`, `configuration`) and scrubs sensitive strings via `_sanitize_text()`.
- Failed lookups never set `verification_status="VERIFIED"` and never fall back to Nexar or mock.
- On `QUOTA_EXHAUSTED` (HTTP 429 with `x-ratelimit-remaining: 0` or `daily_quota_exhausted=True`), `process_bom_lifecycle()` halts further outbound product calls for remaining uncached items while continuing to resolve `BLOCKED` and `DATABASE_HIT` items and committing completed partial batch results.

---

## 12. Test Isolation Fix

Fixed the pre-existing 6-test `conftest.py` double-import failure (`tests.conftest` vs `conftest`):
- `backend/tests/conftest.py`: Shared temp dir/DB env coordination + `sys.modules` aliasing so importing `conftest` or `tests.conftest` never initializes a second empty SQLite DB.
- `backend/tests/test_isolation.py` & `backend/tests/test_alias_candidates.py`: Migrated from direct `from tests.conftest import TEST_DB_PATH` imports to injected `test_db_path` pytest fixtures with teardown-safe `app.dependency_overrides[get_current_user]` fixtures.
- Zero assertions were weakened; zero tests skipped/deleted; active `bom_manager.db` remains untouched.

---

## 13. Integration Test Coverage

Created `backend/tests/test_digikey_backend_integration.py` (`7` comprehensive mocked integration functions covering all 25 Task 12 scenarios):
- `test_trusted_provider_policy_and_provider_selection`
- `test_historical_nexar_cache_preserved_when_digikey_active`
- `test_ttl_expiration_and_failed_lookup_preserves_verified_record`
- `test_verified_alias_forwarding_and_batch_persistence`
- `test_quota_exhaustion_auth_failure_and_no_unsafe_fallback`
- `test_risk_parity_zero_stock_unknown_and_untrusted_rejection`
- `test_end_to_end_routes_dashboard_compatibility_and_no_secret_leak`

---

## 14. Full Regression Test Results

- **Targeted DigiKey Client + Provider + Phase 4 Integration Suite:**
  `.\venv\Scripts\python.exe -m pytest -v tests/test_digikey_client.py tests/test_digikey_provider_activation.py tests/test_digikey_backend_integration.py`
  -> **`27 passed`, `119 warnings` in `2.10s`** (0 failed, 0 errors, 0 live calls).
- **Full Backend Regression Suite (`.\venv\Scripts\python.exe -m pytest -v`):**
  - **Phase 3 Baseline:** `149` collected: `143` passed, `1` failed, `5` setup errors.
  - **Phase 4 Result:** **`156` collected: `156 passed`, `0 failed`, `0 errors`, `0 skipped`, `174 warnings` in `5.14s`**.
  - Resolved all 6 pre-existing test infrastructure failures/errors (`test_isolation.py` + `5` in `test_alias_candidates.py`) and added `+7` passing integration tests with zero regressions.

---

## 15. Files Created and Modified

**Created:**
- `backend/app/services/lifecycle/trust_policy.py` — Centralized trusted-provider allowlist, verification/freshness checks, execution-type mapping, and telemetry reader.
- `backend/tests/test_digikey_backend_integration.py` — Offline mocked Phase 4 integration test suite.
- `docs/DIGIKEY_PHASE4_BACKEND_MIGRATION_REPORT.md` — This report.

**Modified:**
- `backend/app/config.py` — Added `Optional` import, `LIFECYCLE_CACHE_TTL_DAYS: Optional[int] = None`, updated `LIFECYCLE_PROVIDER` docs comment.
- `backend/app/services/lifecycle/models.py` — Added optional `match_type`, `stock_quantity`, `unit_price`, `currency`, `datasheet_url`, `product_url`, `rohs_status` to `LifecycleData`.
- `backend/app/services/lifecycle/digikey_client.py` — Added empty-key fallback after corporate suffix removal, dict alias verification in `_evaluate_candidate_match()`, and conflict-aware deduplication in `_deduplicate_candidates()`.
- `backend/app/services/lifecycle/digikey_provider.py` — Populated `match_type` and typed optional metadata on `LifecycleData`.
- `backend/app/services/lifecycle/nexar_provider.py` — Populated `match_type` on `LifecycleData`.
- `backend/app/services/lifecycle/registry.py` — Added `aclose_all()` lifecycle cleanup method.
- `backend/app/services/lifecycle/__init__.py` — Exported centralized trust-policy symbols.
- `backend/app/services/lifecycle/service.py` — Integrated trusted-provider policy, TTL cache check, verified alias forwarding, quota halt protection, and generalized batch metrics/provenance safeguards.
- `backend/app/services/risk_engine.py` — Generalized `PartIdentityLifecycle` trust eligibility and dynamic verified-provider assessment notes.
- `backend/app/api/v1/endpoints/lifecycle.py` — Removed eager module-level instantiation, generalized `/provider/info`, `/{internal_part_number}`, and `/batch/{bom_id}` with legacy compatibility + `503` config error handling.
- `backend/app/api/v1/endpoints/dashboard.py` — Generalized `provenance` stats (`verified_real_records`, `verified_nexar_records`, `verified_digikey_records`, process-local metrics/rate-limit, dynamic attention provenance).
- `backend/app/main.py` — Added FastAPI `lifespan` invoking `provider_registry.aclose_all()`.
- `backend/tests/conftest.py`, `backend/tests/test_isolation.py`, `backend/tests/test_alias_candidates.py` — Fixed double-import isolation bug and dependency override cleanup.
- `backend/tests/test_lifecycle_db_lookup.py` — Updated 1 exact-string assertion for generalized unavailable reason.

---

## 16. Database Integrity Verification

Verified via read-only checksum & 20-table row audit after all edits and test runs:
- **`backend/bom_manager.db` SHA-256:** `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` (exact match to Phase 1/2/3 baselines)
- **`backend/.env` SHA-256:** `dde4eba8039d5bb7522bfbc31bc44b3c46b4e3a30711b6007f6efcc39d5c24a2` (unchanged, untracked, matched by `bom-manager/.gitignore:61`)
- **`PRAGMA integrity_check;`:** `ok`
- **Phase 1 Backup:** `backend/bom_manager_backup_20261201_115241_digikey_phase1.db` (`1,671,168` bytes, intact)
- **Verified Historical Nexar Records:** `21` (`part_identity_lifecycle` total `63`)
- **All 20 Table Row Counts:** Unchanged (`alerts=0`, `alias_review_candidates=92`, `audit_logs=194`, `bom_items=84`, `boms=2`, `compliance_info=19`, `documents=0`, `lifecycle_info=19`, `manufacturers=27`, `part_identity_lifecycle=63`, `part_manufacturers=19`, `part_number_aliases=102`, `part_number_mappings=27`, `part_suppliers=0`, `parts=19`, `pcns=0`, `replacement_candidates=0`, `risk_assessments=84`, `suppliers=0`, `users=2`).

---

## 17. Remaining Nexar-Specific References & Classification

1. **Provider Implementation to Keep Until Phase 7:**
   - `app/services/lifecycle/nexar_client.py`, `app/services/lifecycle/nexar_provider.py`, `registry.py` (`_create_nexar_provider`), `config.py` (`NEXAR_CLIENT_ID`, `NEXAR_CLIENT_SECRET`), `lifecycle/__init__.py` (`NexarLifecycleProvider`).
2. **Historical Provenance to Keep Permanently (or Until Retention Policy Review):**
   - `trust_policy.py` (`TRUSTED_REAL_PROVIDERS` includes `"nexar"`), `dashboard.py` (`verified_nexar_records` breakdown), `part_identity_lifecycle.provider='nexar'` (21 DB rows), `alias_review_candidates.provider='nexar'` (92 DB rows).
3. **Legacy API / Frontend Compatibility Shims (Transition in Phase 5, Remove in Phase 7):**
   - `trust_policy.py` (`"ACTUAL_NEXAR_REQUEST"` execution type), `service.py` (`actual_nexar_requests` summary key), `endpoints/lifecycle.py` (`is_nexar_active`, `nexar_configured`), `endpoints/dashboard.py` (`is_nexar_active`).
4. **Phase 7 Shared Enum Refactor Note:**
   - `digikey_client.py:26` and `digikey_provider.py:14` currently import `MatchClassification` and `NormalizedLifecycle` from `.nexar_client`; before deleting `nexar_client.py` in Phase 7, move those two enums into `models.py`.
   - `backend/tests/test_nexar_*.py`, `backend/nexar_poc.py`, and standalone `step*.py` remain intact until Phase 7 cleanup.

---

## 18. Required Frontend Changes for Phase 5

Frontend files were intentionally untouched in Phase 4. In Phase 5, update:
1. `frontend/src/api/identityClient.ts`: Update `BatchLifecycleSummary` (`actual_provider_requests`, `actual_digikey_requests`, `actual_nexar_requests`, `provider_telemetry`) and `LifecycleProviderInfo` (`active_provider`, `provider_display_name`, `is_live_provider_active`, `provider_configured`, `rate_limit`).
2. `frontend/src/pages/BOMResultsPage.tsx`: Update header provider badge (`providerInfo.is_live_provider_active && providerInfo.provider_configured`), live API KPI label (`"DigiKey API Calls"` / dynamic `providerDisplayName`), and row highlight for `ACTUAL_DIGIKEY_REQUEST` alongside `ACTUAL_NEXAR_REQUEST`.
3. `frontend/src/components/LifecycleBadge.tsx`: Map `source === 'digikey'` -> `'DigiKey'` while preserving `source === 'nexar'` -> `'Real Nexar'`.
4. `frontend/src/pages/DashboardPage.tsx`: Map `item.provenance === 'digikey'` -> `'DigiKey'` alongside `'nexar'` -> `'Nexar'`, and optionally surface `verified_real_records` / `verified_digikey_records` / `verified_nexar_records` and process-local quota indicator.

---

## 19. Known Security & API Licensing Limitations

- **Process-Local Quota Tracking:** In-memory rate-limit state (`1,000/day`) and OAuth token cache are process-local (`counter_scope: "process_local"`); multi-worker deployments would not share counters across workers.
- **Unchanged Pre-Existing Security Debt (Out of Phase 4 Scope):** `SECRET_KEY` placeholder in `.env`, self-assignable `role` in `POST /auth/register`, and unauthenticated GETs in `part_mappings.py` / `identity_resolution.py` remain untouched per scope rules.
- **DigiKey Data Terms:** Persistent DB storage continues storing only minimal normalized lifecycle verification fields (`PartIdentityLifecycle`), never raw DigiKey JSON dumps or bulk catalog data.

---

## 20. Rollback Strategy

- **Runtime Rollback:** `LIFECYCLE_PROVIDER` in `backend/.env` already remains `nexar`. Whenever DigiKey is activated in Phase 6, instant rollback requires only reverting `LIFECYCLE_PROVIDER=nexar` and restarting the backend.
- **Code / Test Rollback:** `git checkout` / revert Phase 4 modified files (leaving untracked `.env` untouched).
- **Database Rollback:** Restore `backend/bom_manager_backup_20261201_115241_digikey_phase1.db` over `backend/bom_manager.db` (though Phase 4 made 0 database modifications).

---

## 21. Readiness for Phase 5

**READY FOR PHASE 5.** All backend services, trusted-provider policies, risk parity checks, dashboard/lifecycle endpoints, offline integration tests (`156/156` passing), and database integrity checks are complete and verified.
