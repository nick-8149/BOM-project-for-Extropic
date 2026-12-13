# Phase 5A — Controlled Live Multi-Manufacturer Validation Report

**Date:** 2026-12-09  
**Authorization Scope:** Phase 5A Controlled Live Multi-Manufacturer Validation ONLY (`Max 2` OAuth, `Max 15` DigiKey Product KeywordSearch, `0` ProductDetails, `0` PCN, `0` Gemini, `0` Nexar)  
**Production Database ([bom_manager.db](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/bom_manager.db)):** Unchanged (`SHA-256: 27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62`)  
**Original Excel ([July_Software_04B.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/industry_test_data/July_Software_04B.xlsx)):** Unchanged (`SHA-256: 1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa`)  
**Isolated Live Validation Database:** `industry_100_reverify_phase5a_live.db` (Pre- & Post-Live SHA-256: `8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691`, `0` database mutations)  

---

## 1. Executive Summary

Controlled live DigiKey Product Information V4 validation of the Phase 5A multiple-manufacturer identity resolution workflow completed within the exact authorized budget (**`1` OAuth request**, **`15` KeywordSearch product requests**, **`0` ProductDetails**, **`0` PCN**, **`0` Gemini**, **`0` Nexar**, **`0` retries**, **`0` HTTP 500s**), executing against real FastAPI endpoints (`http://127.0.0.1:8011`) and the React frontend (`http://127.0.0.1:5175`):

- **Positive Control Passed (`BLM18AG102SN1D` — `Murata Electronics`):** Exact MPN + manufacturer verification succeeded via `POST /api/v1/product-info/part/details` (`execution_type="ACTUAL_DIGIKEY_REQUEST"`), reusing existing verified identity without persisting DigiKey product payloads (`0` DB writes).
- **Manufacturer-Specific Outcomes (`14` multi-OEM candidate queries across `9` unresolved BOM items):**
  - **`EXACT_MATCH`:** `3` (`M39003/01-2792` / `KEMET`, `CRG0805F10R` / `TE Connectivity`, `CRG0805F130R` / `TE Connectivity`) — **all `auto_approved=False`, `persisted_to_database=False`**.
  - **`ACQUISITION_REVIEW_REQUIRED`:** `1` (`CRG0805F10R` / `NEOHM(JAPAN)`) — acquisition safeguard cleanly rejected automatic equivalence with TE Connectivity while surfacing the relationship for engineering review.
  - **`MANUFACTURER_MISMATCH`:** `1` (`8302401FC` / `AGILENT TECHNOLOGIES`) — legacy manufacturer discrepancy cleanly remained unresolved.
  - **`PARTIAL_MPN_MATCH_ONLY`:** `6` (`M39003/01-2792` / `Vishay`, both `D38999/24MC35PN` Amphenol entries, both `4101-002` CTS/Tusonix entries, and `CWR11FH476KD` / `Vishay` tested interactively in Chrome) — suffix/packaging variants were never collapsed into false exact matches.
  - **`NO_MATCH`:** `3` (`08051A681JA300J` / `Gujarat Poly-Electronics` & `KYOCERA AVX`, `08051C101KA300J` / `Gujarat Poly-Electronics`).
- **Zero Contamination & Full Budget/Security Isolation:** Temporary live servers were stopped, offline mode (`BLOCK_EXTERNAL_APIS=True`, `BLOCK_GEMINI_APIS=True`) was restored on `127.0.0.1:8010`, and full offline regression suites passed (`194` backend tests, `9` frontend unit tests, production Vite build, `0` `oxlint` errors).

---

## 2. Preflight Safety & Configuration Checks

All mandatory preflight verifications passed prior to permitting any outbound DigiKey request:

| Check | Observed Value |
|---|---|
| Pre-live isolated backup created | `industry_100_reverify_phase5a_live_pre.db` (`SHA-256: 8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691`) |
| Dedicated live DB copy | `industry_100_reverify_phase5a_live.db` (`SHA-256: 8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691`) |
| Production DB ([bom_manager.db](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/bom_manager.db)) SHA-256 | `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` |
| Original Excel ([July_Software_04B.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/industry_test_data/July_Software_04B.xlsx)) SHA-256 | `1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa` |
| SQLite `PRAGMA integrity_check` / `foreign_key_check` | `ok` / `[]` (`0` violations) |
| Existing verified mappings | `26 VERIFIED` + `1 DRAFT` (`part_number_mappings`); `0` (`manufacturer_identity_mappings`) |
| Historical Nexar evidence | `21 VERIFIED` rows (`0` DigiKey rows) |
| DigiKey credentials configured | `True` (present via `.env`, never printed or exposed) |
| Locale | `Site=IN`, `Currency=INR`, `Language=en` |
| Persistent storage & PCN flags | `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False` |
| Fail-closed process caps installed (`8011`) | `DIGIKEY_MAX_OAUTH_REQUESTS=2`, `DIGIKEY_MAX_PRODUCT_REQUESTS=15`, `DIGIKEY_BLOCK_PRODUCT_DETAILS=True`, `DIGIKEY_BLOCK_PCN=True`, `BLOCK_GEMINI_APIS=True`, `AI_API_KEY=""` |
| Production `.env` modified | `No` (process-scoped environment variables only) |

---

## 3. Final Sample Composition (`10` Unique BOM Components, `15` Queries)

Every component and selected OEM string was verified directly against `July_Software_04B` (`bom_id=30ef2d6f-7151-4f0e-b591-4264257b39a8`, `1,003` rows):

| # | Sl.No | Component | Target Manufacturer Query | Channel Used | Max Budget |
|---:|---:|---|---|---|---:|
| 1 | 541 | `BLM18AG102SN1D` | `Murata Electronics` (positive control) | `POST /api/v1/product-info/part/details` (`KeywordSearch`) | 1 |
| 2 | 981 | `M39003/01-2792` | `VISHAY SEMICONDUCTORS(FRANCE)` & `KEMET Electronic Cooperation(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` | 2 |
| 3 | 896 | `D38999/24MC35PN` | `AMPHENOL INTERCONNECT INDIA PVT. LTD.(INDIA)` & `AMPHENOL(FRANCE)` | `POST /records/{id}/verify-manufacturer` | 2 |
| 4 | 422 | `4101-002` | `CTS Corporation ( Formarly Tusonix)(UNITED STATES)` & `TUSONIX(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` | 2 |
| 5 | 447 | `CRG0805F10R` | `NEOHM(JAPAN)` & `TYCO ELECTRONICS(SWITZERLAND)` *(dist. `RS COMPONENTS` separated)* | `POST /records/{id}/verify-manufacturer` | 2 |
| 6 | 448 | `CRG0805F130R` | `TYCO ELECTRONICS(SWITZERLAND)` (`TE Connectivity`) | `POST /records/{id}/verify-manufacturer` | 1 |
| 7 | 411 | `08051A681JA300J` | `GUJRAT POLY AVX(INDIA)` & `AVX CORPORATION(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` | 2 |
| 8 | 412 | `08051C101KA300J` | `Gujrat Poly-Electronics Ltd(INDIA)` | `POST /records/{id}/verify-manufacturer` | 1 |
| 9 | 427 | `8302401FC` | `AGILENT TECHNOLOGIES(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` | 1 |
| 10 | 456 | `CWR11FH476KD` | `VISHAY SEMICONDUCTORS(FRANCE)` (`Vishay`) | Chrome UI click (`POST /records/{id}/verify-manufacturer`) | 1 |
| | | **Total** | **10 Unique Components** | **Real Application Endpoints + Live Chrome UI** | **15** |

*(Note: For `CRG0805F130R`, the single permitted request slot tested `TYCO ELECTRONICS(SWITZERLAND)` while `CRG0805F10R` exercised both `NEOHM` and `TYCO ELECTRONICS`.)*

---

## 4. Actual API Request Counts & Outbound Telemetry

Observed from `/api/v1/lifecycle/provider/info` and Dashboard telemetry at completion of the live run:

| Metric | Authorized Ceiling | Actual Observed | Status |
|---|---:|---:|---|
| DigiKey OAuth Requests | `2` | **`1`** | Within budget |
| DigiKey Product Requests (`KeywordSearch`) | `15` | **`15`** (`14` API + `1` UI click) | Exact budget |
| DigiKey `ProductDetails` Requests | `0` | **`0`** | Hard-blocked |
| DigiKey PCN Requests | `0` | **`0`** | Hard-blocked |
| Total Transmitted DigiKey HTTP Calls | `17` | **`16`** (`1` OAuth + `15` Product) | Within budget |
| Retries / Rate-Limit Hits / Auth Failures | `0` | **`0` / `0` / `0`** | Clean |
| Remaining Daily Quota Observed on Dashboard | — | **`954 / 1000`** | Reported cleanly |
| Gemini Requests | `0` | **`0`** | Hard-blocked |
| Nexar Requests | `0` | **`0`** | Decommissioned |
| Automatic Mapping Approvals / New Verified Mappings / Persisted DigiKey Rows | `0` | **`0` / `0` / `0`** | Zero persistence |

---

## 5. Stage 1 — Positive Control Results (`BLM18AG102SN1D`)

- **Endpoint:** `POST /api/v1/product-info/part/details` (`use_product_details_endpoint=false`, `include_pcn=false`) -> **`HTTP 200`** (`1912.8 ms`).
- **Verification Checks Passed in Memory:** `execution_type="ACTUAL_DIGIKEY_REQUEST"`, `source="digikey"`, exact MPN match (`mpn_exact_match=True`), canonical manufacturer match (`manufacturer_matched=True`), transient lifecycle, RoHS, pricing, stock, and datasheet flags populated (`True`), `0` SQLite DigiKey writes, existing `PartNumberMapping` unchanged.
- **Provenance Accuracy:** Counted `1` OAuth + `1` KeywordSearch (`0` ProductDetails).

---

## 6. Manufacturer-Specific Lookup Outcomes (`14` Multi-OEM Queries + `1` Control = `15`)

| # | Stage | Component | Selected OEM | Canonical OEM | Outcome | Candidate Count & Classifications | Elapsed (ms) | Auto-Approved / Persisted | Component Outcome Classification |
|---:|---|---|---|---|---|---|---|---|---|
| 1 | Stage 1 | `BLM18AG102SN1D` | Murata Manufacturing Co Ltd | Murata Electronics | `EXACT_MATCH` | Verified Control (`1` match) | 1912.8 | No / No | Existing identity reconfirmed |
| 2 | Stage 2 | `M39003/01-2792` | `VISHAY SEMICONDUCTORS(FRANCE)` | Vishay | `PARTIAL_MPN_MATCH_ONLY` | `6` (`CLOSE_MATCH: 6`) | 1382.3 | No / No | Unverified candidate discovered |
| 3 | Stage 2 | `M39003/01-2792` | `KEMET Electronic Cooperation(UNITED STATES)` | KEMET | `EXACT_MATCH` | `6` (`EXACT_MATCH: 1`, `CLOSE_MATCH: 5`) | 1259.1 | No / No | Exact OEM candidate discovered |
| 4 | Stage 3 | `D38999/24MC35PN` | `AMPHENOL INTERCONNECT INDIA PVT. LTD.(INDIA)` | AMPHENOL INTERCONNECT INDIA PVT. LTD. | `PARTIAL_MPN_MATCH_ONLY` | `3` (`CLOSE_MATCH: 3`) | 1021.0 | No / No | Multiple plausible / variant candidates |
| 5 | Stage 3 | `D38999/24MC35PN` | `AMPHENOL(FRANCE)` | AMPHENOL | `PARTIAL_MPN_MATCH_ONLY` | `3` (`CLOSE_MATCH: 3`) | 443.1 | No / No | Multiple plausible / variant candidates |
| 6 | Stage 3 | `4101-002` | `CTS Corporation ( Formarly Tusonix)(UNITED STATES)` | CTS Corporation | `PARTIAL_MPN_MATCH_ONLY` | `11` (`CLOSE_MATCH: 4`, `NO_MATCH: 7`) | 1183.3 | No / No | Unverified candidate discovered |
| 7 | Stage 3 | `4101-002` | `TUSONIX(UNITED STATES)` | TUSONIX | `PARTIAL_MPN_MATCH_ONLY` | `11` (`CLOSE_MATCH: 4`, `NO_MATCH: 7`) | 445.3 | No / No | Unverified candidate discovered |
| 8 | Stage 3 | `CRG0805F10R` | `NEOHM(JAPAN)` | NEOHM | `ACQUISITION_REVIEW_REQUIRED` | `1` (`CLOSE_MATCH: 1`, `requires_alias_review: 1`) | 1095.3 | No / No | Unverified candidate (acquisition) |
| 9 | Stage 3 | `CRG0805F10R` | `TYCO ELECTRONICS(SWITZERLAND)` | TE Connectivity | `EXACT_MATCH` | `1` (`EXACT_MATCH: 1`) | 394.6 | No / No | Exact OEM candidate discovered |
| 10 | Stage 3 | `CRG0805F130R` | `TYCO ELECTRONICS(SWITZERLAND)` | TE Connectivity | `EXACT_MATCH` | `1` (`EXACT_MATCH: 1`) | 1071.4 | No / No | Exact OEM candidate discovered |
| 11 | Stage 4 | `08051A681JA300J` | `GUJRAT POLY AVX(INDIA)` | Gujarat Poly-Electronics | `NO_MATCH` | `0` | 695.3 | No / No | No relevant candidate / Company docs req. |
| 12 | Stage 4 | `08051A681JA300J` | `AVX CORPORATION(UNITED STATES)` | KYOCERA AVX | `NO_MATCH` | `0` (`existing: DRAFT`) | 349.2 | No / No | No relevant candidate / Company docs req. |
| 13 | Stage 4 | `08051C101KA300J` | `Gujrat Poly-Electronics Ltd(INDIA)` | Gujarat Poly-Electronics | `NO_MATCH` | `0` | 2164.5 | No / No | No relevant candidate / Company docs req. |
| 14 | Stage 4 | `8302401FC` | `AGILENT TECHNOLOGIES(UNITED STATES)` | AGILENT TECHNOLOGIES | `MANUFACTURER_MISMATCH` | `1` (`CLOSE_MATCH: 1`, `requires_alias_review: 1`) | 956.8 | No / No | Unverified candidate / Company docs req. |
| 15 | UI Stage 4 | `CWR11FH476KD` | `VISHAY SEMICONDUCTORS(FRANCE)` | Vishay | `PARTIAL_MPN_MATCH_ONLY` | `3` (`CLOSE_MATCH: 3`, `requires_alias_review: 3`) | — | No / No | Unverified candidate discovered |

*(Summary Totals across 15 queries: `1` positive control + `14` multi-OEM candidate lookups; `EXACT_MATCH: 3` candidate checks + `1` positive control, `ACQUISITION_REVIEW_REQUIRED: 1`, `MANUFACTURER_MISMATCH: 1`, `PARTIAL_MPN_MATCH_ONLY: 6`, `NO_MATCH: 3`, `VERIFIED_ALIAS: 0`, `MULTIPLE_CANDIDATES: 0`, `PROVIDER_ERROR: 0`, `BLOCKED_OFFLINE: 0`, `EXCLUDED: 0`, `AUTO-APPROVED: 0`.)*

---

## 7. Acquisition & Alias Handling Findings

- **Divisional / Same-Entity Alias Verified:** `TYCO ELECTRONICS(SWITZERLAND)` -> `TE Connectivity` cleanly matched real DigiKey TE Connectivity results on `CRG0805F10R` and `CRG0805F130R` (`EXACT_MATCH`), while remaining unapproved until explicit human review.
- **Acquisition Safeguard Proven Live:** For `CRG0805F10R`, querying `NEOHM(JAPAN)` returned **`ACQUISITION_REVIEW_REQUIRED`** (`requires_alias_review: 1`) rather than auto-approving TE Connectivity ownership. Likewise, `8302401FC` (`AGILENT TECHNOLOGIES`) returned `MANUFACTURER_MISMATCH` (`requires_alias_review: 1`) against legacy/acquired OEM naming without auto-matching.
- **Strict Variant / Suffix Integrity:** `M39003/01-2792` (`Vishay`), `CWR11FH476KD` (`Vishay`), `D38999/24MC35PN` (`Amphenol`), and `4101-002` (`CTS` / `Tusonix`) returned packaging/QPL variants classified safely as `PARTIAL_MPN_MATCH_ONLY` (`CLOSE_MATCH`), proving suffix-level or MIL-grade variants are never collapsed automatically.

---

## 8. Multiple-Manufacturer Isolation Verification

- On `M39003/01-2792`, `KEMET` returned `EXACT_MATCH` (`1` candidate) while `Vishay` on the very same BOM line returned `PARTIAL_MPN_MATCH_ONLY` (`6` variants); neither leaked status onto the other or triggered automatic approval.
- On `CRG0805F10R`, `TYCO ELECTRONICS` (`EXACT_MATCH`) and `NEOHM` (`ACQUISITION_REVIEW_REQUIRED`) evaluated independently on the same BOM line while distributor `RS COMPONENTS` stayed cleanly isolated in `distributors`.
- UI counters and BOM rows stayed unaffected (`RESOLVED` remained `216`; unapproved candidate checks never modified `BOM Results`, `Lifecycle & Supply`, `Compliance`, or `Dashboard`).

---

## 9. Browser Verification (`http://127.0.0.1:5175` -> `http://127.0.0.1:8011`)

Verified authenticated end-to-end as `reverify_tester` (`0` HTTP 500s across `108` requests; `2` expected cache-miss 404s when opening modal for uncached `CWR11FH476KD`):
- **Identity Resolution (`/identity-resolution` -> `CWR11FH476KD`):** Confirmed all `3` OEM cards (`Vishay`, `KEMET`, `KYOCERA AVX`) displayed separately without selecting the first OEM; clicked `Check DigiKey (Candidate Only)` once on `VISHAY SEMICONDUCTORS(FRANCE)` -> `HTTP 200`, UI rendered `Provider Check: PARTIAL_MPN_MATCH_ONLY` and `Auto-approved: No | Persisted: No`; closing modal kept `RESOLVED=216`, `NEEDS MPN MAPPING=390`, `AMBIGUOUS=496`, `MISSING DATA=0`.
- **Dashboard (`/`):** Total BOM Items `1103`, Unique Components `1003`, Verified Mfr Identities `216`, Verified Lifecycle `21 / 1103 (1.9%)`, Historical Nexar `21`, Persisted DB DigiKey `0`, Session Transient DigiKey `0`, API Telemetry `Auth Calls: 1`, `Product Calls: 15`, `Daily Quota: 954 / 1000`.
- **BOM Results (`July_Software_04B` read-only):** Missing quantity stayed `REQ / BUY QTY: Missing`, multi-OEM item remained `AMBIGUOUS` / `Lookup Blocked`, lifecycle `UNAVAILABLE / NOT CACHED`, pricing `Blocked`, zero cross-OEM leak.
- **Lifecycle & Supply / Compliance:** `21 / 1103 (1.9%)` Historical Nexar / `1082 UNKNOWN`; `0 VERIFIED COMPLIANT` / `1103 UNKNOWN / UNVERIFIED` RoHS.
- **Logout & Storage Check:** Signed out cleanly via `Sign Out` -> `Confirm Sign Out` -> `/login` (clearing transient RAM maps in `transientStore.ts` + JWT session). Direct DevTools JS `evaluate_script` storage inspection was blocked by an environment MCP permission deny rule; code inspection confirms [transientStore.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/utils/transientStore.ts) uses strictly RAM `Map`/`Set` structures with zero `localStorage`/`sessionStorage` calls.

---

## 10. Security & Authorization Verification (`Section 11` Hardening)

Added hardening in [identity_resolution.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/identity_resolution.py), [digikey_client.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/digikey_client.py), and [outbound_guard.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/outbound_guard.py), verified offline via synthetic fixtures in [test_phase5a_multi_manufacturer_resolution.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase5a_multi_manufacturer_resolution.py):
- Unauthenticated `verify-manufacturer` rejected (`401`).
- Cross-user BOM access rejected (`404`).
- Manufacturer outside BOM item's permitted candidate set (`_permitted_mfr_keys`) rejected (`400`).
- Custom components blocked from catalog lookup (`400`).
- Non-admin `ACCEPT` (`VERIFIED`) or `REJECT` rejected (`403`).
- Placeholder / short `verification_evidence` (`_is_meaningful_evidence`) rejected (`400`).
- Existing `VERIFIED` identities protected from silent overwrite or downgrade via `ACCEPT`, `REJECT`, `UNRESOLVED`, or `REQUEST_COMPANY_DOCS` (`409`).
- Cross-user mutation of existing global `manufacturer_identity_mappings` records blocked for non-admin users (`403`).
- `PartNumberAlias` verification scoped strictly to matching requested `(raw_pn/queried_mpn, canonical_manufacturer)` — verified alias for `M39003`/`Vishay` cannot authorize `MAX232`/`Maxim`.
- Fail-closed session budget caps block excess OAuth, Product, ProductDetails, and PCN requests before outbound HTTP transmission.

---

## 11. Defects Discovered & Minimal Corrections Applied

1. **Candidate Bypass & Shared Global Table Safeguards (`identity_resolution.py`):** Pre-validation security review found `verify-manufacturer` and `manufacturer-decision` did not enforce membership against the BOM item's parsed/verified OEM list, allowed `UNRESOLVED`/`REQUEST_COMPANY_DOCS` to downgrade an existing `VERIFIED` candidate, allowed non-admins to `REJECT` shared records, and accepted trivial single-word evidence (`"ok"`). Fixed cleanly prior to live execution.
2. **Process-Level Live Budget Cap & Gemini Isolation (`digikey_client.py`, `outbound_guard.py`):** Added fail-closed `DIGIKEY_MAX_OAUTH_REQUESTS`, `DIGIKEY_MAX_PRODUCT_REQUESTS`, `DIGIKEY_BLOCK_PRODUCT_DETAILS`, `DIGIKEY_BLOCK_PCN`, and `BLOCK_GEMINI_APIS` guards so `BLOCK_EXTERNAL_APIS=False` for DigiKey live testing can never trigger Gemini or exceed authorized request limits even under retries or concurrent calls.
3. **No live DigiKey defects encountered:** All 15 live DigiKey calls returned HTTP 200 without transient errors or unhandled exceptions.

---

## 12. Offline Regression, Build & Lint Results (`BLOCK_EXTERNAL_APIS=True`)

- **Backend `pytest -q --tb=short`:** **`194 passed`**, `0 failed`, `0 skipped` (`11.78s`).
- **Frontend Unit Tests (`node --experimental-strip-types --test tests/*.test.mts`):** **`9 passed`**, `0 failed`.
- **Frontend Production Build (`tsc -b && vite build`):** Passed cleanly (`0` errors).
- **Frontend Lint (`oxlint`):** `0` errors (`24` pre-existing warnings).

---

## 13. Original BOM Identity Coverage & 14–15. Blockers / Company Documentation

- **Original 1,003-Component BOM Coverage:** Unchanged at **`215` resolved (`21.4%`) / `788` unresolved (`78.6%`)** — candidate evaluation never artificially increases resolved coverage.
- **Remaining Multi-OEM Blockers & Company Documentation Needed:**
  - Exact OEM/QPL selection & packaging variant confirmation for MIL parts (`M39003/01-2792`, `D38999/24MC35PN`, `CWR11FH476KD`).
  - Company AML / Approved Vendor List mappings for joint-venture / non-DigiKey codes (`08051A681JA300J` `Gujarat Poly-Electronics`, `08051C101KA300J` -> `0` DigiKey matches), legacy brand transitions (`NEOHM`/`TE Connectivity`, `4101-002` `CTS`/`Tusonix`, `8302401FC` `Agilent`/`Avago`/`Broadcom`), and `IPN`-to-`MPN` cross-references for ERP internal numbers (`640` IPNs).

---

## 16–19. Data Retention, Integrity & Final Offline Configuration

- **Data Retention Compliance:** `0` DigiKey payloads persisted to SQLite, Excel, JSON, CSV, or Markdown; `0` DigiKey records written to `part_identity_lifecycle` or `manufacturer_identity_mappings`.
- **Production DB Integrity:** `bom_manager.db` SHA-256 `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` (**Unchanged**).
- **Original Excel Integrity:** `July_Software_04B.xlsx` SHA-256 `1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa` (**Unchanged**).
- **Isolated DB Diff (`industry_100_reverify_phase5a_live.db` pre vs post):** `table_count_diffs = {}` (bit-for-bit identical SHA-256 `8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691`; `PRAGMA integrity_check = ok`, `foreign_key_check = []`).
- **Final Active State:** Temporary live servers (`8011` and `5175`) stopped; application running ONLY in isolated offline mode (`http://127.0.0.1:5174` / `http://127.0.0.1:8010`, `BLOCK_EXTERNAL_APIS=True`, `BLOCK_GEMINI_APIS=True`).

---

## 20. Recommended Phase 5B Implementation Scope (Awaiting Approval)

With Phase 5A offline + live multi-OEM validation verified cleanly:
1. Keep Phase 5A live lookups explicitly user-triggered and review-gated (`Auto-approved: No`, `Persisted: No`).
2. **Phase 5B (Controlled Scope Recommendation):** Implement structured company-provided **IPN-to-MPN & AML bulk mapping import / staging workflow** (highest ROI against the `640` ERP/catalog IPNs and the company's `>= 90%` coverage goal, using zero external API quota) alongside optional controlled **description MPN-clue candidate discovery** (`6` confirmed clues) gated behind the exact same Phase 5A review & admin approval workflow. Do not begin until explicit approval.
