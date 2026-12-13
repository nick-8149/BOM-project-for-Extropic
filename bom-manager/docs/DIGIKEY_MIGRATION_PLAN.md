# Nexar to DigiKey Product Information V4 Migration Plan

**Document Status:** Phase 1 Complete (Baseline & Safety Verified)  
**Target Environment:** BOM Verification & Obsolescence Management System (`bom-manager`)  
**DigiKey Organization / App:** `VITP` / `ComponentFinder` (Product Information V4 Enabled, Locale `IN` / `INR` / `en`)  
**Security Notice:** All secrets, client IDs, client secrets, API keys, and tokens are omitted or marked `REDACTED`.

---

## 1. Current Project Architecture

The system is a full-stack electronic Bill of Materials (BOM) verification and obsolescence risk management application:
- **Frontend:** React 19 + TypeScript + Vite 8.2 + TailwindCSS v4 (`frontend/`), communicating via `fetch()` (`http://127.0.0.1:8000`) with Bearer JWT tokens.
- **Backend:** FastAPI (`0.115.12`) + Python `3.13.5` + Async SQLAlchemy `2.0.41` (`backend/app/`), exposing 15 versioned router modules under `/api/v1`.
- **Database:** Local SQLite (`backend/bom_manager.db`) via `aiosqlite` containing 20 tables separating the local catalog (`parts`, `lifecycle_info`, `compliance_info`), BOM ingestion (`boms`, `bom_items`, `risk_assessments`), identity verification (`part_number_mappings`, `part_number_aliases`, `alias_review_candidates`), and identity-scoped external lifecycle cache (`part_identity_lifecycle`).
- **AI Engine:** Google Gemini (`gemini-2.0-flash`) via `google-generativeai` (`app/services/ai/`) for replacement compatibility analysis and chat explanations.

---

## 2. Current Nexar Integration Architecture

```mermaid
flowchart TD
    BOM[BOMItem: PN + Raw MFR] --> IR[IdentityResolver.resolve]
    IR --> GK{can_lookup_lifecycle?}
    GK -- False --> BLK[Persist BLOCKED in part_identity_lifecycle]
    GK -- True --> DB{DB Hit in part_identity_lifecycle<br/>provider='nexar' & VERIFIED?}
    DB -- Yes --> HIT[Return Cached LifecycleData<br/>0 External Calls]
    DB -- No --> REG[LifecycleProviderRegistry.get_default_provider]
    REG --> NP[NexarLifecycleProvider]
    NP --> NC[NexarClient: OAuth2 + supSearchMpn GraphQL]
    NC -- EXACT_MATCH / VERIFIED_ALIAS --> OK[Persist SUCCESS + VERIFIED]
    NC -- CLOSE_MATCH / NO_MATCH --> REJ[Return None -> Persist FAILED]
    NC -- 401/429/Network Error --> ERR[Raise NexarClientError -> Persist FAILED, No Fallback]
```

**Verified Limitations of Current Nexar Code (`nexar_client.py`, `nexar_provider.py`):**
- Queries `https://api.nexar.com/graphql` (`supSearchMpn(q: $mpn, limit: 5)`) for `id`, `mpn`, `manufacturer.name`, and `specs` (`lifecyclestatus`, `eoldate`/`endoflife`, `lasttimebuy`/`ltbdate`, `lastshipdate`).
- Does **not** retrieve pricing, stock/availability (`availability_status` hardcoded `None`), suppliers/sellers, or datasheets (`source_url` fabricated as Octopart search URL).
- Does **not** track OAuth2 `expires_in`; relies on catching HTTP `401` and retrying once.
- Hardcoded `"nexar"` checks exist in `lifecycle/service.py`, `risk_engine.py`, `endpoints/lifecycle.py`, `endpoints/dashboard.py`, and 4 frontend files.

---

## 3. Proposed DigiKey Integration Architecture

```mermaid
flowchart TD
    BOM[BOMItem: PN + Raw MFR] --> IR[IdentityResolver.resolve]
    IR --> GK{can_lookup_lifecycle?}
    GK -- False --> BLK[Persist BLOCKED in part_identity_lifecycle]
    GK -- True --> DB{DB Hit in part_identity_lifecycle<br/>provider in REAL_PROVIDERS & VERIFIED?}
    DB -- Yes --> HIT[Return Cached Record<br/>Preserves legacy 'nexar' & new 'digikey']
    DB -- No --> REG[LifecycleProviderRegistry]
    REG --> DP[DigiKeyLifecycleProvider<br/>source_name='digikey']
    DP --> DC[DigiKeyClient: OAuth2 w/ expiry tracking<br/>+ X-DIGIKEY-Client-Id + Locale IN/INR/en]
    DC --> API[POST /products/v4/search/keyword<br/>or GET /products/v4/search/{mpn}/productdetails]
    API -- Exact MFR+MPN or Verified Alias --> OK[Normalize & Persist provider='digikey']
    API -- Variation / MFR Mismatch / Not Found --> REJ[Reject Close Match / Return None]
    API -- 401 / 429 / 5xx --> ERR[Raise DigiKeyClientError -> Halt Fallback]
```

**Core Safety & Preservation Design Rules:**
1. **Allowlist of Real Providers:** Replace hardcoded `provider == "nexar"` checks with `REAL_LIFECYCLE_PROVIDERS = {"nexar", "digikey"}` (or explicit exclusion of `{"mock", "seed/demo", "", None}` combined with `verification_status == "VERIFIED"`).
2. **Historical Provenance Preservation:** Never overwrite or relabel the 21 existing `provider="nexar"` records as `"digikey"`.
3. **Lifecycle Safety Invariants:**
   - Part not found on DigiKey (`404` or empty `Products`) $\rightarrow$ `NOT_AVAILABLE` / `FAILED`, **never** `OBSOLETE`.
   - `QuantityAvailable == 0` $\rightarrow$ **never** `OBSOLETE`.
   - `"Discontinued at Digi-Key"` (distributor stocking discontinuation) $\rightarrow$ must **not** automatically become manufacturer `OBSOLETE` unless OEM `EndOfLife == True` or `Discontinued == True` with OEM obsolescence confirmation; map conservatively (e.g., `UNKNOWN` or dedicated note/product_status).
   - Missing EOL dates $\rightarrow$ `end_of_life_date = None` (never fabricated).
   - Unknown lifecycle $\rightarrow$ `UNKNOWN`.
   - MPN/Manufacturer mismatches or packaging variations without a `VERIFIED` `PartNumberAlias` $\rightarrow$ rejected (`CLOSE_MATCH` / `None`).

---

## 4. Git Working Tree Status (Phase 1 Snapshot)

- **Repository Root:** `c:\Users\nikhi\.gemini\antigravity-ide\scratch` (`main` tracking `origin/main`, HEAD `18622dd`).
- **Action Taken in Phase 1:** `git rm --cached bom-manager/backend/.env` was executed to safely untrack `.env` without modifying or deleting the local file.
- **Working Tree State:**
  - `D  bom-manager/backend/.env` (staged removal from Git index only; local file intact and now matched by `bom-manager/.gitignore:61`).
  - `M  bom-manager/backend/app/config.py` (added DigiKey settings fields).
  - `M  bom-manager/backend/.env.example` (added DigiKey placeholders).
  - `M  bom-manager/backend/bom_manager.db` (pre-existing tracked modification from prior steps; untouched in Phase 1).
  - `M  bom-manager/backend/seed_data.py` (pre-existing modification; untouched in Phase 1).
  - Untracked: `PROJECT_CONTEXT.md`, `docs/DIGIKEY_MIGRATION_PLAN.md`, `backend/tests/`, `docs/`, `Reports/`, standalone step scripts, and gitignored DB backup (`bom_manager_backup_20261201_115241_digikey_phase1.db`).
- **No commits or pushes were performed.**

---

## 5. Database Backup Location & Integrity Verification

- **Backup Method:** SQLite Online Backup API (`sqlite3.Connection.backup`) from read-only source URI (`?mode=ro`).
- **Backup File:** `bom-manager/backend/bom_manager_backup_20261201_115241_digikey_phase1.db`
- **Creation Timestamp:** `2026-12-01T11:52:41`
- **File Size:** `1,671,168` bytes (exact match to original `bom_manager.db`)
- **Integrity Verification:**
  - Backup `PRAGMA integrity_check;`: `ok`
  - Backup `PRAGMA quick_check;`: `ok`
  - Backup `PRAGMA foreign_key_check;`: `0` violations
  - Original `bom_manager.db` `PRAGMA integrity_check;`: `ok`
  - Git ignore verified via `git check-ignore -v`: matched `bom-manager/.gitignore:79` (`*_backup_*.db`).

---

## 6. Database Row Counts Before and After Phase 1

All 20 tables were audited before and after Phase 1 tasks (`SHA-256` of `bom_manager.db` remained `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` throughout):

| Table Name | Before Phase 1 | After Phase 1 | Notes |
|---|---:|---:|---|
| `part_identity_lifecycle` | **63** | **63** | 21 `SUCCESS` (`provider='nexar'`, `VERIFIED`: 20 `EXACT_MATCH`, 1 `VERIFIED_ALIAS`), 41 `BLOCKED`, 1 `FAILED` |
| `part_number_mappings` | **27** | **27** | 26 `VERIFIED`, 1 `DRAFT` |
| `part_number_aliases` | **102** | **102** | 25 `VERIFIED`, 65 `DRAFT`, 12 `REJECTED` |
| `alias_review_candidates` | **92** | **92** | 50 `PENDING` (33 mfr norm, 2 packaging, 15 qual), 28 `CONVERTED_TO_DRAFT`, 14 `REJECTED` (all `provider='nexar'`) |
| `audit_logs` | **194** | **194** | Unchanged |
| `boms` | **2** | **2** | 2 × `July_Software_04B_trail` |
| `bom_items` | **84** | **84** | 42 items per BOM |
| `risk_assessments` | **84** | **84** | Unchanged |
| `parts` | **19** | **19** | Verified local catalog |
| `manufacturers` | **27** | **27** | Unchanged |
| `part_manufacturers` | **19** | **19** | Unchanged |
| `lifecycle_info` | **19** | **19** | Unchanged |
| `compliance_info` | **19** | **19** | Unchanged |
| `users` | **2** | **2** | `admin`, `bob` |
| `alerts`, `documents`, `pcns`, `replacement_candidates`, `suppliers`, `part_suppliers` | **0** | **0** | Unchanged |

---

## 7. Credential Security Findings

1. **`backend/.env` Tracking Fixed:** `bom-manager/backend/.env` was previously tracked in Git. It has been safely untracked via `git rm --cached bom-manager/backend/.env` and is now ignored by `bom-manager/.gitignore`. Local `.env` SHA-256 (`42f64e6e...`) is completely unchanged and retains all Nexar, DigiKey, Gemini, JWT, and database settings.
2. **Git History Audit (`b1b09d8` through `18622dd`):**
   - `bom-manager/backend/.env` was present in commits `b1b09d8`, `e330911`, `6f764a2`, `7a8b08e`, and `18622dd`.
   - Verified via non-exposing history scan: those historical commits contained only `SECRET_KEY=change-this-to-a-random-secret-key-in-production` and empty `AI_API_KEY=`, and did **not** contain `NEXAR_CLIENT_ID`, `NEXAR_CLIENT_SECRET`, `DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET`, or live `AI_API_KEY`.
3. **Rotation Recommendations:**
   - **`SECRET_KEY` (Mandatory before production):** Still uses the default placeholder `"change-this-to-a-random-secret-key-in-production"`. Generate a strong cryptographic random secret.
   - **Admin user password (`admin` / `password123`):** Default password documented in `reset_password.py` (which is committed in Git) and stored as bcrypt hash in `bom_manager.db` (which is tracked in Git). Rotate before any shared or production deployment.
   - **`AI_API_KEY`, `NEXAR_*`, `DIGIKEY_*`:** Not found in Git history; remain local-only in `.env`. (Note: If the `bom-manager/backend/.env` file was ever shared outside this machine, rotate those keys as standard hygiene.)
4. **`.env.example` Verified:** Contains placeholders only; DigiKey placeholders (`DIGIKEY_CLIENT_ID=your-digikey-client-id`, `DIGIKEY_CLIENT_SECRET=your-digikey-client-secret`, `DIGIKEY_LOCALE_SITE=IN`, `DIGIKEY_LOCALE_CURRENCY=INR`, `DIGIKEY_LOCALE_LANGUAGE=en`) added.

---

## 8. Backend Baseline Test Results

Executed inside `bom-manager/backend` using `.\venv\Scripts\python.exe -m pytest -v` (isolated temp DB, 0 external API calls):
- **Total Collected:** `129`
- **Passed:** `123`
- **Failed:** `1` (`tests/test_isolation.py::test_active_db_is_never_modified_by_tests`)
- **Errors:** `5` (`tests/test_alias_candidates.py`: `test_list_candidates`, `test_convert_candidate`, `test_reject_candidate`, `test_qual_candidate_rejected`, `test_duplicate_alias`)
- **Skipped:** `0`
- **Warnings:** `73` (Pydantic V2 `Config` / `orm_mode` and Python `datetime.utcnow()` deprecations)
- **Active DB Preservation:** `bom_manager.db` SHA-256 before and after pytest remained identical (`27c0890d...`).

**Root Cause of Pre-Existing Failure/Errors (Not Caused by Phase 1):**  
`test_alias_candidates.py` and `test_isolation.py` execute `from tests.conftest import TEST_DB_PATH`. Because pytest loads `conftest.py` under module name `conftest` while the import loads it a second time as `tests.conftest`, `tempfile.mkdtemp(prefix="bom_test_")` executes twice—causing direct `sqlite3.connect(TEST_DB_PATH)` calls in those 6 tests to query an empty second SQLite file lacking schema tables (`sqlite3.OperationalError: no such table`).

---

## 9. Frontend Baseline Build & Lint Results

Executed inside `bom-manager/frontend`:
- **`npm run build` (`tsc -b && vite build`):** **PASSED** in `3.83s` (`2418 modules transformed`, `dist/index.html` 0.45 kB, `dist/assets/index-CrnPjwcf.css` 78.67 kB, `dist/assets/index-CP0hACx7.js` 832.93 kB).
  - Build warnings (2): `[INEFFECTIVE_DYNAMIC_IMPORT]` on `src/api/client.ts` in `src/layouts/Layout.tsx`, and bundle chunk > 500 kB (`832.93 kB`).
- **`npm run lint` (`oxlint`):** **PASSED (0 errors, 25 warnings)** across 36 files (`eslint(no-unused-vars)`, `react(set-state-in-effect)`, `react-hooks(exhaustive-deps)`, `react(purity)`, `react(only-export-components)`, `react(immutability)`).

---

## 10. Verified DigiKey Product Information V4 API Contract

Verified against official DigiKey Developer Portal (`https://developer.digikey.com/`) documentation:

### 10.1 Authentication & Token Renewal (Verified)
- **Flow:** OAuth 2.0 `client_credentials` (2-legged).
- **Production Token Endpoint:** `POST https://api.digikey.com/v1/oauth2/token` (Sandbox: `https://sandbox-api.digikey.com/v1/oauth2/token`).
- **Content-Type:** `application/x-www-form-urlencoded` with `grant_type=client_credentials`, `client_id`, `client_secret`.
- **Expiration:** Short-lived access tokens with **10-minute lifetime** (`expires_in: 599` seconds). Client must proactively refresh before expiry (`expires_at - buffer`) AND handle `HTTP 401` retry once.

### 10.2 Endpoints & Required Headers (Verified)
- **Keyword Search (MPN / Keyword):** `POST https://api.digikey.com/products/v4/search/keyword`
  - Request body (`KeywordRequest`): `Keywords` (string), `Limit` (int), `Offset` (int), `FilterOptionsRequest: { ManufacturerFilter: [{ Id: ... }] }`.
  - Note: `KeywordSearch` can use server-side caching (up to 24h stale) and returns `StandardPricing` only.
- **Product Details (Exact SKU / Live Stock & Pricing):** `GET https://api.digikey.com/products/v4/search/{productNumber}/productdetails`
  - Accepts URL-encoded DigiKey PN or MPN; returns live stock, `StandardPricing`, and `MyPricing` (if authorized).
- **Required & Locale Headers:**
  - `Authorization: Bearer <access_token>`
  - `X-DIGIKEY-Client-Id: <DIGIKEY_CLIENT_ID>` (Mandatory; omitting triggers `400` / `401`)
  - `X-DIGIKEY-Locale-Site: IN` (India site supported)
  - `X-DIGIKEY-Locale-Currency: INR` (INR currency supported)
  - `X-DIGIKEY-Locale-Language: en`
  - `Content-Type: application/json`

### 10.3 Response Fields Mapping (Verified)
- **Manufacturer & MPN:** `Manufacturer.Name`, `Manufacturer.Id`, `ManufacturerProductNumber`.
- **Packaging Variations:** `ProductVariations[]` (`DigiKeyProductNumber`, `PackageType`, `StandardPricing[]`, `QuantityAvailableforPackageType`).
- **Lifecycle & Obsolescence:**
  - `ProductStatus`: nested object `{ "Id": <int>, "Status": "<string>" }` (e.g., `Active`, `Discontinued`, `Discontinued at Digi-Key`, `Not Recommended for New Designs`, `Obsolete`).
  - `Discontinued`: `boolean`.
  - `EndOfLife`: `boolean`.
  - **Unavailable / Gap:** Core Product Information V4 documentation reviewed does **not** expose structured `eol_date`, `last_time_buy_date`, or `last_ship_date` fields in the standard `Product` object (to be confirmed on live sandbox/production payload in Phase 2; `end_of_life_date` must remain `None` when absent).
- **Stock & Pricing:** `QuantityAvailable` (`int64`), `StandardPricing[]` (`BreakQuantity`, `UnitPrice`, `TotalPrice`).
- **Datasheets, URLs & Compliance:** `DatasheetUrl`, `ProductUrl`, `Classifications` (`MoistureSensitivityLevel`, `ExportControlClassNumber`, `HtsusCode`), `RohsStatus`.

### 10.4 Rate Limits, HTTP Errors, and Data Restrictions (Verified)
- **Rate Limits:** Product-level quotas—standard Product Information V4 limits are typically **120 requests/minute** and **1,000 requests/day**. Responses return `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` / `X-RateLimit-ResetTime`, and `Retry-After` on `429`.
- **HTTP Errors (`DKProblemDetails`):** `400` (invalid model/missing `X-DIGIKEY-Client-Id`), `401` (expired/invalid token or client ID), `403` (missing scope/subscription or WAF block), `404` (endpoint or part not found), `429` (quota exceeded).
- **Terms of Use — Caching, Storage & Redistribution:**
  - Permitted for internal application use or approved sites; **prohibits bulk downloading, building a standalone competitive database/catalog, indiscriminately aggregating with third-party data without clear distinction, and third-party redistribution** without written permission (`api.contact@digikey.com`).
  - **Design Impact:** Storing minimal verified lifecycle resolution state for internal engineering BOM verification must preserve distinct provider provenance (`provider="digikey"` vs `provider="nexar"`) and avoid bulk catalog scraping.

---

## 11. Files Requiring Modification During Migration

| File | Required Modification |
|---|---|
| `backend/app/config.py` | *(Done in Phase 1)* Added `DIGIKEY_*` settings; later update `LIFECYCLE_PROVIDER` docs/options |
| `backend/app/services/lifecycle/registry.py` | Register `"digikey"` lazy factory (`_create_digikey_provider`) |
| `backend/app/services/lifecycle/__init__.py` | Export `DigiKeyLifecycleProvider` |
| `backend/app/services/lifecycle/models.py` | Add optional `match_type`, `datasheet_url`, `product_url`, `stock_quantity`, `unit_price`, `currency` |
| `backend/app/services/lifecycle/service.py` | Replace `"nexar"` hardcoding with `REAL_LIFECYCLE_PROVIDERS = {"nexar", "digikey"}`, generalize `execution_type` & summary counter, preserve `match_type` |
| `backend/app/services/risk_engine.py` | Accept verified `PartIdentityLifecycle` from any provider in `REAL_LIFECYCLE_PROVIDERS`; generalize assessment note |
| `backend/app/api/v1/endpoints/lifecycle.py` | Generalize `/provider/info` and fallback response strings while keeping backward compatibility if needed |
| `backend/app/api/v1/endpoints/dashboard.py` | Generalize `verified_nexar_pil` and `provenance` fields to all real providers |
| `frontend/src/api/identityClient.ts` | Generalize `BatchLifecycleSummary` & `LifecycleProviderInfo` interfaces |
| `frontend/src/pages/BOMResultsPage.tsx` | Update provider badge, request count label, and execution type badge styling |
| `frontend/src/components/LifecycleBadge.tsx` | Support `source === 'digikey'` (`'DigiKey'`) alongside `'nexar'` (`'Real Nexar'`) |
| `frontend/src/pages/DashboardPage.tsx` | Support `item.provenance === 'digikey'` display label |
| `backend/tests/*` | Update multi-provider/risk/DB-lookup tests for `"digikey"` + `"nexar"` compatibility; replace/supplement Nexar tests |

---

## 12. New Files Requiring Creation

- `backend/app/services/lifecycle/digikey_client.py` — DigiKey OAuth2 + REST V4 client (`KeywordSearch` + `ProductDetails`), proactive token expiry tracking, `X-RateLimit-*` handling, strict match classification.
- `backend/app/services/lifecycle/digikey_provider.py` — `DigiKeyLifecycleProvider(LifecycleProvider)` adapter.
- `backend/scripts/` or `backend/test_digikey_connection.py` — Phase 2 single-component controlled connection test script.
- `backend/tests/test_digikey_client.py` & `backend/tests/test_digikey_provider_activation.py` — Deterministic unit tests with mocked DigiKey V4 payloads.

---

## 13. Existing Nexar-Specific Dependencies

- **Code:** `nexar_client.py`, `nexar_provider.py`, `_create_nexar_provider` in `registry.py`, hardcoded `"nexar"` filters/labels in `service.py`, `risk_engine.py`, `endpoints/lifecycle.py`, `endpoints/dashboard.py`, `identityClient.ts`, `BOMResultsPage.tsx`, `LifecycleBadge.tsx`, `DashboardPage.tsx`.
- **Config:** `NEXAR_CLIENT_ID`, `NEXAR_CLIENT_SECRET`, `LIFECYCLE_PROVIDER=nexar`.
- **Data:** 21 `PartIdentityLifecycle` rows (`provider='nexar'`), 92 `AliasReviewCandidate` rows (`provider='nexar'`), `RiskAssessment.notes` strings.
- **Scripts/Tests:** 8 test files referencing Nexar and ~14 standalone scripts (`nexar_poc.py`, `step18–46*.py`, `test_nexar.py`).

---

## 14. Database and API Schema Compatibility Considerations

- `PartIdentityLifecycle` already supports `provider`, `manufacturer`, `manufacturer_part_number`, `lifecycle_status`, `product_status`, `is_obsolete`, `is_discontinued`, `end_of_life_date`, `availability_status`, `match_type`, `verification_status`. **Zero schema changes are required for Phases 2–6.**
- Optional Phase 8 columns (`stock_quantity`, `unit_price`, `currency`, `datasheet_url`, `product_url`, `rohs_status`) can be added safely via non-destructive `ALTER TABLE` or Alembic migration if Phase 8 enhancements are approved, subject to DigiKey API data storage terms.
- API backward compatibility: During Phase 4–5 transition, `/api/v1/lifecycle/provider/info` and `/api/v1/lifecycle/batch/{bom_id}` should expose provider-agnostic keys (`active_provider`, `is_live_provider_active`, `provider_configured`, `actual_provider_requests`) and may temporarily retain legacy aliases (`actual_nexar_requests`) until frontend updates are complete.

---

## 15. Existing Bugs and Security Vulnerabilities (Verified, Unmodified in Phase 1)

- **Bugs:**
  1. `tests/conftest.py` double-import bug causing `test_alias_candidates.py` (5 errors) and `test_isolation.py` (1 failure).
  2. `app/services/alert_engine.py` references 5 undefined `settings` attributes (`EOL_CRITICAL_DAYS`, `EOL_HIGH_DAYS`, `EOL_WARNING_DAYS`, `RISK_CRITICAL_THRESHOLD`, `RISK_HIGH_THRESHOLD`).
  3. `IdentityActionDialog.tsx` omits `manufacturer_id` when creating mappings, failing `part_mappings.py` verification (`HTTP 400`).
  4. `AdminPage.tsx` omits `{ token }` on `apiRequest()` calls to protected `/aliases/` endpoints.
  5. `LifecyclePage.tsx`, `CompliancePage.tsx`, `ReplacementsPage.tsx` call `/api/v1/parts` (`PartOut`), which lacks `lifecycle_info` and `compliance_info`.
  6. `identity_resolution.py` reads a hardcoded `.xlsx` upload path instead of DB `bom_items`.
  7. `service.py:265` overwrites `match_type = "EXACT_MATCH"` even when `VERIFIED_ALIAS` matched.
  8. `google-generativeai` is missing from `backend/requirements.txt`.
- **Security:**
  1. `SECRET_KEY` in `.env` is still the default placeholder.
  2. `POST /api/v1/auth/register` allows self-assigning `role="admin"`.
  3. `identity_resolution.py` and `part_mappings.py` GET routes lack `get_current_user`.

---

## 16. Migration Risks

1. **Single-Distributor Coverage:** MIL-STD/aero parts in the BOM (e.g., `/883`, `JANTX`) may not be stocked by DigiKey, yielding `NOT_AVAILABLE` where Nexar found OEM/multi-distributor data.
2. **Packaging Suffix False Rejections:** DigiKey `ProductVariations` (Cut Tape, Tape & Reel, Digi-Reel) may cause `CLOSE_MATCH` unless `ManufacturerProductNumber` is matched cleanly against the base MPN.
3. **Rate Limits & Quotas:** 1,000 req/day / 120 req/min limits require strict gatekeeping, DB-first caching, and backoff on HTTP `429`.
4. **Terms of Use Compliance:** Local persistence must stay within DigiKey API caching/storage terms (no bulk scraping/redistribution).

---

## 17. Rollback Strategy

1. **Instant Runtime Rollback:** Because Nexar code remains intact until Phase 7, rolling back from DigiKey to Nexar in Phases 4–6 requires only setting `LIFECYCLE_PROVIDER=nexar` in `backend/.env` and restarting Uvicorn.
2. **Database Rollback:** Stop backend server and restore `bom_manager_backup_20261201_115241_digikey_phase1.db` over `bom_manager.db` (if needed).
3. **Code Rollback:** Revert Phase-specific commits or `git checkout` modified files while preserving `.env` (now untracked and protected).

---

## 18. Phased Migration Roadmap & Acceptance Criteria

### Phase 1: Safety, Backup, Configuration, and Baseline Preparation *(CURRENT — COMPLETED)*
- **Acceptance Criteria:** `.env` untracked and gitignored; consistent SQLite backup created and integrity-checked (`ok`); all 20 table counts verified; `config.py` & `.env.example` accept `DIGIKEY_*` vars with `LIFECYCLE_PROVIDER=nexar` preserved; backend pytest & frontend build/lint baselines recorded; official DigiKey V4 docs verified; `DIGIKEY_MIGRATION_PLAN.md` created.

### Phase 2: DigiKey Authentication and Controlled API Connection Testing
- **Scope:** Implement minimal standalone/test OAuth2 token + single-MPN lookup check (e.g. `SN74LVTH162245DL`) with `1` component budget against DigiKey V4.
- **Acceptance Criteria:** OAuth2 token acquired (`expires_in` verified); `X-DIGIKEY-Client-Id` & `IN`/`INR`/`en` headers accepted (`HTTP 200`); exact response schema for `ProductStatus`, `Discontinued`, `EndOfLife`, `ManufacturerProductNumber`, `ProductVariations`, `DatasheetUrl` captured; 0 DB mutations.

### Phase 3: DigiKey Client and Lifecycle Provider Implementation
- **Scope:** Create `digikey_client.py` and `digikey_provider.py`; register `"digikey"` in `LifecycleProviderRegistry`; keep `LIFECYCLE_PROVIDER=nexar` as active until Phase 6.
- **Acceptance Criteria:** Proactive token refresh before 10-min expiry + single `401` retry; rate-limit (`429`) & error (`DKProblemDetails`) handling; strict `EXACT_MATCH` / `VERIFIED_ALIAS` gate; `"Discontinued at Digi-Key"` safety mapping; 100% unit tests passing with mocked DigiKey JSON.

### Phase 4: Backend Provider Migration and Provenance Generalization
- **Scope:** Generalize `service.py`, `risk_engine.py`, `lifecycle.py`, `dashboard.py`, and `models.py` (lifecycle DTO) to `REAL_LIFECYCLE_PROVIDERS = {"nexar", "digikey"}` and preserve `match_type`.
- **Acceptance Criteria:** Existing 21 Nexar DB records continue returning `DATABASE_HIT` and scoring accurately in `risk_engine.py`; new DigiKey lookups persist `provider="digikey"`; no mock overwrites; all backend tests pass.

### Phase 5: Frontend Migration
- **Scope:** Update `identityClient.ts`, `BOMResultsPage.tsx`, `LifecycleBadge.tsx`, and `DashboardPage.tsx` to display provider-agnostic and DigiKey/Nexar provenance accurately.
- **Acceptance Criteria:** `npm run build` and `npm run lint` succeed with 0 errors; UI renders both `Real Nexar` (legacy) and `DigiKey` (new) badges and accurate API request counters.

### Phase 6: End-to-End Testing and Controlled Production Activation
- **Scope:** Switch `LIFECYCLE_PROVIDER=digikey` in `.env`, run controlled verification on a small subset of resolved BOM items, verify DB persistence, risk scores, and UI rendering.
- **Acceptance Criteria:** Live DigiKey lookups succeed cleanly without touching existing 21 Nexar records; gatekeeper blocks all unverified IPNs/ambiguous MFRs; rollback via `LIFECYCLE_PROVIDER=nexar` verified.

### Phase 7: Removal of Unused Nexar Integration and Credentials
- **Scope:** Archive/remove `nexar_client.py`, `nexar_provider.py`, `NEXAR_*` config/env vars, and obsolete Nexar POC scripts; update `README.md`, `ARCHITECTURE.md`, `HANDOVER.md`. (Keep `"nexar"` in `REAL_LIFECYCLE_PROVIDERS` if historical DB records are retained.)
- **Acceptance Criteria:** Zero runtime imports of Nexar modules; full backend test suite and frontend build pass.

### Phase 8: Optional Enhancements (Stock, Pricing, Datasheets, Compliance)
- **Scope:** Expose `QuantityAvailable`, `StandardPricing` (`INR`), `DatasheetUrl`, `ProductUrl`, and `RohsStatus` in backend/frontend, subject to DigiKey API Terms of Use caching/storage compliance review.
- **Acceptance Criteria:** Schema migration (non-destructive), compliance with DigiKey display/caching terms, and UI rendering verified.
