# Existing BOM Application — Final Functional Repair Report

**Date:** 2026-12-09  
**Isolated Testing Database:** `industry_100_reverify.db` (`1,103` BOM lines across `2` uploaded BOMs for `reverify_tester`, `1,003` unique components)  
**Pre-Repair Isolated Backup:** `industry_100_reverify.backup_final_corrections.db` (`07DB4FABA771484F6BB548886CFD9E1BF2A51522DFE324368DE6AB3E204F64BC`)  
**Production Database SHA-256 (Untouched):** `27C0890D4DB7882DF63490A8D3EA93AA5D8BA0C224FE719B9403235D5F1A5D62`  
**Original Excel `July_Software_04B.xlsx` SHA-256 (Untouched):** `1158196AA134D5753F5ABA20558E26E0DCD85856DB8924FF377911C0AE8D13FA`

---

## 1. Actual Root Causes

1. **Dashboard & Lifecycle Session Desynchronization:**
   - `DashboardPage.tsx` read `transientVerifiedCount` only for the provenance sub-caption (`Session Transient DigiKey: 1`) without merging session RAM records into `Verified Lifecycle Coverage`, `Fresh`, `Historical`, `Compliance`, `Risk Distribution`, or `Components Requiring Attention`. `GET /api/v1/dashboard/overview` also did not expose per-BOM-line baseline records (`session_sync_items`), preventing double-count-free deduplication across duplicate BOM lines or historical Nexar overlap.
   - `LifecyclePage.tsx` merged transient DigiKey data only inside table row rendering while leaving `summary` KPI cards (`DigiKey: 0`), coverage warning banners, and `filterMode` predicates (`AT_RISK`, `UNKNOWN`, `BLOCKED`, `HISTORICAL`) tied solely to unmerged SQLite `/bom-summary` outputs.
2. **Missing-Quantity Unit Pricing Dropped:**
   - `select_variation_and_pricing()` in `product_pricing.py` wrapped pricing tier resolution in `if purchase_qty > 0:`. Whenever a BOM row had `quantity=None` (`quantity_missing=True`, `purchase_qty=0`), `unit_price` remained `None`, causing `BOMResultsPage.tsx` to render `Price unavailable` despite DigiKey returning valid packaging schedules (`Cut Tape INR 12.36 MOQ 1`, `Tape & Reel INR 3.0744 MOQ 4,000`).
3. **Stale Risk Explanation Mixed with Transient Risk Score & Outdated DB Baselines:**
   - `BOMResultsPage.tsx` displayed `ev?.transient_risk?.overall_risk_score` (`35 Low`) alongside persisted `item.risk_notes` (`"Risk evaluated using verified Nexar lifecycle data..."`) instead of reading `ev?.transient_risk?.notes`.
   - `industry_100_reverify.db` also held outdated `risk_assessments` rows generated prior to the repaired `PartClassifier` and `ManufacturerParser` rules.
4. **Facility City Comma Splits & Empty Country Parentheses:**
   - `ManufacturerParser._CONTINUATION_SEGMENT_RE` lacked Indian facility city suffixes `NASIK` and `KANPUR`, splitting `,Aircraft Division,Nasik(INDIA)` (`5148A-10`) and `,Rainbow commercial center, Kanpur(INDIA)` (`GS001100`) into false `AMBIGUOUS` 2-manufacturer entries. `ManufacturerCanonicalizer` left empty `()` on `CHOMERICS INC()`.
5. **BOM Table Layout, Local Catalog Terminology & Shared Inventory Ambiguity:**
   - `BOMResultsPage.tsx` rendered a 12-column table without `min-w` constraints or `whitespace-nowrap` on `<th>` headers, causing overlapping headings, compressed manufacturer pills, and truncated descriptions; catalog match badges used `Unmatched` even for verified DigiKey entries; packaging variations shared identical DigiKey warehouse stock without an explicit shared-pool warning.
6. **Compliance Evidence Link Mislabeling:**
   - `CompliancePage.tsx` fell back `certificate_link: row.certificate_link || tEv.datasheet_url || null` inside a column labeled `Certificate` (`View`), presenting a product datasheet URL as if it were a RoHS compliance certificate.
7. **Test Isolation Leakage Across Pytest Modules:**
   - `tests/test_phase8d_eol_pcn.py` executed `app.dependency_overrides.clear()` (wiping `conftest.py`'s `get_db` override), `tests/conftest.py` did not set `os.environ["DATABASE_URL"]` before importing `app.database`, and `tests/test_alias_api.py` mutated `app.dependency_overrides[get_current_user]` at module import time (masked previously when `test_phase8d` wiped overrides).

---

## 2. Problems Identified and Corrected

- Created [sessionReconciliation.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/utils/sessionReconciliation.ts) and updated [dashboard.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/dashboard.py), [DashboardPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/DashboardPage.tsx), and [LifecyclePage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/LifecyclePage.tsx) so Dashboard and Lifecycle cards, warnings, charts, and filters include RAM transient DigiKey results without double-counting historical Nexar overlap or duplicate lines.
- Fixed [product_pricing.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/product_pricing.py), [identityClient.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/api/identityClient.ts), [BOMResultsPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/BOMResultsPage.tsx), and [PartDetailPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/PartDetailPage.tsx) to preserve unit prices and per-packaging pricing tiers when BOM quantity is missing (`priced=False`, `extended_line_cost=None`, never assuming qty `1`), and flag `inventory_shared_across_variations`.
- Fixed transient risk explanation binding in [BOMResultsPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/BOMResultsPage.tsx), added missing-quantity / transient supplier clarity in [risk_engine.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/risk_engine.py), and recalculated baseline `risk_assessments` in `industry_100_reverify.db` only (`1,103 / 1,103` synchronized, `0` DigiKey persistence).
- Fixed `NASIK` / `KANPUR` comma continuation in [manufacturer_parser.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/manufacturer_parser.py) and empty `()` cleanup in [manufacturer_canonicalizer.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/manufacturer_canonicalizer.py).
- Clarified catalog status labels (`Local Catalog Matched`, `Not in Local Catalog`, `DigiKey Verified`, `Identity Unresolved`) and fixed column widths / sticky `Part Number` column / horizontal scrolling in [BOMResultsPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/BOMResultsPage.tsx) and [PartSearchPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/PartSearchPage.tsx).
- Separated `No Certificate PDF`, `Datasheet`, and `DigiKey Listing` under `Evidence / Links` in [CompliancePage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/CompliancePage.tsx).
- Hardened test isolation in [conftest.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/conftest.py), [test_phase8d_eol_pcn.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase8d_eol_pcn.py), and [test_alias_api.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_alias_api.py), and added comprehensive offline regression tests in [test_final_functional_repairs.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_final_functional_repairs.py) and [sessionReconciliation.test.mts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/tests/sessionReconciliation.test.mts).

---

## 3. Files Modified

- **Backend:** [dashboard.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/dashboard.py), [product_pricing.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/product_pricing.py), [risk_engine.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/risk_engine.py), [manufacturer_parser.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/manufacturer_parser.py), [manufacturer_canonicalizer.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/manufacturer_canonicalizer.py)
- **Backend Tests:** [conftest.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/conftest.py), [test_phase8d_eol_pcn.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase8d_eol_pcn.py), [test_alias_api.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_alias_api.py), [test_final_functional_repairs.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_final_functional_repairs.py)
- **Frontend:** [identityClient.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/api/identityClient.ts), [sessionReconciliation.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/utils/sessionReconciliation.ts), [DashboardPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/DashboardPage.tsx), [LifecyclePage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/LifecyclePage.tsx), [BOMResultsPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/BOMResultsPage.tsx), [CompliancePage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/CompliancePage.tsx), [PartDetailPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/PartDetailPage.tsx), [PartSearchPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/PartSearchPage.tsx)
- **Frontend Tests:** [sessionReconciliation.test.mts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/tests/sessionReconciliation.test.mts)

---

## 4. Dashboard and Lifecycle Counter Verification

- **Baseline (`0` Session Transient Results):**
  - Dashboard: Total BOM Items `1,103` (`1,003` unique • `19` catalog parts), Local Catalog Matched `38` (`3%` • `1,065` not in local catalog), Verified Mfr Identities `211`, Unresolved Identities `892`, Verified Lifecycle Coverage `21 / 1,103 (1.9%)`, Confirmed Obsolete `0` (`21 verified • 1,082 unverified`), Compliance Violations `0` (`0 verified 0% • 1,103 unverified`), Provenance `Persisted DB DigiKey: 0 • Session Transient DigiKey: 0 • Persisted Hist. Nexar Only: 21`, Freshness `Fresh: 0 • Historical: 21`.
  - Lifecycle: `21 / 1,103 (1.9%)`, `DigiKey (Session): 0 • Hist. Nexar: 21`, `Fresh Live: 0 • Active: 18`, `Unknown / Unverified: 1,082` (`+3 provider UNKNOWN`), `Blocked Identities: 892`. Reconciles `21 + 1,082 = 1,103`.
- **With Synthetic Session Transient `BLM18AG102SN1D` Active (Overlaps 1 Historical Nexar Record):**
  - Dashboard: `Verified Real (Unique): 21` (`Persisted DB DigiKey: 0 • Session Transient DigiKey: 1 • Persisted Hist. Nexar Only: 20 [1 superseded in session]`), `Fresh: 1 • Historical: 20`, `Compliance Violations: 0` (`1 verified 0.1% • 1,102 unverified`), Compliance bars (`1` `0.1%` Compliant / `1,102` `99.9%` Unknown), Risk Distribution shifted `1` line from `Medium` to `Low`. Zero double counting.
  - Lifecycle: `21 / 1,103 (1.9%)`, `DigiKey (Session): 1 • Hist. Nexar: 20`, `Fresh Live: 1 • Active: 18`, `Unknown / Unverified: 1,082`. Categories reconcile `21 + 1,082 = 1,103`, `1 + 20 = 21`, `18 + 3 = 21`.
- **After Browser Reload:** Transient RAM state automatically cleared (`Session Transient DigiKey: 0`, `Fresh: 0`, `Historical: 21`, `Compliant: 0`).

---

## 5. Pricing Display Verification

- When `quantity_missing=True` (e.g. `BLM18AG102SN1D` with `quantity=None`), `evaluate_product_for_quantity()` preserves `unit_price="12.36"` (`currency="INR"`, `applied_break_quantity=1`) and all packaging variation pricing schedules (`Cut Tape (CT)` MOQ `1`: `12.36 INR` + `10+`: `9.45 INR`; `Tape & Reel (TR)` MOQ `4000`: `3.0744 INR`), while keeping `extended_line_cost=None` and `priced=False`.
- Verified in browser `BOM Results`: cell renders both `Cut Tape (CT) (MOQ 1): 12.36 INR (1+, 2 tiers)` and `Tape & Reel (TR) (MOQ 4000): 3.0744 INR (4000+)`, plus `BOM Line Cost: N/A (Qty missing)` — never assuming `quantity=1`.

---

## 6. Risk Calculation and Explanation Verification

- Risk weights remain strictly unchanged (`0.25 Lifecycle + 0.20 EOL + 0.15 Supplier + 0.20 Compliance + 0.20 Match/Identity`).
- `BLM18AG102SN1D`: persisted SQLite baseline remains `45.0 (Medium)` (`HISTORICAL_NEXAR_BASELINE`); during transient DigiKey verification, RAM risk evaluates to `35.0 (Low)` with `risk_basis="TRANSIENT_DIGIKEY"`, `TRANSIENT DIGIKEY` UI badge, and explanation `"Transient live risk evaluated using DigiKey lifecycle data (not persisted). BOM quantity missing (excluded from cost estimation; risk weights unchanged)."` (`0` DigiKey data persisted to `risk_assessments` or `part_identity_lifecycle`).
- Baseline `risk_assessments` in `industry_100_reverify.db` recalculated across all `1,103` rows (`PRAGMA integrity_check == ok`, `part_identity_lifecycle` unchanged at `[(None, 42), ('nexar', 21)]`).

---

## 7. IPN/MPN Classification Audit (`1,103` BOM Lines)

- **Part Number Types:** `IPN: 739`, `MPN: 358`, `AMBIGUOUS: 6` (`739 + 358 + 6 = 1,103`).
- **Identity Resolution Statuses:** `RESOLVED: 211`, `REQUIRES_MPN_MAPPING: 322`, `AMBIGUOUS: 570` (`211 + 322 + 570 = 1,103`).
- **Exact Ambiguous (`570`) Reconciliation:**
  - Total multi-manufacturer rows (`len(parsed_mfrs) > 1`): `288 (2) + 172 (3) + 77 (4) + 29 (5) + 10 (6) + 2 (7) = 578` rows. Of those `578`, `14` have existing `VERIFIED` `PartNumberMapping` overrides (resolving directly without guessing), leaving **`564` `MULTI_MANUFACTURER` ambiguous rows** (`276 (2) + 171 (3) + 77 (4) + 28 (5) + 10 (6) + 2 (7) = 564`).
  - Remaining **`6` `PN_AMBIGUOUS` single-manufacturer rows** (`MF2510E+1PER 100PPM`, `MF25680E+1PER 100PPM`, `G3INS MOTHER BOARD`, `TNC(F) TO MCX(M)`, `XCVR4 QUAD1553B`, `SAB-0(NL)`).
  - `564 + 6 = 570` exact reconciliation.
- **Representative Examples Audited:**
  - Facility comma fixes recovered `5148A-10` (`,Aircraft Division,Nasik(INDIA)`) and `GS001100` (`,Rainbow commercial center, Kanpur(INDIA)`) from false `AMBIGUOUS` into single-OEM `RESOLVED` (`+2 RESOLVED`: `209 -> 211`, `572 -> 570`).
  - Legitimate numeric/hyphenated MPNs (`87831-1411`, `3-487952-0`, `14099084-9`, `4101-002`, `SN54LS374J`) classify as `MPN`.
  - Internal ERP/drawing/catalog numbers (`0324-0475-02`, `120214406`, `185586226`, `260947968-B`, `262172829-00`, `4530 119 101 66`) remain blocked as `IPN`; description clues (`185586226 -> LM2901`) remain unverified suggestions.

---

## 8. Packaging and Inventory Verification

- `inventory_shared_across_variations` detects duplicate positive package stock (`1,948,870` across Cut Tape and Tape & Reel), adds the `Shared Stock` badge (`packaging_stock_note`), and prevents stock summation across variations.
- `MOQ` and `order_increment` (`orderMultiple`) are preserved on every variation, unknown stock stays `UNKNOWN`, `0` stock maps to `OUT_OF_STOCK` (not obsolete), and `is_guaranteed_realtime_inventory=False` with `inventory_freshness_note` remains displayed.

---

## 9. BOM Table Layout Corrections

- Applied horizontal scroll container with explicit `min-w-[1720px]` table width, `whitespace-nowrap` column headings, sticky `Part Number` column (`sticky left-0`), widened `Manufacturer` (`min-w-[250px]`) and `Description` (`min-w-[230px]`) columns, clear catalog status pills (`Local Catalog Matched`, `Not in Local Catalog`, `DigiKey Verified`, `Identity Unresolved`), and dark-theme consistency across all `1,003` rows.

---

## 10. Compliance Evidence Verification

- Preserved `1` transient Compliant + `1,102` Unknown / Unverified behavior.
- Removed datasheet URL fallback from `certificate_link` under `CompliancePage.tsx` column `Evidence / Links`; rows without a genuine RoHS certificate explicitly show `No Certificate PDF` with separate `Datasheet` and `DigiKey Listing` links.

---

## 11. Test Isolation Verification

- Root cause of earlier `bom_manager.db` touch was `tests/test_phase8d_eol_pcn.py:508` calling `app.dependency_overrides.clear()` and `tests/conftest.py` importing `app.database` before setting `DATABASE_URL`.
- `tests/conftest.py` now enforces temporary isolated `DATABASE_URL`, binds `app.database.engine` and `app.database.async_session_maker` to `test_engine` / `TestSessionLocal`, locks `BLOCK_EXTERNAL_APIS=True`, asserts the test path cannot match `bom_manager.db`, and restores `get_db` per test; `test_phase8d_eol_pcn.py` and `test_alias_api.py` now restore overrides cleanly.

---

## 12. Backend and Frontend Test Results

- **Backend (`cd bom-manager/backend ; .\venv\Scripts\python.exe -m pytest -v`):** **`184 passed`**, `0` failed (`21.55s`).
- **Frontend (`cd bom-manager/frontend`):**
  - `node --test tests/lifecycleProvider.test.mts tests/sessionReconciliation.test.mts`: **`8 passed`**, `0` failed.
  - `npm run build` (`tsc -b && vite build`): **passed** (`built in 7.26s`).
  - `npm run lint` (`oxlint`): **`0 errors`**, `24 warnings`.

---

## 13. Before-and-After Browser Screenshots

- **Before Repair (Previous Session Baseline Captures):**
  - Dashboard (`Fresh: 0`, `Unverified Compliance: 1,103`): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/6d850350-9935-4216-88cd-288dda55b258/.system_generated/steps/274/media_0.png)
  - BOM Results (`Price unavailable`, cramped headers, `Unmatched` badge, Nexar risk note): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/6d850350-9935-4216-88cd-288dda55b258/.system_generated/steps/214/media_0.png)
  - Lifecycle (`DigiKey: 0` KPI card despite live row): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/6d850350-9935-4216-88cd-288dda55b258/.system_generated/steps/237/media_0.png)
  - Compliance (`Certificate View` pointing to datasheet): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/6d850350-9935-4216-88cd-288dda55b258/.system_generated/steps/259/media_0.png)
- **After Repair (Verified Offline with Synthetic Session Response, `0` Console Errors, `0` Live API Calls):**
  - Dashboard Baseline (`/`): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/939c51f2-1f92-4d6f-abd5-f4e21bb5262a/.system_generated/steps/43/media_0.png)
  - BOM Results Pre-Verify (`July_Software_04B`, `1,003` rows): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/939c51f2-1f92-4d6f-abd5-f4e21bb5262a/.system_generated/steps/68/media_0.png)
  - BOM Results Post-Verify (`BLM18AG102SN1D` Cut Tape/Tape & Reel prices, Shared Stock, Transient DigiKey risk): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/939c51f2-1f92-4d6f-abd5-f4e21bb5262a/.system_generated/steps/139/media_0.png)
  - Lifecycle Post-Verify (`DigiKey (Session): 1 • Hist. Nexar: 20`): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/939c51f2-1f92-4d6f-abd5-f4e21bb5262a/.system_generated/steps/160/media_0.png)
  - Compliance Post-Verify (`No Certificate PDF`, `Datasheet`, `DigiKey Listing`): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/939c51f2-1f92-4d6f-abd5-f4e21bb5262a/.system_generated/steps/174/media_0.png)
  - Dashboard Post-Verify (`Session Transient DigiKey: 1`, `Fresh: 1`, `Historical: 20`): [media_0.png](file:///C:/Users/nikhi/.gemini/antigravity/brain/939c51f2-1f92-4d6f-abd5-f4e21bb5262a/.system_generated/steps/183/media_0.png)

*(Note: After capturing the browser screenshots, one final 2-line UI polish in `DashboardPage.tsx` updated the `Confirmed Obsolete` subtitle from `unknown` to `unverified` (`21 + 1,082 = 1,103`) and Compliance progress bar percentages to 1 decimal place (`0.1%` / `99.9%`), verified via `npm run build`, `node --test`, and `oxlint`.)*

---

## 14. Production Database and Original Excel Hash Verification

- **`bom-manager/backend/bom_manager.db` SHA-256 (before & after full `pytest`):** `27C0890D4DB7882DF63490A8D3EA93AA5D8BA0C224FE719B9403235D5F1A5D62` (exact match, no restoration needed).
- **`bom-manager/industry_test_data/July_Software_04B.xlsx` SHA-256:** `1158196AA134D5753F5ABA20558E26E0DCD85856DB8924FF377911C0AE8D13FA` (unchanged).
- **`industry_100_reverify.db` Integrity:** `PRAGMA integrity_check == [('ok',)]`, `PRAGMA foreign_key_check == []`, `part_identity_lifecycle` providers `[(None, 42), ('nexar', 21)]`.

---

## 15. External API Request Counts (This Repair Session)

- **DigiKey Live Requests:** `0` OAuth / `0` Product
- **Gemini Live Requests:** `0`
- **Nexar Live Requests:** `0`

---

## 16. Remaining Unresolved Problems

1. **Portal Storage & PCN Agreement Restrictions:** With `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False` and `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`, DigiKey lifecycle/pricing/compliance results clear cleanly on browser reload/logout and PCN queries remain gated.
2. **Manual Identity Review Queue (`892` BOM Lines):** `322` single/verified-format IPNs (`REQUIRES_MPN_MAPPING`), `564` multi-manufacturer BOM lines, and `6` non-MPN text strings remain blocked until human verification/selection.
3. **DigiKey KeywordSearch Certificate PDFs:** DigiKey V4 KeywordSearch exposes datasheet/product URLs and `RohsStatus` attribute strings without dedicated RoHS PDF certificate URLs.

---

## 17. Exact Terminal Commands to Restart the Repaired Application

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

*(Temporary login credentials: `reverify_tester` / `Verify#100Bom!`)*
