# Existing BOM Application Repair Report — DigiKey and IPN/MPN Resolution

**Date:** 2026-12-08  
**Isolated Database:** `industry_100_reverify.db` (`2` uploaded BOMs for `reverify_tester`: `July_Software_04B` `1,003` lines + `July_Software_04B_first100_reverify` `100` lines = `1,103` total BOM lines; `1,003` unique components)  
**Pre-Repair Isolated Backup:** `industry_100_reverify.backup_pre_repair.db` (`07DB4FABA771484F6BB548886CFD9E1BF2A51522DFE324368DE6AB3E204F64BC`)  
**Production Database SHA-256 (Verified Restored & Untouched):** `27C0890D4DB7882DF63490A8D3EA93AA5D8BA0C224FE719B9403235D5F1A5D62`  
**Original Excel `July_Software_04B.xlsx` SHA-256 (Untouched):** `1158196AA134D5753F5ABA20558E26E0DCD85856DB8924FF377911C0AE8D13FA`

---

## 1. Actual Root Causes

1. **DigiKey Live Verification & Historical Nexar Short-Circuiting:**
   - `GET /api/v1/lifecycle/{internal_part_number}` (used by `LifecycleStatusCard.tsx`) is DB read-only and returns cached historical `nexar` rows dated `2026-09-24` without invoking DigiKey.
   - `BOMResultsPage.tsx`, `LifecyclePage.tsx`, `PartSearchPage.tsx`, and `LifecycleStatusCard.tsx` lacked a per-component action button wired to the existing single-part `POST /api/v1/product-info/part/details` endpoint for resolved MPNs (especially unmatched local-catalog rows like `SN54LS374J` and `BLM18AG102SN1D`, which have `matched_part_id = None` and therefore no `/parts/{partId}` page).
   - `BOMResultsPage.tsx` also ignored `lifecycleResult.transient_lifecycles` returned by `POST /api/v1/lifecycle/batch/{bomId}` when `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, re-fetching SQLite `/items` which still contained only historical Nexar/unverified rows.
   - Single-component lookup requests (`PartDetailPage.tsx`) defaulted to `use_product_details_endpoint=True`, whereas `/products/v4/search/keyword` (`use_product_details_endpoint=False`) resolves MPN+Manufacturer reliably in one call without requiring a DigiKey Product Number (`DKPN`).
2. **Manufacturer Parsing & Canonicalization Defects Blocking DigiKey Matching:**
   - `ManufacturerParser.parse()` split `,ANALOG DEVICES, USA(UNITED STATES)` and similar comma-location strings into `['ANALOG DEVICES', 'USA(UNITED STATES)']` (`57` false `'USA(UNITED STATES)'` tokens), wrongly marking valid single-OEM components as `AMBIGUOUS`. It also left embedded Excel `\n` newlines uncollapsed.
   - `ManufacturerCanonicalizer.KNOWN_ALIASES` contained only `4` entries and did not strip trailing `(UNITED STATES)` / `(COUNTRY)` suffixes or map `"TEXAS INSTRUMENTS (NSC)(UNITED STATES)"` -> `"Texas Instruments"` or `"Murata"` -> `"Murata Electronics"`. Consequently, DigiKey's strict `_manufacturers_match()` rejected both `SN54LS374J` (`"TEXAS INSTRUMENTS (NSC)(UNITED STATES)"` vs `"Texas Instruments"`) and `BLM18AG102SN1D` (`"Murata"` vs `"Murata Electronics"`).
3. **IPN / MPN Classification Errors (`PartClassifier`):**
   - Naive regex `^[A-Z0-9][A-Z0-9\-\/\.]{4,}$` classified `229` unique internal 4-4-2 company numbers (`0324-0475-02`, `1440-0025-09`, etc.) and `9`-digit drawing/rev IPNs (`260947968-B`, `262172829-00`) as `MPN`, marking many eligible for DigiKey lookup despite being internal ERP codes.
   - Conversely, valid MPNs containing ERP whitespace/formatting (`MAX 232MJE`, `CY37064P44 -154JI`, `JAN 1N4148UR-1`, `JAN 1N5811`, `M572T33_14.7456-1/-40+85`) and IPNs with issue suffixes (`185289070                                        I`, `4530 119 101 66`) were misbucketed as `AMBIGUOUS`.
4. **Application Bugs (`bom.py`, `lifecycle.py`, `dashboard.py`, `identity_resolution.py`, `product_info.py`):**
   - `GET /api/v1/bom/{bom_id}/items` had default `limit=250`, truncating the `1,003`-line BOM in `BOMResultsPage`.
   - `GET /api/v1/lifecycle/bom-summary` double-counted `3` verified Nexar records with `lifecycle_status='UNKNOWN'` (`DS26LS32MJ`, `LM139AE/883QS`, `IDT54FCT162245CTEB`) into both `verified_count` (`21`) and `unknown_unverified_count` (`1,085`), yielding `21 + 1,085 = 1,106` against `1,103` total lines.
   - `N+1` performance bottlenecks: `dashboard.py` executed `1,103` sequential `RiskAssessment` queries in `recent_boms` plus `1,103` `PartNumberMapping` queries via `IdentityResolver.resolve()`; `identity_resolution.py` (`/summary` & `/records`), `lifecycle.py`, and `bom.py` executed another `1,103` `PartNumberMapping` queries each.
   - `dashboard.py` computed `provenance` over the global `part_identity_lifecycle` table (mixing admin rows with user BOM metrics) and omitted `outbound_guard` telemetry.
   - `POST /api/v1/product-info/part/details` lacked optional `quantity_missing` / `bom_item_id` handling, forcing `required_quantity=1` from frontend clients on BOM rows whose quantity was `None`.

---

## 2. Existing Functionality Repaired

- **Identity Engine:** Fixed `ManufacturerParser` comma-suffix merging and whitespace/newline normalization; upgraded `ManufacturerCanonicalizer` with country suffix stripping and verified OEM aliases (including `Texas Instruments`, `Murata Electronics`, `Vishay`, `Analog Devices`, `Renesas`, `TE Connectivity`, `KEMET`, `KYOCERA AVX`, `Microchip Technology`, `STMicroelectronics`, `Molex`, `Nexperia`, `3M`); tightened `PartClassifier` (`IPN` vs `MPN` + `normalize_mpn_token()` + unverified `extract_mpn_clue()`); added `preloaded_mappings` support to `IdentityResolver.resolve()`.
- **Backend Performance & Consistency:** Eliminated `N+1` `PartNumberMapping` and `RiskAssessment` queries across `dashboard.py`, `identity_resolution.py`, `lifecycle.py`, `bom.py`, `parts.py`, and `product_info.py`; removed `limit=250` truncation (`limit=2000` default) in `bom.py`; fixed the `21 + 1085 = 1106` double count in `lifecycle.py` (`21 + 1082 = 1103`); scoped dashboard `provenance` to user BOM items and included `outbound_guard`.
- **Single-Component Live DigiKey Verification & Transient RAM Flow:** Added per-row `Verify DigiKey` / `Verify Live via DigiKey V4` actions using `POST /api/v1/product-info/part/details` (`use_product_details_endpoint: false`, `quantity_missing: item.quantity === null`) in `BOMResultsPage.tsx`, `LifecyclePage.tsx`, `PartSearchPage.tsx`, and `LifecycleStatusCard.tsx` (`IdentityActionDialog.tsx`), plus RAM-only session state sharing (`identityClient.ts`, cleared on logout, zero `localStorage`/`sessionStorage`/SQLite persistence) reflected across `BOM Results`, `Lifecycle & EOL`, `Compliance`, `Part Search`, `Identity Resolution`, `Dashboard`, and transient `Risk Assessment`.
- **Test Isolation Hardening:** Fixed `tests/test_phase8c_product_information.py` dependency override cleanup (`prev_overrides` restore instead of `.clear()`) so `conftest.py`'s `get_db` override stays intact across all test orderings.

---

## 3. Files Modified

- **Backend:**
  - [manufacturer_parser.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/manufacturer_parser.py)
  - [manufacturer_canonicalizer.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/manufacturer_canonicalizer.py)
  - [part_classifier.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/part_classifier.py)
  - [resolver.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/resolver.py)
  - [identity_resolution.py (schema)](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/schemas/identity_resolution.py) & [identity_resolution.py (endpoint)](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/identity_resolution.py)
  - [bom.py (schema)](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/schemas/bom.py) & [bom.py (endpoint)](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/bom.py)
  - [lifecycle.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/lifecycle.py)
  - [dashboard.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/dashboard.py)
  - [parts.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/parts.py)
  - [product_info.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/product_info.py)
  - [risk_engine.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/risk_engine.py)
  - [test_industry_100_acceptance.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_industry_100_acceptance.py), [test_industry_bom_integration_repair.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_industry_bom_integration_repair.py), [test_phase8c_product_information.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase8c_product_information.py)
- **Frontend:**
  - [identityClient.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/api/identityClient.ts) & [AuthContext.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/context/AuthContext.tsx)
  - [IdentityActionDialog.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/IdentityResolution/IdentityActionDialog.tsx) & [LifecycleStatusCard.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/Lifecycle/LifecycleStatusCard.tsx)
  - [BOMResultsPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/BOMResultsPage.tsx), [LifecyclePage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/LifecyclePage.tsx), [CompliancePage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/CompliancePage.tsx), [PartSearchPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/PartSearchPage.tsx), [IdentityResolutionPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/IdentityResolutionPage.tsx), [DashboardPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/DashboardPage.tsx), [PartDetailPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/PartDetailPage.tsx)

---

## 4. Controlled Live DigiKey Verification Evidence

Budget strictly respected: **2 OAuth calls**, **4 Product calls**, **0 Gemini calls**, **0 Nexar calls**, **0 bulk requests**. Daily quota observed: `998 / 1000` -> `996 / 1000`.

1. **`LM358P` (`Texas Instruments`) — API Verification (`POST /api/v1/product-info/part/details`) -> `HTTP 200 OK`:**
   - **DigiKey Part Number:** `296-1395-5-ND` | **MPN:** `LM358P` | **Manufacturer:** `Texas Instruments`
   - **Lifecycle:** `ACTIVE` (Raw: `Active`), EOL / LTB dates: `null` (not provided)
   - **Stock & Pricing:** `OUT_OF_STOCK` (`0`), `31.39 INR`
   - **RoHS & Links:** `ROHS3 Compliant`, Datasheet `https://www.ti.com/general/docs/suppproductinfo.tsp?distId=10&gotoUrl=https%3A%2F%2Fwww.ti.com%2Flit%2Fgpn%2Flm358`, Product URL `https://www.digikey.in/en/products/detail/texas-instruments/LM358P/277042`
   - **Execution / Persistence:** `ACTUAL_DIGIKEY_REQUEST` (`keyword_search`), retrieved `2026-12-08T16:56:30.388926+00:00`, **0** DigiKey rows stored in SQLite.
2. **`SN54LS374J` (`Texas Instruments`) — API Verification -> `HTTP 404`:**
   - Normalized manufacturer (`TEXAS INSTRUMENTS (NSC)(UNITED STATES)` -> `Texas Instruments`) unlocked lookup (`identity_lookup_allowed=True`) and transmitted 1 DigiKey API request (`Site: IN`).
   - DigiKey V4 returned no exact catalog match (`HTTP 404: No verified exact DigiKey match found for this component.`) rather than stale Nexar `2026-09-24` masquerading as live DigiKey. Historical Nexar (`ACTIVE`, `2026-09-24`) remains preserved in SQLite.
3. **`BLM18AG102SN1D` (`Murata Electronics`) — Live Browser UI Verification (`BOM Results` -> `Verify DigiKey`) -> `HTTP 200 OK`:**
   - **DigiKey Part Number:** `490-1015-1-ND` | **MPN:** `BLM18AG102SN1D` | **Manufacturer:** `Murata Electronics` (`Unmatched` in local `parts` catalog — verified without catalog dependency)
   - **Lifecycle:** `ACTIVE` • `DIGIKEY` • `VERIFIED` • `FRESH` • `LIVE API` (`2026-12-08 17:24 UTC`); Raw `Active`, EOL/LTB `Not provided by DigiKey V4`
   - **Stock & Pricing:** `In Stock (1948870)`, `Cost N/A (No Qty)` / `BOM quantity missing — line not priced (not assumed as 1)` (Cut Tape MOQ 1 at `12.36 INR`, Tape & Reel MOQ 4000 at `3.0744 INR`)
   - **RoHS, Specs & Links:** `ROHS3 Compliant`, `MSL 1 (Unlimited)`, `11` technical parameters expanded in UI, Datasheet `https://pim.murata.com/asset/pim4/ferriteBeadInductortypefilter/ENFA0003_PDF_FERRITEBEADINDUCTORTYPEFILTER?lastModifiedDatetime=20250707190934`, Product URL `https://www.digikey.in/en/products/detail/murata-electronics/BLM18AG102SN1D/584226`, Transient Risk `35 (Low)`.
   - **Cross-Page RAM Transient Flow Verified:** Navigated via sidebar to `/lifecycle` (`DigiKey V4 (Transient Live)`), `/compliance` (`1 VERIFIED COMPLIANT` — `DigiKey V4 (ROHS3 Compliant) — Transient Session Only`), and `/` Dashboard (`DB DigiKey: 0 • Session Transient DigiKey: 1 • Historical Nexar: 21`, `Auth Calls: 1 • Product Calls: 1`).

---

## 5. Before-and-After Identity Resolution Counts (`1,103` BOM Lines)

| Metric | Before Repair | After Repair | Change |
|---|---:|---:|---:|
| **Total BOM Lines (`reverify_tester`)** | 1,103 | 1,103 | 0 |
| **PartClassifier — `IPN`** | 504 | 739 | +235 |
| **PartClassifier — `MPN`** | 584 | 358 | -226 |
| **PartClassifier — `AMBIGUOUS`** | 15 | 6 | -9 |
| **Identity — `RESOLVED`** | 310 | 209 | -101 |
| **Identity — Unresolved Total** | 793 | 894 | +101 |
| └ **`REQUIRES_MPN_MAPPING`** | — | 322 | — |
| └ **`AMBIGUOUS`** | — | 572 | — |
| └ **`MISSING_DATA`** | 0 | 0 | 0 |

---

## 6. Incorrectly Classified Components Corrected

- **+235 IPN lines moved from `MPN`/`AMBIGUOUS` into `IPN`:** `229` unique internal 4-4-2 catalog numbers (`0324-0475-02` .. `1480-0011-77`), 9-digit `-rev` internal numbers (`260947968-B`, `260980356-B`, `262172829-00`), spaced 12NC (`4530 119 101 66`), and `185289070                                        I` (`2` BOM rows) are no longer falsely treated as OEM MPNs eligible for DigiKey lookup.
- **9 MPN lines recovered from `AMBIGUOUS` -> `MPN`:** Valid formatted MPNs (`MAX 232MJE`, `CY37064P44 -154JI`, `JAN 1N4148UR-1`, `JAN 1N5811`, `M572T33_...`) now classify accurately (`AMBIGUOUS` PN strings dropped from `15` to `6`).
- **Manufacturer Parsing & Canonicalization:** Eliminated `57` false `'USA(UNITED STATES)'` multi-manufacturer splits (`ANALOG DEVICES, USA(UNITED STATES)` now resolves to `Analog Devices`), canonicalized `TEXAS INSTRUMENTS (NSC)(UNITED STATES)` -> `Texas Instruments` and `Murata` -> `Murata Electronics`, and surfaced `3` unverified description MPN clues (`LM2901` on `185586226`) for manual review.

---

## 7. Remaining Unresolved Identities (`894` BOM Lines) & Reasons

- **`572` `AMBIGUOUS`:** Multi-manufacturer strings in the uploaded BOM (`303` dual-OEM, `188` triple-OEM, `79` 4-OEM, `27` 5-OEM, `15` 6-OEM, `1` 7-OEM, `1` 8-OEM lines) that require explicit engineer OEM selection without guessing, plus `6` non-MPN assembly/generic text identifiers (`G3INS MOTHER BOARD`, `TNC(F) TO MCX(M)`, `XCVR4 QUAD1553B`, `SAB-0(NL)`, `MF2510E+1PER 100PPM`, `MF25680E+1PER 100PPM`).
- **`322` `REQUIRES_MPN_MAPPING`:** Internal company ERP/catalog/drawing part numbers without a human-verified IPN-to-MPN mapping (`1` pre-existing `DRAFT` awaits review; `3` rows contain unverified description MPN clues such as `185586226 -> LM2901`).

---

## 8. Frontend Screenshots (Browser Verification)

- **Dashboard (`/`) with KPIs & Live Telemetry:** `C:\Users\nikhi\.gemini\antigravity\brain\6d850350-9935-4216-88cd-288dda55b258\.system_generated\steps\274\media_0.png`
- **Identity Resolution Summary (`/identity-resolution`):** `C:\Users\nikhi\.gemini\antigravity\brain\6d850350-9935-4216-88cd-288dda55b258\.system_generated\steps\75\media_0.png`
- **Identity Review Dialog (`185586226` with unverified clue `LM2901`):** `C:\Users\nikhi\.gemini\antigravity\brain\6d850350-9935-4216-88cd-288dda55b258\.system_generated\steps\66\media_0.png`
- **BOM Results (`1,003` rows loaded cleanly):** `C:\Users\nikhi\.gemini\antigravity\brain\6d850350-9935-4216-88cd-288dda55b258\.system_generated\steps\88\media_0.png`
- **BOM Results — Live DigiKey Verification + Expanded Specs (`BLM18AG102SN1D`):** `C:\Users\nikhi\.gemini\antigravity\brain\6d850350-9935-4216-88cd-288dda55b258\.system_generated\steps\214\media_0.png`
- **Lifecycle & EOL (`/lifecycle`, transient DigiKey row):** `C:\Users\nikhi\.gemini\antigravity\brain\6d850350-9935-4216-88cd-288dda55b258\.system_generated\steps\237\media_0.png`
- **Compliance (`/compliance`, transient DigiKey RoHS):** `C:\Users\nikhi\.gemini\antigravity\brain\6d850350-9935-4216-88cd-288dda55b258\.system_generated\steps\259\media_0.png`

---

## 9. Backend & Frontend Test Results

- **Backend (`cd bom-manager/backend ; .\venv\Scripts\python.exe -m pytest -v`):** **`179 passed`**, `0` failed (`33.60s`).
- **Frontend (`cd bom-manager/frontend ; node --test tests/lifecycleProvider.test.mts ; npm run build ; npm run lint`):**
  - `node --test tests/lifecycleProvider.test.mts`: **`6 passed`**, `0` failed.
  - `tsc -b && vite build`: **passed** (`✓ built in 2.80s`).
  - `oxlint`: **`0 errors`**, `24 warnings`.

---

## 10. Database Integrity Verification

- **Production Database (`bom-manager/backend/bom_manager.db`):** Restored from verified backup `bom_manager_backup_20261208_014942_digikey_phase10.db`; SHA-256 confirmed exact match **`27C0890D4DB7882DF63490A8D3EA93AA5D8BA0C224FE719B9403235D5F1A5D62`** after full `pytest` run.
- **Original Excel (`bom-manager/industry_test_data/July_Software_04B.xlsx`):** SHA-256 unchanged at **`1158196AA134D5753F5ABA20558E26E0DCD85856DB8924FF377911C0AE8D13FA`**.
- **Isolated Database (`industry_100_reverify.db`):** `PRAGMA integrity_check == ok`, `PRAGMA foreign_key_check == []`, `part_identity_lifecycle` providers `[(None, 42), ('nexar', 21)]` (`0` DigiKey rows written persistently).

---

## 11. Exact Terminal Commands to Restart the Repaired Application

**Terminal 1 — Isolated Backend (`http://127.0.0.1:8010`):**
```powershell
cd c:\Users\nikhi\.gemini\antigravity-ide\scratch\bom-manager\backend
$env:DATABASE_URL="sqlite+aiosqlite:///C:/Users/nikhi/.gemini/antigravity/brain/9b87d674-7aa1-41bd-9909-85f051cad191/scratch/industry_100_reverify.db"
$env:UPLOAD_DIR="C:\Users\nikhi\.gemini\antigravity\brain\9b87d674-7aa1-41bd-9909-85f051cad191\scratch\reverify_uploads"
$env:BLOCK_EXTERNAL_APIS="False"
$env:LIFECYCLE_PROVIDER="digikey"
$env:DIGIKEY_PERSISTENT_STORAGE_CONFIRMED="False"
$env:DIGIKEY_PCN_ENDPOINT_CONFIRMED="False"
$env:CORS_ORIGINS='["http://localhost:5174","http://127.0.0.1:5174"]'
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

**Terminal 2 — Isolated Frontend (`http://127.0.0.1:5174`):**
```powershell
cd c:\Users\nikhi\.gemini\antigravity-ide\scratch\bom-manager\frontend
$env:VITE_API_BASE="http://127.0.0.1:8010"
npx vite --host 127.0.0.1 --port 5174
```

*(Temporary test credentials: `reverify_tester` / `Verify#100Bom!`)*

---

## 12. Remaining Blockers

1. **DigiKey Persistent Storage & PCN Terms Unconfirmed:** With `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False` and `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`, DigiKey data remains strictly transient in RAM and resets on browser reload or logout; DigiKey PCN endpoints remain gated until portal agreement/subscription confirmation.
2. **Legacy / Obsolete Military MPN Catalog Availability on DigiKey India:** Military/ceramic legacy parts such as `SN54LS374J` (`Texas Instruments`) returned no exact match from `digikey.in` KeywordSearch (`HTTP 404`), leaving historical Nexar (`2026-09-24`) as the most recent persisted baseline unless queried under an alternate active catalog distributor/locale.
3. **Unresolved IPNs (`322`) & Multi-Manufacturer Rows (`572`):** Require explicit human IPN-to-MPN mapping and manufacturer selection before DigiKey lookup is permitted.
4. **Full Re-Process of Existing Isolated `risk_assessments`:** After updating `PartClassifier` / `ManufacturerParser`, new BOM uploads and `POST /api/v1/bom/{bom_id}/process` runs will persist the updated risk scores; pre-existing stored rows on `industry_100_reverify.db` reflect pre-update matching until `/process` is re-triggered if desired (note `BOMResults` identity/classification badges, `Identity Resolution`, `Lifecycle`, and `Dashboard` already compute dynamically from the updated identity engine).
