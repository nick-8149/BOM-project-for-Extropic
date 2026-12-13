# Phase 8B — DigiKey Data Retention, Cache Expiration and Freshness Management Report

**Date:** 2026-12-01  
**Review Date (Official DigiKey Terms):** 2026-12-01  
**Scope:** Phase 8B Only — Existing Cache Audit, DigiKey Terms Research, Provider-Aware Retention & Freshness Policy, Safe Single-Flight Refresh, Quota Protection, Frontend Freshness UI, Offline Verification  
**Overall Phase 8B Status:** **`PARTIALLY COMPLETED` (All Engineering & Verification Deliverables Complete; Persistent DigiKey Storage Legal Permission Remains Unresolved Behind Authenticated Developer Portal Terms)**  
**Active Provider (`LIFECYCLE_PROVIDER`):** `digikey`  
**External API Calls Made in Phase 8B:** `0` DigiKey, `0` Nexar, `0` Gemini  

---

## 1. Existing Cache Architecture Audit

Inspection of `backend/app/config.py`, `backend/app/models/lifecycle.py`, `backend/app/services/lifecycle/service.py`, `trust_policy.py`, `digikey_client.py`, `digikey_provider.py`, `risk_engine.py`, `endpoints/lifecycle.py`, `endpoints/dashboard.py`, `test_lifecycle_db_lookup.py`, `test_digikey_backend_integration.py`, `test_phase7_nexar_decommissioning.py`, and `test_step44_provenance_and_refresh.py` established the pre-Phase-8B cache architecture:

- **Cache Table & Key (`PartIdentityLifecycle`):** Stored in SQLite table `part_identity_lifecycle`, uniquely indexed on `internal_part_number` (which holds either an internal IPN or an BOM-submitted MPN), optionally linked to `part_number_mappings.id`.
- **Persisted Response Fields:** Only normalized lifecycle/identity metadata is persisted (`manufacturer`, `manufacturer_part_number`, `lookup_status`, `error_reason`, `provider`, `retrieved_at`, `match_type`, `verification_status`, `lifecycle_status`, `product_status`, `is_obsolete`, `is_discontinued`, `end_of_life_date`, `availability_status`, `created_at`, `updated_at`). `stock_quantity`, `unit_price`, `currency`, `datasheet_url`, `product_url`, `rohs_status`, `variations`, and `parameters` are **not** persisted in `part_identity_lifecycle`.
- **Pre-Phase-8B Expiration Gaps Found:**
  1. `LIFECYCLE_CACHE_TTL_DAYS` defaulted to `None`, making `is_record_fresh()` return `True` indefinitely for DigiKey records unless an explicit integer override was set.
  2. Freshness was strictly boolean (`True` / `False`), lacking distinct `FRESH`, `STALE`, `EXPIRED`, and `UNKNOWN` states.
  3. `risk_engine.py` and `dashboard.py` checked `is_verified_lifecycle_record(record)` **without** passing `ttl_days` or checking expiration, allowing expired records (under an active TTL) to continue reducing uncertainty risk (`0.0` lifecycle risk).
  4. Concurrent outbound requests (`asyncio.gather` / simultaneous batch triggers) lacked cross-request single-flight coalescing for identical verified identities.

---

## 2. Official DigiKey API Agreement Findings

Public official DigiKey documentation reviewed on **2026-12-01**:

- **Agreement Referenced:** *DigiKey API User Agreement* (governed concurrently with general *DigiKey.com Terms & Conditions*).
- **Permitted Purpose:** Authorizes accessing and displaying DigiKey Data within (a) an approved public website ("Your Site"), (b) an approved "Downstream Website", or (c) an **"Internal Application"** strictly used to automate and enhance purchasing products from DigiKey.
- **Database & Bulk Download Restrictions:** Explicitly prohibits users from:
  - *"bulk download DigiKey Data, attempt to execute a bulk download of DigiKey Data, or provide a means to bulk download DigiKey Data"*
  - *"use the API, DigiKey Data, or Documentation to update or create your own database of information"*
  - Removing proprietary notices or redistributing DigiKey Data to unauthorized third parties.
- **Attribution Requirement:** Applications must clearly and conspicuously attribute DigiKey as the source of displayed DigiKey Data.
- **Termination & Confidentiality Survival:** On expiration or termination of the Agreement, Confidential Information copies must be returned or destroyed (with written certification), and non-disclosure obligations survive **three (3) years** after termination.
- **Modification Clause (Section 12):** DigiKey may revise the agreement in the Developer Portal at any time, effective upon posting.
- **Endpoint Documentation Freshness Note:** Product Information V4 docs specify `KeywordSearch` responses may be cached server-side by DigiKey up to **24 hours**, whereas `ProductDetails` serves live inventory and pricing.

---

## 3. Source URLs & Applicable Clauses

| Resource | Public Reference / Channel | Key Clauses / Rules Identified | Review Date |
|---|---|---|---|
| **DigiKey API Developer Portal & API User Agreement** | `https://developer.digikey.com/` | Permitted Purpose (Your Site / Downstream Site / Internal Application); Prohibition on bulk downloads & creating/updating your own database; Confidential Information return/destruction + 3-year NDA survival; Section 12 Modifications | 2026-12-01 |
| **DigiKey General Terms & Conditions** | `https://www.digikey.com/en/terms-and-conditions` | Concurrent governing website & commercial terms referenced by API User Agreement | 2026-12-01 |
| **DigiKey Product Information V4 Docs** | `https://developer.digikey.com/` (`KeywordSearch` / `ProductDetails`) | `KeywordSearch` server cache up to 24h stale; `ProductDetails` for live stock/pricing; attribution & security requirements | 2026-12-01 |
| **DigiKey API Support / Written Permissions** | `api.contact@digikey.com` | Designated channel for written exceptions beyond standard API User Agreement scope | 2026-12-01 |

---

## 4. Confirmed vs. Unresolved Retention Requirements

- **Confirmed:**
  - Persistent mirroring/updating of a local catalog database (technical specifications, pricing, stock) or bulk downloading DigiKey Data is **prohibited**.
  - Conspicuous DigiKey attribution (`DigiKey` provenance labels) is **required**.
  - Real-time stock/pricing changes rapidly and should not be cached long-term.
  - Derived internal engineering calculations (`RiskAssessment`) and customer-authored identity mappings (`PartNumberMapping`, `PartNumberAlias`) are application/customer-owned artifacts rather than mirrored catalog tables.
- **Unresolved (Portal-Gated — No Retention Period Invented):**
  - The full signed **DigiKey API User Agreement** (exact agreement version number/effective date) and any organization-specific **Product Information V4 Addendum** or written storage clarification for org **`VITP`** / app **`ComponentFinder`** require authenticated access inside the **DigiKey Developer Portal** (`https://developer.digikey.com/` -> *Legal / My Apps -> ComponentFinder*).
  - **Exact Document Needed From User:** Export/save or provide the full text/PDF of the signed **DigiKey API User Agreement** (and any Product Information V4 API addendum or written approval from `api.contact@digikey.com`) confirming whether short-lived or multi-day persistence of normalized `lifecycle_status` / `end_of_life_date` metadata for internal BOM risk verification is permitted and any explicit TTL ceiling.
  - Because persistent storage permission is **not confirmed**, `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED` defaults to **`False`**, **indefinite DigiKey caching is disabled**, and this report **does not claim full licensing compliance** for persistent DigiKey storage.

---

## 5. Cache Freshness Architecture

Implemented provider-neutral freshness states in [models.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/models.py) (`FreshnessStatus`: `FRESH`, `STALE`, `EXPIRED`, `UNKNOWN`) and category/provider policies in [retention_policy.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/retention_policy.py) + [trust_policy.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/trust_policy.py):

- **Separation of Concerns:** `FreshnessStatus` is strictly independent from `NormalizedLifecycle` (`ACTIVE`, `NRND`, `EOL`, `OBSOLETE`, `UNKNOWN`), `verification_status`, `MatchClassification`, `lookup_status`, and `provider`. Expired `ACTIVE` records become `UNAVAILABLE (EXPIRED)` / baseline uncertainty—**never** `OBSOLETE`.
- **Consistent UTC Normalization:** `ensure_utc_datetime()` normalizes naive SQLite timestamps (stored as UTC) into timezone-aware UTC `datetime` comparisons.
- **8 Data Category Policies (`CACHE_CATEGORY_POLICIES`):**

| Category | Legal Retention Mode | Persisted in Phase 8B? | Default Fresh / Retention Window |
|---|---|---|---|
| `lifecycle_status` | `unconfirmed_portal_agreement` | Yes (minimal status/EOL only) | `12h` Fresh / `24h` Operational Cap (never indefinite when unconfirmed) |
| `component_identity` | `customer_master_data` | Yes (`PartNumberMapping` / `PartNumberAlias`) | Persistent (customer-owned) |
| `stock_availability` | `transient_only` | **No** | `0h` (deferred outside Phase 8B) |
| `pricing` | `transient_only` | **No** | `0h` (deferred outside Phase 8B) |
| `datasheet_metadata` | `unconfirmed_portal_agreement` | **No** | `0h` (deferred outside Phase 8B) |
| `technical_specifications` | `prohibited_catalog_mirroring` | **No** | `0h` (prohibited catalog mirroring) |
| `historical_nexar` | `historical_preserved` | Yes (`21` existing rows preserved) | Never deleted; optional `HISTORICAL_NEXAR_STALE_DAYS` warning threshold |
| `derived_risk_assessment` | `internal_engineering_analysis` | Yes (`RiskAssessment`) | Recomputed cleanly when lifecycle evidence expires |

- **DigiKey Retention Clamp:** Even if `LIFECYCLE_CACHE_TTL_DAYS` is unset (`None`) or set to a large value (e.g., `90`), while `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `evaluate_record_freshness()` enforces `max_hours <= DIGIKEY_CACHE_MAX_AGE_HOURS` (`24h`). Missing `retrieved_at` on DigiKey evaluates to `UNKNOWN` with `cache_eligible=False` and `risk_evidence_usable=False`.
- **Future Cleanup Note:** Historical `bom_manager.db` currently has `0` DigiKey rows; once live DigiKey lookups are run in production before confirmed persistent storage terms, expired DigiKey cache rows (> `DIGIKEY_CACHE_MAX_AGE_HOURS`) should be purged cleanly in a future scheduled/CLI cleanup job after user approval.

---

## 6. Configuration Changes

Added in [config.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/config.py) and documented in [.env.example](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/.env.example):

- `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED: bool = False`
- `DIGIKEY_CACHE_FRESH_HOURS: int = 12`
- `DIGIKEY_CACHE_MAX_AGE_HOURS: int = 24`
- `HISTORICAL_NEXAR_STALE_DAYS: Optional[int] = None`
- Retained `LIFECYCLE_CACHE_TTL_DAYS: Optional[int] = None` (now clamped for DigiKey while storage terms remain unconfirmed).
- `backend/.env` credentials and environment values were **not** modified.

---

## 7. Safe Refresh Behavior

Implemented in [service.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/service.py):

1. Enforce `IdentityResolver.can_lookup_lifecycle(identity)` gatekeeper first (blocks unverified IPNs / ambiguous manufacturers with `0` API calls).
2. Query `PartIdentityLifecycle` and evaluate `evaluate_record_freshness(record, ttl_days=...)`.
3. If `cache_eligible` (`FRESH` DigiKey within policy, or `HISTORICAL_PRESERVED` Nexar), return `DATABASE_HIT` (`is_cached=True`, `is_live_data=False`, `0` external requests).
4. If `STALE`, `EXPIRED`, or timestamp-`UNKNOWN` on live provider, execute authorized single-flight refresh with approved alias forwarding and strict MPN/manufacturer verification (`DigiKeyLifecycleProvider` rejects `CLOSE_MATCH` / `NO_MATCH`).
5. On verified refresh success: persist permitted lifecycle fields + updated UTC `retrieved_at` and recalculate `RiskAssessment` rows cleanly.
6. On refresh failure (`503`, `429`, auth, mismatch, not found): preserve permitted prior verified row without overwriting it with unverified/mismatched/synthetic data, flag `stale_evidence_preserved` when within retention window (`STALE`), and never fabricate `OBSOLETE` or pretend stale data is live.

---

## 8. Quota Protection

- **Preserved Existing Controls:** OAuth2 10-minute token caching + `60s` expiry buffer (`digikey_client.py`), `asyncio.Semaphore(4)`, `max_transient_retries=1`, `X-RateLimit-*` / `429` quota exhaustion latch, within-batch IPN deduplication, and strict identity gatekeeper.
- **Added Cross-Request Single-Flight Coalescing (`_INFLIGHT_LOOKUPS`):** Keyed by `(id(loop), id(provider), provider_name, canonical_mfr, normalized_mpn, alias_signature)`, concurrent lookups for the same verified identity share one outbound `provider.lookup()` call (`asyncio.shield`), sharing `(result, err)` cleanly so duplicate simultaneous refreshes do not consume extra quota or trigger unretrieved-future warnings.
- **Zero Automatic Startup / Background Calls:** Expired records never trigger background or startup refreshes.

---

## 9. Frontend Freshness Indicators

Updated [identityClient.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/api/identityClient.ts), [lifecycleProvider.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/utils/lifecycleProvider.ts), [LifecycleBadge.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/LifecycleBadge.tsx), [LifecycleStatusCard.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/Lifecycle/LifecycleStatusCard.tsx), [DashboardPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/DashboardPage.tsx), [BOMResultsPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/BOMResultsPage.tsx), and [PartDetailPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/PartDetailPage.tsx):

- **`DashboardPage.tsx`:** Displays `CACHE FRESHNESS: Fresh / Stale / Expired / Unknown Age`, `DigiKey Cache Policy` status (`Unconfirmed Portal Terms (12h Fresh / 24h Cap)`), plus freshness badges and UTC `Last verified` timestamps in `Components Requiring Engineering Attention`.
- **`BOMResultsPage.tsx` & `LifecycleBadge.tsx`:** Added `Lifecycle & Freshness` column showing normalized status, source provenance (`DigiKey` vs preserved `Nexar`), freshness pill (`Fresh`, `Stale • Refresh Required`, `Expired • Refresh Required`, `Age Unknown • Refresh`), cache mode (`Cached`, `Cached (Stale)`, `Expired Cache`, `Live API`), and `Verified: ... UTC` timestamps; refreshes items automatically after batch execution and expands batch diagnostics with `Freshness` & `Last Verified` columns.
- **`LifecycleStatusCard.tsx` & `PartDetailPage.tsx`:** Explicitly display stale warning banners, `Data Unavailable (Cache Expired)` when retention expires (without labeling expired `ACTIVE` parts as `OBSOLETE`), `Last verified` timestamps, and `Cached` vs `Live API` provenance.

---

## 10. Risk Assessment Behavior

Updated [risk_engine.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/risk_engine.py) while keeping the weighted formula (`0.25 L + 0.20 E + 0.15 S + 0.20 C + 0.20 M`) **100% unchanged**:

- **Fresh verified `ACTIVE`:** `lifecycle_risk = 0.0`, `eol_risk = 0.0` (`"Risk evaluated using verified DigiKey lifecycle data."`).
- **Stale verified `ACTIVE` (within permitted operational cap):** Preserves lifecycle calculation (`lifecycle_risk = 0.0`) with explicit note `"Risk evaluated using stale verified DigiKey lifecycle data (refresh recommended)."`.
- **Expired `ACTIVE` or missing-timestamp DigiKey record (`UNKNOWN`):** `risk_evidence_usable = False` -> reverts safely to baseline uncertainty (`lifecycle_risk = 50.0`, `eol_risk = 50.0`, **never `0.0` and never `100.0` `OBSOLETE`**) with explicit expiry note.
- **Unavailable / failed initial lookup:** `lifecycle_risk = 50.0`, `eol_risk = 50.0`.
- **Historical Nexar (`provider="nexar"`):** Preserved under `HISTORICAL_PRESERVED` policy (`0.0` for verified `ACTIVE`, labeled `Nexar`).

---

## 11. Historical Nexar Preservation

- All **21 historical `VERIFIED` `provider='nexar'` records** in `part_identity_lifecycle` remain completely untouched (`27c0890d...`), never deleted, never overwritten by mock/failed lookups, and continue displaying `Nexar` provenance across Dashboard, BOM Results, and Risk Assessments.

---

## 12. Files Added & Modified in Phase 8B

- **Backend Added:**
  - `backend/app/services/lifecycle/retention_policy.py`
  - `backend/tests/test_phase8b_cache_retention.py`
- **Backend Modified:**
  - `backend/app/config.py`, `backend/.env.example`
  - `backend/app/services/lifecycle/__init__.py`, `models.py`, `trust_policy.py`, `service.py`
  - `backend/app/services/risk_engine.py`
  - `backend/app/api/v1/endpoints/lifecycle.py`, `dashboard.py`, `bom.py`
  - `backend/app/schemas/bom.py`
- **Frontend Modified:**
  - `frontend/src/api/identityClient.ts`
  - `frontend/src/utils/lifecycleProvider.ts`
  - `frontend/src/components/LifecycleBadge.tsx`
  - `frontend/src/components/Lifecycle/LifecycleStatusCard.tsx`
  - `frontend/src/pages/DashboardPage.tsx`, `BOMResultsPage.tsx`, `PartDetailPage.tsx`
  - `frontend/tests/lifecycleProvider.test.mts`
- **Documentation Added:**
  - `docs/DIGIKEY_PHASE8B_CACHE_RETENTION_REPORT.md`

---

## 13. Tests Added

- **`backend/tests/test_phase8b_cache_retention.py` (6 test functions covering all 15 scenarios):**
  - `test_1_2_3_4_and_14_freshness_classification_and_retention_caps`
  - `test_1_fresh_cache_hit_and_10_historical_nexar_require_zero_external_calls`
  - `test_5_6_7_and_11_safe_refresh_failure_mismatch_and_unverified_block`
  - `test_8_and_9_concurrent_singleflight_and_quota_exhaustion_protection`
  - `test_15_risk_assessment_consistency_for_fresh_stale_expired_and_unavailable`
  - `test_12_and_13_api_freshness_metadata_without_masquerading_or_startup_calls`
- **`frontend/tests/lifecycleProvider.test.mts`:** Extended test case covering `formatFreshnessDisplay`, `formatVerifiedTimestamp`, and `LifecycleBadge` expired `ACTIVE` rendering (`UNAVAILABLE (EXPIRED)`, zero false `OBSOLETE`).

---

## 14. Full Regression Suite Results

Executed offline after final code edits (`0` live external calls):

- **Backend (`pytest -v` in `bom-manager/backend`):** **`131 passed, 299 warnings in 59.40s`** (`0` failed, `0` skipped).
- **Frontend Unit Tests (`node --test tests/lifecycleProvider.test.mts`):** **`6 passed, 0 failed`**.
- **Frontend Production Build (`npm run build` / `tsc -b && vite build`):** **`2419 modules transformed`**, `0` errors.
- **Frontend Linter (`npm run lint` / `oxlint`):** **`0` errors, `26` warnings** across `38` files.

---

## 15. Isolated Browser Verification Results (`phase8b_isolated.db` + `OfflineBlockTransport`)

Tested against localhost-only isolated servers (`127.0.0.1:8000` with `OfflineBlockTransport`, `127.0.0.1:5173`, `"FETCH COMPONENT LIFECYCLES"` never clicked) using synthetic freshness fixtures clearly separated from production data:

- **Non-Admin Freshness & Access Check (`p8user`):** Confirmed `LIFECYCLE PROVENANCE: ACTIVE: DIGIKEY`, `Verified Real: 23 (DigiKey: 2 • Historical Nexar: 21)`, `CACHE FRESHNESS: Fresh: 22 • Stale: 1 • Expired: 1`, `DigiKey Cache Policy: Unconfirmed Portal Terms (12h Fresh / 24h Cap)`, `/admin` blocked with `HTTP 403 • RESTRICTED ACCESS`, and clean `Sign Out -> /login`. **PASS.**
- **Admin Dashboard (`p8admin`):** Confirmed freshness summary bar, `COMPONENTS REQUIRING ENGINEERING ATTENTION` with `120214406` (`67.5 / 100`, `AGE UNKNOWN • REFRESH`), `SN74HC00N-SYNTH-EXP` (`67.5 / 100`, `Lifecycle Cache Expired (Refresh Required)`), `CRCW08050000Z0EA` (`45 / 100`, `NEXAR`, `FRESH`, `2026-09-24 09:48 UTC`), and `Phase8B_Freshness_Synthetic_BOM` (`46 / 100`). **PASS.**
- **BOM Results Table (`/bom/phase8b-freshness-bom`):** Confirmed `T491A106K016AT` (`ACTIVE`, `DIGIKEY`, `FRESH`, `CACHED`, UTC timestamp), `LM136H-5.0` (`ACTIVE`, `DIGIKEY`, `STALE • REFRESH REQUIRED`, `CACHED (STALE)`, UTC timestamp), `SN74HC00N-SYNTH-EXP` (`UNAVAILABLE (EXPIRED)`, `DIGIKEY`, `EXPIRED • REFRESH REQUIRED`, `EXPIRED CACHE`, never `OBSOLETE`), `CRCW08050000Z0EA` (`ACTIVE`, `NEXAR`, `FRESH`, `CACHED`, `2026-09-24 09:48 UTC`), and `120214406` (`UNAVAILABLE`, `AGE UNKNOWN • REFRESH`, `NOT CACHED`). **PASS.**
- **Existing Navigation & Admin Tables:** `/bom/phase6-live-bom` (`Phase6_Controlled_DigiKey_Test`) and `/admin` (`Users` + `Alias Review`) loaded cleanly with HTTP `200`; `/identity-resolution` loaded (`200 OK`, `0` records in isolated DB so no detail row was available to open `IdentityActionDialog`).
- **Console & HTTP Summary:** `0` console errors on all authenticated target views (1 transient `401` during initial `fill_form` login retry before successful login); `0` HTTP 5xx responses.

---

## 16. External API Request Count

- **DigiKey API requests:** `0` OAuth, `0` KeywordSearch, `0` ProductDetails
- **Nexar API requests:** `0`
- **Gemini API requests:** `0`

---

## 17. Database Integrity Verification

Verified read-only after all Phase 8B work completed:

- **Phase 8B Backup:** `backend/bom_manager_backup_20261201_214428_digikey_phase8b.db` (`1,671,168` bytes; `backup_sha256 = ca00188b01f3f6ddcc2d973f100bc00bbc9954965eeb94c3c154fb3f74bb9d7c`; `PRAGMA integrity_check = ok`; `0` FK violations; ignored by `.gitignore:69:*_backup_*.db`).
- **Active `backend/bom_manager.db` SHA-256:** `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` (**unchanged byte-for-byte**).
- **`PRAGMA integrity_check`:** `ok` (`0` FK violations).
- **Row counts preserved:** `bom_items = 84`, `risk_assessments = 84`, `part_identity_lifecycle = 63` (`21` `nexar`/`VERIFIED`, `42` `None`, **`0` new DigiKey rows**).
- **`backend/.env` SHA-256:** `9e9c8039a8d42fe0e746aae347ff359b0389a38d13473d120ac01488333f1e0e` (unmodified since Phase 8A cleanup, remains untracked/ignored).

---

## 18. Remaining Security Review & Remediation Recommendations (Do Not Execute Without Approval)

Carried forward and reviewed without rewriting Git history, rotating credentials, or committing/pushing:

1. **Historically Tracked `.env` Commits in Git History:** Earlier commits (`18622dd` and prior) contained historical `bom-manager/backend/.env` snapshots (placeholder secrets per Phase 1 audit). While `backend/.env` is now untracked (`D bom-manager/backend/.env`) and gitignored, team-shared remotes should undergo a pre-approved secret-history scrub (`git filter-repo` / BFG) if promoted to shared repositories.
2. **Historically Tracked `bom_manager.db`:** Tracked in Git (`M bom-manager/backend/bom_manager.db`) alongside hashed local user accounts; recommend removing from the Git index via `git rm --cached bom-manager/backend/bom_manager.db` upon user approval so runtime SQLite state is never committed.
3. **Historically Tracked Upload Fixtures (`backend/uploads/*.csv`, `*.xlsx`):** 3 historical uploaded BOM files remain tracked in Git; recommend `git rm --cached` on `backend/uploads/` upon user approval.
4. **JWT `SECRET_KEY` Rotation & Production Mode:** Local `.env` still uses the development placeholder `SECRET_KEY` (`DEBUG=true`) to preserve active dev sessions. Rotate to a >=32-char cryptographic secret (`python -c "import secrets; print(secrets.token_hex(32))"`) and enable `ENVIRONMENT=production` / `DEBUG=false` when ready to invalidate old tokens and deploy.
5. **Credential Hygiene:** Keep `DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET`, and `AI_API_KEY` strictly in untracked `backend/.env`; never print tokens in server/client logs (`_sanitize_text` enforced).
6. **Remaining Endpoint RBAC Scope:** Core auth/admin/mapping/alias/identity/BOM/reports/lifecycle/risk endpoints were hardened in Phase 8A; secondary catalog/domain routers (`/api/v1/parts`, `/manufacturers`, `/suppliers`, `/pcn`, `/compliance`, `/replacements`, `/ai-replacements`, `/alerts`) currently use global auth/write patterns outside Phase 8A/8B scope and should be reviewed prior to multi-tenant/public rollout.
7. **Browser `upload_file` MCP Limitation:** Chrome DevTools MCP blocked `upload_file` against local file paths (`not within any of the configured workspace roots`); API-level multipart BOM uploads remain fully verified via FastAPI `TestClient` pytest suites.

---

## 19. Rollback Instructions

- **Database Rollback:** Stop backend server processes and restore `backend/bom_manager.db` from `backend/bom_manager_backup_20261201_214428_digikey_phase8b.db` (or earlier Phase 8A/7/6/1 backups).
- **Source Code Rollback:** All changes sit cleanly in the local working tree atop commit `18622dd`; inspect with `git diff` and selectively revert Phase 8B files without affecting `backend/.env` or ignored database backups.

---

## 20. Phase 8C Readiness

Engineering foundations for freshness-aware caching, safe single-flight refresh, risk parity, and UI freshness/provenance presentation are in place and tested offline. However, **Phase 8B remains `PARTIALLY COMPLETED` until legal retention terms are resolved**:

- Before enabling persistent multi-day DigiKey storage or advancing to **Phase 8C** (stock, pricing, datasheets, product URLs), please inspect/provide the signed **DigiKey API User Agreement** and any Product Information V4 addendum from your authenticated **DigiKey Developer Portal** (`https://developer.digikey.com/` -> org `VITP` / app `ComponentFinder`, or written clarification from `api.contact@digikey.com`).
- **Execution stops here — Phase 8C will proceed only after explicit user approval.**
