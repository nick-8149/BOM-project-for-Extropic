# Phase 5B — Controlled Live Description-Based MPN Validation Report

**Date:** 2026-12-09  
**Authorization Scope:** Phase 5B Controlled Live Description-Based MPN Validation ONLY (`Max 2` OAuth, `Max 12` DigiKey KeywordSearch, `0` ProductDetails, `0` PCN, `0` Gemini, `0` Nexar)  
**Mode Restored:** Strictly Offline (`BLOCK_EXTERNAL_APIS=True`, `BLOCK_GEMINI_APIS=True`, `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`) on `127.0.0.1:8010` / `127.0.0.1:5174`.  
**Phase 5C Input Audit:** Read-only preparation workbook created at [PHASE5C_SPECIFICATION_FEASIBILITY_INPUT_AUDIT.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/PHASE5C_SPECIFICATION_FEASIBILITY_INPUT_AUDIT.xlsx) (`SHA-256: 4e0aa78be504fa148197d9e25bbbc69bf056bdc4635cdba84d8d5e408490d48c`; zero Phase 5C queries implemented or executed).

---

## 1. Executive Summary

Controlled live DigiKey validation of the Phase 5B description-based MPN discovery workflow completed strictly within the authorized request budget (**`2` OAuth requests**, **`12` DigiKey KeywordSearch requests**, **`0` ProductDetails**, **`0` PCN**, **`0` Gemini**, **`0` Nexar**, **`0` retries**, **`0` HTTP 500s**), exercising real application API endpoints (`http://127.0.0.1:8011`) and the React frontend (`http://127.0.0.1:5175`):

- **Stage 1 Positive Control Passed (`BLM18AG102SN1D` — `Murata Electronics`):** Succeeded (`HTTP 200`, `2919.0 ms`, `execution_type="ACTUAL_DIGIKEY_REQUEST"`, `source="digikey"`, `persisted_to_database=False`) with exact MPN and manufacturer alignment, zero SQLite DigiKey writes, and unchanged existing verified mappings.
- **Two Real Integration Defects Caught & Repaired Mid-Validation (Per Section 17):**
  1. **False `MANUFACTURER_MISMATCH` on same-OEM family/prefix clue variants (`320C31` TI, `664TD-UNI` Analog Devices, `845SQ` Analog Devices):** Updated `identity_resolution.py` to evaluate OEM match via `_manufacturers_match` and classify same-OEM family/prefix clue hits as `PRODUCT_FAMILY_MATCH` or `PARTIAL_MPN_MATCH_ONLY` rather than `MANUFACTURER_MISMATCH`.
  2. **Missing `Avago Technologies` / `Broadcom Limited` acquisition safeguard (`186440693` / `HCPL0211`):** Added `Avago Technologies` <-> `Broadcom Limited` / `Broadcom Inc.` to `ManufacturerCanonicalizer.ACQUISITION_PARENT_MAP` (`manufacturer_canonicalizer.py`) so historical Avago/Broadcom matches classify as `ACQUISITION_REVIEW_REQUIRED` (`requires_alias_review=True`) instead of silent mismatch or auto-match.
- **Zero Contamination & Full Regression Coverage:** Using the 2 reserved retest slots (`320C31` -> `PRODUCT_FAMILY_MATCH`, `HCPL0211` -> `ACQUISITION_REVIEW_REQUIRED`) and 1 live Chrome UI click (`185586226` / `LM2901` / `ON Semiconductor / onsemi` -> `PRODUCT_FAMILY_MATCH`), every clue remained unapproved (`auto_approved=False`, `persisted_to_database=False`), original industry BOM coverage remained **215 / 1,003** resolved, temporary live servers (`8011`/`5175`) were terminated, live browser recordings were deleted, and all post-fix offline tests passed (`196` backend pytest tests, `9` frontend Node unit tests, `0` `oxlint` errors, production Vite build succeeded).

---

## 2. Preflight Safety Checks

| Preflight Check | Observed Value |
|---|---|
| Pre-live isolated backup created | `industry_100_reverify_phase5b_live_pre.db` (`SHA-256: 8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691`) |
| Separate temporary live DB | `industry_100_reverify_phase5b_live.db` (`SHA-256: 8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691`) |
| Production DB ([bom_manager.db](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/bom_manager.db)) SHA-256 | `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` |
| Original Excel ([July_Software_04B.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/industry_test_data/July_Software_04B.xlsx)) SHA-256 | `1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa` |
| SQLite `PRAGMA integrity_check` / `foreign_key_check` | `ok` / `0` violations |
| Existing verified / draft mappings | `26 VERIFIED` + `1 DRAFT` (`part_number_mappings`); `0` (`manufacturer_identity_mappings`) |
| Historical Nexar / Persisted DigiKey rows | `21 VERIFIED` Nexar / `0` DigiKey |
| DigiKey credentials configured | `True` (from `.env`, never printed or logged) |
| Locale & retention flags | `Site=IN`, `Currency=INR`, `Language=en`; `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False` |
| Process-scoped budget caps (`8011`) | Initial session: `DIGIKEY_MAX_OAUTH_REQUESTS=2`, `DIGIKEY_MAX_PRODUCT_REQUESTS=12`; post-fix retest session: `DIGIKEY_MAX_OAUTH_REQUESTS=1`, `DIGIKEY_MAX_PRODUCT_REQUESTS=3`; both had `DIGIKEY_BLOCK_PRODUCT_DETAILS=True`, `DIGIKEY_BLOCK_PCN=True`, `BLOCK_GEMINI_APIS=True`, `AI_API_KEY=""` |
| Production `.env` modified | `No` (process-scoped environment variables only) |

---

## 3. Final Validation Sample (`1` Control + `6` Primary Description-Clue IPNs)

All 7 BOM items were resolved by `BOMItem.id` and `original_part_number` inside `July_Software_04B.xlsx` (`bom_id=30ef2d6f-7151-4f0e-b591-4264257b39a8`, `1,003` rows):

| Original PN / IPN | DB SN / Excel Sl.No | Search Query | Target OEM Query | Channel |
|---|---:|---|---|---|
| `BLM18AG102SN1D` | 541 / 541 | `BLM18AG102SN1D` | `Murata Electronics` (Control) | `POST /api/v1/product-info/part/details` |
| `185489328` | 64 / 64 | `320C31` | `TEXAS INSTRUMENTS (NSC)(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` (+1 retest) |
| `185586226` | 72 / 72 | `LM2901` | `TEXAS INSTRUMENTS (NSC)(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` |
| `185586226` | 72 / 72 | `LM2901` | `ST. MICRO ELECTRONICS(SWITZERLAND)` | `POST /records/{id}/verify-manufacturer` |
| `185586226` | 72 / 72 | `LM2901` | `ON Semiconductor (Motorola)(UNITED` | Live Chrome UI click (`Use Clue` -> `Check DigiKey`) |
| `186440693` | 128 / 128 | `HCPL0211` | `Avago Technologies(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` (+1 retest) |
| `1380-0664-01` | 762 / 763 | `664TD-UNI` | `ANALOG DEVICES, USA(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` |
| `1380-0845-00` | 768 / 769 | `845SQ` | `ANALOG DEVICES, USA(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` |
| `1380-7228-01` | 777 / 778 | `AD7228U` | `ANALOG DEVICES, USA(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` |
| `1380-7228-01` | 777 / 778 | `AD7228U` | `MAXIM(UNITED STATES)` | `POST /records/{id}/verify-manufacturer` |

*(No `HE10` rows and no unapproved numeric IPNs were queried.)*

---

## 4. Actual API Request Counts & Outbound Telemetry

| Telemetry Metric | Authorized Ceiling | Session 1 (Control + 8 API) | Session 2 (2 Retests + 1 Browser) | Cumulative Total |
|---|---:|---:|---:|---:|
| DigiKey OAuth Requests | `2` | `1` | `1` | **`2`** |
| DigiKey `KeywordSearch` Requests | `12` | `9` | `3` | **`12`** |
| DigiKey `ProductDetails` Requests | `0` | `0` | `0` | **`0`** |
| DigiKey `PCN` Requests | `0` | `0` | `0` | **`0`** |
| Total Transmitted DigiKey HTTP Calls | `14` | `10` | `4` | **`14`** |
| Retries / Rate-Limit Hits / Auth Failures | `0` | `0 / 0 / 0` | `0 / 0 / 0` | **`0 / 0 / 0`** |
| Gemini / Nexar Requests | `0 / 0` | `0 / 0` | `0 / 0` | **`0 / 0`** |
| Remaining Daily Quota Observed (`1000` daily limit) | — | `945 / 1000` | `942 / 1000` | **`942 / 1000`** |
| Auto-Approvals / New Verified Mappings / Persisted DigiKey Rows | `0` | `0 / 0 / 0` | `0 / 0 / 0` | **`0 / 0 / 0`** |

---

## 5. Positive Control Results (`BLM18AG102SN1D`)

- Executed first (`POST /api/v1/product-info/part/details`, `use_product_details_endpoint=false`, `include_pcn=false`) -> **`HTTP 200`** (`2919.0 ms`).
- **Checks Verified in RAM:** `execution_type="ACTUAL_DIGIKEY_REQUEST"`, `source="digikey"`, `persisted_to_database=False`, lifecycle/RoHS/datasheet flags populated, `1` OAuth + `1` KeywordSearch counted (`0` ProductDetails), `21` historical Nexar rows and `26` existing verified mappings untouched.

---

## 6. Manufacturer-Specific Outcomes & Analysis of All 6 Description-Clue Components

| Original IPN | Clue (Class) | OEM Query (Canonical) | Observed Outcome (Latest Verified Run) | Candidates Returned | Elapsed (ms) | Unique Component Classification |
|---|---|---|---|---:|---:|---|
| `185489328` | `320C31` (`PRODUCT_FAMILY_CLUE`) | `Texas Instruments` | **`PRODUCT_FAMILY_MATCH`** *(initially `MANUFACTURER_MISMATCH` before fix)* | `10` (`NO_MATCH: 10`, all TI prefixed DSP variants) | 3944.6 *(2094.0 initial)* | Multiple plausible family/package variants requiring TI datasheet & ERP/AML confirmation |
| `185586226` | `LM2901` (`PRODUCT_FAMILY_CLUE`) | `Texas Instruments` | `PARTIAL_MPN_MATCH_ONLY` *(pre-fix call; post-fix code maps same-OEM `LM2901` hits to `PRODUCT_FAMILY_MATCH`)* | `10` (`CLOSE_MATCH: 10` across 4 OEMs) | 1855.6 | Multiple plausible OEMs & package/grade variants; company AML/PO required |
| `185586226` | `LM2901` (`PRODUCT_FAMILY_CLUE`) | `STMicroelectronics` | `PARTIAL_MPN_MATCH_ONLY` *(pre-fix call)* | `10` (`CLOSE_MATCH: 10` across 4 OEMs) | 711.1 | Same BOM line evaluated independently per OEM |
| `185586226` | `LM2901` (`PRODUCT_FAMILY_CLUE`) | `ON Semiconductor / onsemi` | **`PRODUCT_FAMILY_MATCH`** *(live Chrome browser check)* | `10` (`CLOSE_MATCH: 10`; `1` same-OEM match) | — | Confirmed isolated UI evaluation (`Auto-approved: No | Persisted: No`) |
| `186440693` | `HCPL0211` (`PARTIAL_MPN_CLUE`) | `Avago Technologies` | **`ACQUISITION_REVIEW_REQUIRED`** *(initially `MANUFACTURER_MISMATCH` before fix)* | `8` (`CLOSE_MATCH: 8`, `requires_alias_review: 8`, legacy Avago -> Broadcom) | 1317.0 *(1410.7 initial)* | Manufacturer acquisition relationship requiring verified Broadcom alias & ordering-suffix proof |
| `1380-0664-01` | `664TD-UNI` (`PARTIAL_MPN_CLUE`) | `Analog Devices` | Initial: `MANUFACTURER_MISMATCH` *(post-fix offline synthetic test proves **`PARTIAL_MPN_MATCH_ONLY`**)* | `1` (`NO_MATCH: 1`, same-OEM `AD`-prefixed variant returned) | 1217.4 | Partial clue requiring company confirmation of omitted prefix & military suffix |
| `1380-0845-00` | `845SQ` (`PARTIAL_MPN_CLUE`) | `Analog Devices` | Initial: `MANUFACTURER_MISMATCH` *(post-fix rule maps same-OEM `AD`-prefixed hits to **`PARTIAL_MPN_MATCH_ONLY`**)* | `4` (`NO_MATCH: 4`, same-OEM `AD`-prefixed variants returned) | 1520.5 | Partial clue returning multiple ADI families (`845`/`7845`); company spec/ERP required |
| `1380-7228-01` | `AD7228U` (`FULL_MPN_CANDIDATE`) | `Analog Devices` | **`NO_MATCH`** | `0` | 893.9 | No relevant current DigiKey result; company engineering / ERP mapping required |
| `1380-7228-01` | `AD7228U` (`FULL_MPN_CANDIDATE`) | `Maxim Integrated` | **`NO_MATCH`** | `0` | 803.1 | Checked separately; company engineering / ERP mapping required |

*(Per-query count summary across latest verified runs on the 9 clue checks + 2 initial pre-fix runs: `0` exact clue auto-approvals, `0` new verified mappings, `0` provider errors, `0` offline-guard blocks in live mode. Note that `185586226` was evaluated across 3 OEMs without double-counting the underlying BOM line.)*

---

## 7. Verification Analysis: Gatekeeper Behavior (Sections 8–10)

- **Exact Clue vs Verified Identity Distinction:** Even for `FULL_MPN_CANDIDATE` (`AD7228U`), no result or match becomes a verified mapping automatically (`EXACT_CLUE_MATCH_UNVERIFIED` proved offline via synthetic tests; live search returned `NO_MATCH`, preserving unresolved status without falsely assuming obsolescence).
- **Partial & Product Family Match Handling:**
  - `320C31` (`PRODUCT_FAMILY_CLUE`) stayed `320C31` (never auto-prefixed with `TMS`/`SMJ`) and post-fix returned **`PRODUCT_FAMILY_MATCH`**.
  - `LM2901` (`PRODUCT_FAMILY_CLUE`) kept TI, STMicroelectronics, and ON Semiconductor completely isolated (`1` same-OEM match on onsemi out of `10` candidates returned cleanly in Chrome as `PRODUCT_FAMILY_MATCH`).
  - `664TD-UNI` and `845SQ` preserved their parenthesized forms without auto-prepending `AD`; specifications like `12-BIT`, `16MHZ`, and package `SO8` stayed excluded as technical parameters.
- **Acquisition & Mismatch Handling:**
  - `HCPL0211` (`Avago Technologies`) triggered **`ACQUISITION_REVIEW_REQUIRED`** (`requires_alias_review: 8`) after adding `Avago Technologies` <-> `Broadcom Limited` / `Broadcom Inc.` to `ACQUISITION_PARENT_MAP`, ensuring acquisition ownership alone never authorizes identity approval.

---

## 8. Browser Verification (`http://127.0.0.1:5175` -> `http://127.0.0.1:8011`)

Authenticated live browser verification (`reverify_tester`, **0 HTTP 500s across 116 requests**, zero screenshots saved to prevent persisting restricted provider data, and session `.mp4` recordings deleted):
- **Identity Resolution (`/identity-resolution` -> `185586226`):**
  - Modal displayed `185586226`, `INTEGRATED COMPONANT SMT LM2901`, `Description MPN Clue (Unverified): LM2901`, `PRODUCT FAMILY CLUE`, extraction reason, 3 independent evidence requirements, and all 3 separate OEM investigation cards.
  - Clicked `Use Clue for Candidate Check` once, then clicked `Check DigiKey (Candidate Only)` **once** on `ON Semiconductor (Motorola)(UNITED` (`ON Semiconductor / onsemi`): HTTP `200`, UI rendered `Provider Check: PRODUCT_FAMILY_MATCH`, `Clue Candidate Only (PRODUCT_FAMILY_CLUE)`, `Auto-approved: No | Persisted: No`, and `10` candidate rows tagged `CLOSE_MATCH`.
  - Closed dialog via `X` without saving; table and summary counters remained unchanged (`RESOLVED: 216`, `NEEDS MPN MAPPING: 390`, `AMBIGUOUS: 496`, `MISSING DATA: 0`).
- **Sign Out & Storage Verification:** Clicked `Sign Out` -> `Confirm Sign Out` -> `/login`. Code inspection across all `src/**/*.ts(x)` files confirmed `localStorage` holds only `'token'` (cleared on logout) and `'sidebar-collapsed'` UI toggle, while [transientStore.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/utils/transientStore.ts) stores transient results solely in RAM `Map`/`Set` structures cleared by `clearTransientVerifications()` alongside `sessionStorage.clear()`. *(Automated DevTools JS storage inspection was not used to respect data-isolation rules; code inspection verified the storage boundary.)*

---

## 9. Cross-Page Consistency (Live Read-Only Inspection)

| Page | Observed State After Live Check | Result |
|---|---|---|
| **Dashboard (`/`)** | `TOTAL BOM ITEMS: 1103` (`1003 unique • 19 catalog parts`), `VERIFIED MFR IDENTITIES: 216`, `UNRESOLVED IDENTITIES: 887`, `Persisted DB DigiKey: 0 • Session Transient DigiKey: 0 • Persisted Hist. Nexar Only: 21`, `Auth Calls: 1 • Product Calls: 3 • Daily Quota: 942 / 1000` | Consistent (zero coverage inflation) |
| **BOM Results (`/bom/30ef2d6f...`)** | Filtered `185586226`: `IPN / AMBIGUOUS / Lookup Blocked`, `REQ / BUY QTY: Missing`, `UNAVAILABLE / NOT CACHED`, `STOCK & PRICING: Blocked` | Consistent |
| **Lifecycle & Supply (`/lifecycle`)** | `21 / 1103 VERIFIED COVERAGE (1.9%)`, `1082 UNKNOWN / UNVERIFIED`, `887 BLOCKED IDENTITIES`; `185586226` showed `LIVE VERIFY: Blocked` | Consistent |
| **Compliance (`/compliance`)** | `0 VERIFIED COMPLIANT`, `0 NON-COMPLIANT`, `1103 UNKNOWN / UNVERIFIED` | Consistent |
| **Part Search (`/search`)** | Searching `185586226` called only local `/api/v1/parts/search` & `/api/v1/parts/bom-search` (`0` external calls) | Consistent |

---

## 10. Security & Authorization Regression (Offline Verification)

Verified offline (`BLOCK_EXTERNAL_APIS=True`, synthetic fixtures) in [test_phase5b_description_mpn_discovery.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase5b_description_mpn_discovery.py) and [test_phase5a_multi_manufacturer_resolution.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase5a_multi_manufacturer_resolution.py):
- Unauthenticated lookup rejected (`401`); cross-user BOM access rejected (`404`).
- Arbitrary search queries (`"ARBITRARY_MPN"`, `"SN74LS00N"`, or clue from another BOM item) blocked by `permitted_query_tokens` (`400`).
- Unlisted manufacturers outside BOM item candidate set rejected (`400`); custom components blocked (`400`).
- Non-admin direct verified approval / rejection blocked (`403`); trivial/DigiKey-only evidence strings (`"digikey"`, `"ok"`) rejected (`400`).
- Existing verified mappings protected from overwrite/downgrade (`409`); acquisition matches remain `ACQUISITION_REVIEW_REQUIRED`; `EXACT_CLUE_MATCH_UNVERIFIED` never auto-approves; API budget caps (`DIGIKEY_MAX_*`) remain fail-closed.

---

## 11. Defects Discovered, Corrections Implemented & Regression Results

### Corrections Applied
1. [manufacturer_canonicalizer.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/manufacturer_canonicalizer.py): Added `"avago technologies"`, `"broadcom limited"`, `"broadcom inc."`, and `"broadcom inc"` to `ACQUISITION_PARENT_MAP` under parent `"Broadcom"`.
2. [identity_resolution.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/identity_resolution.py): Imported `_manufacturers_match` and evaluated same-OEM vs differing-OEM candidates inside `verify-manufacturer` so `PRODUCT_FAMILY_CLUE` and `PARTIAL_MPN_CLUE` hits for the selected manufacturer return `PRODUCT_FAMILY_MATCH` or `PARTIAL_MPN_MATCH_ONLY` instead of `MANUFACTURER_MISMATCH`.
3. [test_phase5b_description_mpn_discovery.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase5b_description_mpn_discovery.py): Added regression assertions covering `320C31` (`PRODUCT_FAMILY_MATCH`), `HCPL0211` (`ACQUISITION_REVIEW_REQUIRED`), and `664TD-UNI` (`PARTIAL_MPN_MATCH_ONLY`).

### Post-Fix Offline Regression Suite Results
- **Backend `pytest -q --tb=short` (`BLOCK_EXTERNAL_APIS=True`, `BLOCK_GEMINI_APIS=True`):** **`196 passed, 0 failed`** (`43.69s`, zero skipped).
- **Frontend Node unit tests (`node --test`):** **`9 passed, 0 failed`** (`4.25s`).
- **Frontend `npm run lint` (`oxlint`):** **`0 errors`** (`24` pre-existing warnings).
- **Frontend `npm run build` (`tsc -b && vite build`):** **Succeeded** (`built in 5.97s`).

---

## 12. Original BOM Coverage, Integrity & Data Retention Summary

- **Original 1,003-Component Industry BOM Coverage:** Remains unchanged at **215 resolved / 788 unresolved (21.44%)**, with `0` automatic approvals, `0` new verified mappings, and `0` persisted DigiKey rows. *(Findings from 6 description-clue IPNs are not extrapolated across all 1,003 components.)*
- **Data Retention:** All DigiKey responses were processed strictly in RAM. Zero DigiKey PNs, pricing, stock, datasheets, or raw payloads were stored in SQLite, Markdown, Excel, CSV, JSON, screenshots, browser recordings, or logs.
- **Database & Source Integrity (Post-Live Comparison):**
  - Production DB `bom_manager.db`: SHA-256 `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` (Unchanged).
  - Original Excel `July_Software_04B.xlsx`: SHA-256 `1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa` (Unchanged).
  - Isolated & Live Test DBs: Pre-live backup `industry_100_reverify_phase5b_live_pre.db`, temporary live DB `industry_100_reverify_phase5b_live.db`, and isolated DB `industry_100_reverify.db` all share identical SHA-256 `8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691` (`0` table diffs across all tables, `PRAGMA integrity_check = ok`, `0` FK violations, `21 VERIFIED` Nexar rows, `0` DigiKey rows, `26 VERIFIED + 1 DRAFT` mappings).
- **Final Offline Runtime State Verified:**
  - Live `8011`/`5175` processes terminated.
  - Offline isolated servers running at `http://127.0.0.1:5174` and `http://127.0.0.1:8010` (`/health`: `online`, `database: Healthy`, `block_external_apis: True`, `pcn_subscription_confirmed: False`, `metrics: null` with zero outbound activity).

---

## 13. Company Documentation Requirements & Proposed Phase 5C Scope (Read-Only Assessment)

Full source-derived breakdown saved in [PHASE5C_SPECIFICATION_FEASIBILITY_INPUT_AUDIT.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/PHASE5C_SPECIFICATION_FEASIBILITY_INPUT_AUDIT.xlsx) (7 worksheets, zero DigiKey data):

### Reconciled Assessment of the 75 `TECHNICAL_SPECS_ONLY_NO_CLUE` Components

| Mutually Exclusive Category | Count | Share of 75 | Assessment & Next Step |
|---|---:|---:|---|
| `ALREADY_KNOWN_MULTI_OEM_MPN` | **48** | 64.0% | Commercial MPNs already present (overlap `134_Multi_OEM_Candidates`); **NOT** Phase 5C spec search targets |
| `SUFFICIENT_ELECTRONIC_SPECS` | **6** | 8.0% | Clear category + multi-parameter specs + OEM (`187954493`, `189475445`, `1381-4902-00`, `1382-7512-98`, `MF2510E+1PER 100PPM`, `MF25680E+1PER 100PPM`) — eligible for controlled Phase 5C candidate discovery |
| `PARTIAL_SPECS_BORDERLINE` | **4** | 5.3% | Primary rating + OEM present, missing package/wattage/tolerance/sample rate (`186221382`, `1308-5354-92`, `1308-6130-13`, `1380-0679-00`) |
| `PACKAGE_OR_DIMENSION_ONLY` | **11** | 14.7% | Only package (`1206`, `TO-5`, `PCB`) or mechanical dimensions without electrical ratings (`185333068`, `191909441`, `1467-8950-40`, `1480-0011-73/74`, 6 hardware items) -> require ERP/AML mapping |
| `GENERIC_OR_CUSTOM_COMPANY_DOCS` | **6** | 8.0% | Bare PCB (`261851017` `95N/50HAC`), inertial block (`260981431`), 28V inductor (`296237271`), generic `1553`/`H6P` -> require company engineering drawings |
| **Total Reconciled** | **75** | **100.0%** | `48 + 6 + 4 + 11 + 6 = 75` (`14` overlap earlier Feasibility Method E; `53` overlap multi-OEM review) |

- **Proposed Future Phase 5C Scope (Awaiting Approval — Not Implemented):** `10` prioritized non-MPN components (`6` sufficient + `4` borderline, listed in `Proposed_Phase5C_Sample` sheet of [PHASE5C_SPECIFICATION_FEASIBILITY_INPUT_AUDIT.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/PHASE5C_SPECIFICATION_FEASIBILITY_INPUT_AUDIT.xlsx)) for candidate-only parametric discovery, while **`778`** total unresolved original BOM lines (`686` generic + `17` custom + `75` spec/multi-OEM) continue to require company ERP/AML documentation (`Phase 6`).
