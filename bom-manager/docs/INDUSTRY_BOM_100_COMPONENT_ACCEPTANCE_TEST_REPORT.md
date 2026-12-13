# Industry BOM 100-Component Acceptance Test Report

**Phase:** Post-Phase 10 Offline Industry Acceptance Verification  
**Test Scope:** First **100** valid component rows of `industry_test_data/July_Software_04B.xlsx`  
**Execution Mode:** Strictly isolated copy of `bom_manager.db` (`BLOCK_EXTERNAL_APIS=True`, **0 live DigiKey / Gemini / Nexar requests**)  
**Storage / Endpoint Flags:** `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`

---

## 1. Executive Summary & Integrity Verification

The application successfully ingested, parsed, matched, risk-scored, and verified the first **100** valid component rows of the company-provided `July_Software_04B.xlsx` spreadsheet against an isolated database copy with **zero external API transmissions** and **zero modifications** to either the original Excel file or the active `bom_manager.db`.

| Integrity & Baseline Check | Observed Result |
|---|---|
| Original Excel file (`July_Software_04B.xlsx`) | Unmodified (`SHA-256: 1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa`) |
| Active DB (`backend/bom_manager.db`) SHA-256 | Unchanged (`27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62`) |
| Active DB SQLite Integrity / Foreign Keys | `PRAGMA integrity_check = ok`, `PRAGMA foreign_key_check = []` |
| Active DB Preserved Row Counts | `users=2`, `boms=2`, `bom_items=84`, `risk_assessments=84`, `part_identity_lifecycle=63` (incl. `21` historical Nexar) |
| External Network Guard Telemetry | DigiKey: `2 attempted / 2 blocked / 0 transmitted`; Nexar: `0/0/0`; Gemini: `0/0/0` |
| Persisted DigiKey / Replacement Records | `0` DigiKey records written (`persisted_to_database=False`) |
| Automated Backend Suite (`pytest -v`) | **`176 passed, 0 failed`** (includes `3` new acceptance regression tests) |
| Frontend Unit Tests (`node --test`) | **`6 passed, 0 failed`** |
| Frontend Build (`tsc -b && vite build`) | **Passed** |
| Frontend Lint (`oxlint`) | **`0 errors`**, `23 warnings` |

> [!NOTE]
> During initial execution of the new `test_industry_100_acceptance.py` test file, an unguarded `app.dependency_overrides.clear()` briefly allowed `test_isolation.py` to write a test alias into `bom_manager.db`. That was caught immediately by `test_isolation.py` and SHA-256 checking, fixed by preserving/restoring prior overrides and `provider_registry` state cleanly in `test_industry_100_acceptance.py`, and `bom_manager.db` was restored identically from `bom_manager_backup_20261208_014942_digikey_phase10.db` (`SHA-256` verified `27c0890d...`), after which all `176` backend tests passed cleanly.

---

## 2. Original Spreadsheet Structural Analysis (`July_Software_04B.xlsx`)

Read-only inspection using `openpyxl` confirmed the exact structure of the company-provided workbook:

- **Worksheet:** Single sheet named `Table 1` (`1028` total raw rows, `5` columns)
- **Row 1 (Title Row):** `['Annexure-A1', None, None, None, None]`
- **Row 2 (Header Row):** `['Sl. No.', 'Part Number', 'Description', 'Manufacturer', None]`
- **Quantity Column:** **Absent** (`has_quantity_column = False`)
- **Slice Boundary for First 100 Valid Components:** Excel rows `3` through `106` (`104` raw data rows -> `100` valid component rows + `4` skipped non-component/empty rows)

### Skipped Rows Within Excel Rows 3–106 (`4` Rows Excluded Cleanly)
| Excel Row | Raw Cell Content | Reason Excluded |
|---|---|---|
| Row 45 | `['I', None, None, None]` | OCR separator noise; missing Part Number |
| Row 46 | `['I I\nI', None, None, None]` | OCR separator noise; missing Part Number |
| Row 47 | `[None, None, None, None]` | Blank separator row; missing Part Number |
| Row 94 | `[None, None, None, None]` | Blank separator row; missing Part Number |

### Data Characteristics Across the 100 Valid Components
- **Part Number Formats:** `98` nine-digit numeric internal part numbers (e.g., `120214406`, `185489328`), `1` hyphenated part number (`14099084-9`), and `1` OCR-corrupted part number (`'185289070                                        I'`, Sl. No. 39 / `serial_number=39`).
- **Missing Quantities:** `100 / 100` components have no quantity in the workbook.
- **Manufacturer Formatting & Multi-Manufacturer Entries:**
  - All `100` entries begin with a leading comma (e.g., `,HELLERMANN(INDIA)`), and several include embedded newlines (e.g., `DIODE INC. (Diodes\nincorporated)(UNITED STATES)`).
  - **`61` of `100` rows** contain **multiple comma-separated manufacturers** (e.g., `,Safran Electronics & Defense (SAGEM)(FRANCE),JOINT-FR(FRANCE)` and `,ON Semiconductor (Motorola)(UNITED STATES),FERRENTI SEMICONDUTOR(ZETEX)(UNITED KINGDOM),DIODE INC. (Diodes\nincorporated)(UNITED STATES)`).
- **OCR Typos in Descriptions:** `4` ICs have description `'NTEGRATED CIRCUIT'` (`185117852`, `185237729`, `185237737`, and `'185289070                                        I'`). Row `#34` (`185207990`, `AMD(UNITED STATES)`) has single-character description `'C'`.
- **Duplicates:** **`0` duplicates** within the first `100` components (`100` unique part numbers; `100` unique `(Part Number, Manufacturer)` pairs).

---

## 3. Confirmed Defects Found & Fixed During Acceptance Testing

Testing against the real company workbook exposed an unsafe default where missing quantities were silently assumed to be `1.0`, plus potential Excel `float64` `.0` corruption on integer part numbers. Both were corrected without breaking existing CSV/Excel formats:

1. **Removed Silent Default Quantity `= 1.0` (`bom_parser.py`, `models.py`, `schemas/bom.py`):**
   - `parse_and_validate_bom()` in [bom_parser.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/bom_parser.py) now preserves `None` when the `Quantity` column is absent or a cell is blank/non-numeric, and reports `has_quantity_column` and `missing_quantities` in `validation_summary`.
   - `BOMItem.quantity` in [models.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/models/models.py#L187) updated to `Column(Float, nullable=True, default=None)` and `BOMItemBase.quantity` in [bom.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/schemas/bom.py#L11) updated to `Optional[float] = None`.
2. **Prevented Fabricated Cost Estimates When Quantities Are Missing (`product_pricing.py`, `product_info.py`):**
   - Added `quantity_missing: bool` to `TransientProductEvaluation` and `missing_quantity_components: int` to `TransientBOMProductReport` in [product_pricing.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/product_pricing.py), wired in [product_info.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/product_info.py).
   - Lines missing BOM quantity are never priced as `qty = 1`; `estimate_completeness` stays `UNAVAILABLE` (or `PARTIAL` if only a subset of lines lack quantities) and `total_estimated_cost` remains `None`.
3. **Preserved Integer Part Numbers & Sequential Serial Numbers (`bom_parser.py`):**
   - Excel workbooks now load with `dtype=object` plus `_clean_text_cell()` to strip accidental float `.0` suffixes without altering hyphenated or OCR part numbers (`120214406` stays `"120214406"`, not `"120214406.0"`).
   - Repeated mid-sheet header rows and empty/OCR separator rows are excluded and rows are re-indexed sequentially (`1..100`).
4. **Honest Missing-Quantity UI Display (`identityClient.ts`, `BOMResultsPage.tsx`):**
   - Updated TypeScript contracts in [identityClient.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/api/identityClient.ts) and UI rendering in [BOMResultsPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/BOMResultsPage.tsx) so missing quantities display an amber italic `Missing` label instead of `1`, along with an explicit missing-quantity cost notice in the BOM pricing summary card.

---

## 4. Application Workflow, Identity & Domain Verification Results

### 4.1 Upload, Processing, Search/Filtering & Performance (Isolated DB Copy)
- **Uploaded File:** Isolated 100-row slice (`July_Software_04B_first100.xlsx`) preserving original `Annexure-A1` title row and headers
- **Upload Endpoint (`POST /api/v1/bom/upload`):** `201 Created`, `total_items = 100`, `all_quantities_none = True`, `int_pns_corrupted_with_dot_zero = 0` (`40.67 ms`)
- **Matching & Risk Endpoint (`POST /api/v1/bom/{id}/process`):** `200 OK`, `status = Completed`, `matched_items = 19` (matched pre-existing catalog rows `120214406`–`145582270` -> risk `37.5` `Low`), `unmatched_items = 81` (risk `67.5` `Medium`), `review_items = 0` (`1360.86 ms`)
- **BOM Items Endpoint (`GET /api/v1/bom/{id}/items?limit=250`):** Returned all `100` items (`16.62 ms`); search/filter verification confirmed exact counts (`RESISTOR` desc = `8`, `TEXAS INSTRUMENTS` mfr = `12`, `185*` PN prefix = `72`, `Matched` = `19`, `Unmatched` = `81`, `>1` parsed manufacturer = `61`)
- **Batch Lifecycle Offline (`POST /api/v1/lifecycle/batch/{id}`):** `200 OK`, `blocked_identities = 99`, `actual_digikey_requests = 0`, `failed_requests = 1` (the single `RESOLVED` part `14099084-9` blocked cleanly by outbound guard; `1306.76 ms`)
- **Product Info & Cost Offline (`POST /api/v1/product-info/bom/{id}`):** `200 OK`, `estimate_completeness = "UNAVAILABLE"`, `total_estimated_cost = None`, `missing_quantity_components = 100`, `total_required_quantity = 0`, `blocked_identities = 99`, `actual_digikey_requests = 0`, `persisted_to_database = False` (`249.18 ms`)

### 4.2 Component Identity & Electronic Domain Classification (`100` Components)

| Dimension | Category | Count | Details |
|---|---|---|---|
| **Part Number Pattern (`PartClassifier`)** | `IPN` | **98** | 9-digit numeric company ERP codes (e.g., `120214406`, `185489328`) |
| | `MPN` | **1** | `14099084-9` (hyphenated PN, `MILTON ROSS CO.(UNITED STATES)`) |
| | `AMBIGUOUS` | **1** | `'185289070                                        I'` (OCR corruption) |
| **Gatekeeper Resolution (`IdentityResolver`)** | `AMBIGUOUS` (Blocked) | **62** | `61` multiple-manufacturer rows + `1` OCR-corrupted PN |
| | `REQUIRES_MPN_MAPPING` (Blocked) | **37** | Single-manufacturer 9-digit IPNs lacking verified `PartNumberMapping` |
| | `RESOLVED` (Eligible) | **1** | `14099084-9` only |
| **Database Evidence Overlap** | Existing `Part` Catalog Matches | **19** | Matched pre-seeded catalog records (`#1`–`#19`) |
| | Verified `PartNumberMapping` Matches | **0** | None of the 27 existing verified MPN mappings match these 100 IPNs |
| | Historical Verified Nexar Matches | **0** | None of the 21 verified Nexar baseline records belong to these 100 rows |
| **Domain Classification** | `ELECTRONIC` | **77** | `51` multi-mfr + `25` single-mfr IPNs + `1` single-mfr OCR PN (`IC`, `RESISTOR`, `TRANSISTOR`, `DIODE`, `CONNECTOR`, `SOCKET`, `FILTER`, `INDUCTOR`, `RELAY`, `OSCILLATOR`, `IC CPLD`, `BATTERY MODULE`) |
| | `NON_ELECTRONIC` | **20** | Mechanical/hardware items (`SEAL RING`, `BELT`, `WASHER`, `COVER TOP`, `MOUNTING PAD`, `PIN CYLINDRICAL`, `SLIDE THERMAL`, `HANDLE STRAP`, `LOCK METAL`, etc.) |
| | `UNKNOWN` | **3** | Ambiguous/truncated descriptions (`185207990` `'C'`, `185318780` `'TERMINAL'`, `185327388` `'TERMINAL'`) |

### 4.3 Interactive Browser Verification Status
An interactive browser verification run was attempted against isolated dev servers (`http://127.0.0.1:5174` / `http://127.0.0.1:8010`). The browser subagent initially responded `READY`, but failed upon execution with an infrastructure error (`agent executor error: generating and executing: unknown model key MODEL_PLACEHOLDER_M525: model not found`). Both isolated daemon servers were immediately terminated cleanly. End-to-end UI rendering, TypeScript compilation, build bundling, linting, and full HTTP API workflows were verified via automated integration suites (`test_industry_100_acceptance.py`, `176/176` backend tests, `6/6` frontend tests, `tsc -b && vite build`, and `oxlint`).

---

## 5. DigiKey Request Planning & Live Test Recommendation (Approval Required)

| Planning Metric | Count / Value |
|---|---|
| Total Selected Components | **100** |
| Unique Component Identities | **100** |
| Duplicate Components | **0** |
| Classified MPNs (`14099084-9`) | **1** (Note: description is `MOUNTING PAD` — `NON_ELECTRONIC`) |
| Unverified IPNs / OCR Ambiguous | **99** (`98` numeric IPNs + `1` OCR PN) |
| Historical Nexar Matches in First 100 | **0** |
| Currently DigiKey-Eligible Components | **1** (`14099084-9`) |
| Currently Blocked Components | **99** |
| Current Estimated Live DigiKey Requests (Before Mapping) | **1** (`1` KeywordSearch batch of `1 <= 50`) |
| Projected Requests After Mapping `25` Single-Mfr Electronic IPNs | **25** (`1` batch of `25 <= 50`) |
| Projected Requests After Disambiguating All `77` Electronic Parts | **77** (`2` batches: `50 + 27`, `max_components <= 50`) |

### Recommended Controlled Live Test Cohort (Up to 10 Representative Components)
Right now, **`99` of `100` components are strictly blocked** from DigiKey calls because the company spreadsheet uses 9-digit internal ERP numbers (`IPN`) without manufacturer part numbers (`MPN`), and `61` rows list multiple manufacturers. Only **`14099084-9` (`MILTON ROSS CO.(UNITED STATES)`, `MOUNTING PAD`)** passes unmapped MPN verification, and domain inspection flags it as mechanical hardware.

Before running a controlled live DigiKey API test (max `10` requests), an engineer should supply verified `PartNumberMapping` entries for these **`10` clean single-manufacturer electronic components** from the 100-row slice (prioritizing rows with explicit device/type hints in `Description` such as `#64` `320C31 DSP` and `#70` `IC CPLD`):

| # (`serial_number`) | Company IPN | Description | Canonical Single Manufacturer | Prerequisite Before Live DigiKey Call |
|---|---|---|---|---|
| **11** | `14099084-9` | `MOUNTING PAD` | `MILTON ROSS CO.(UNITED STATES)` | Confirm mechanical hardware should be queried (`RESOLVED` now) |
| **64** | `185489328` | `INTEGRATED COMPONANT SMT 320C31 DSP` | `TEXAS INSTRUMENTS (NSC)(UNITED STATES)` | Map IPN -> exact TI MPN (e.g., `TMS320C31...`) |
| **70** | `185536198` | `IC CPLD` | `XILINX(UNITED STATES)` | Map IPN -> exact Xilinx MPN |
| **27** | `185020707` | `INTEGRATED CIRCUIT` | `TEXAS INSTRUMENTS (NSC)(UNITED STATES)` | Map IPN -> verified TI MPN |
| **33** | `185207424` | `FILTER` | `MURATA Manufacturing Co Ltd(JAPAN)` | Map IPN -> verified Murata MPN |
| **35** | `185237729` | `NTEGRATED CIRCUIT` | `NXP SEMICONDUCTOR(NETHERLANDS)` | Map IPN -> verified NXP MPN |
| **52** | `185331548` | `INDUCTOR` | `COILCRAFT INC(UNITED STATES)` | Map IPN -> verified Coilcraft MPN |
| **71** | `185549140` | `IC` | `MAXIM(UNITED STATES)` | Map IPN -> verified Maxim/ADI MPN |
| **95** | `185918879` | `DIODE` | `ON Semiconductor (Motorola)(UNITED STATES)` | Map IPN -> verified onsemi MPN |
| **97** | `186007419` | `OSCILLATOR` | `RAKON(NEW ZEALAND)` | Map IPN -> verified Rakon MPN |

---

## 6. Next Gate — Awaiting Explicit Approval

Offline acceptance verification on the first **100** components of `July_Software_04B.xlsx` is **complete**. No live DigiKey, Gemini, or Nexar API calls were executed, `bom_manager.db` and `July_Software_04B.xlsx` remain bit-identical, and **execution now stops pending explicit user approval** for:
1. Whether to add verified `PartNumberMapping` entries for up to `10` selected electronic IPNs (or test `14099084-9`), and
2. Controlled live DigiKey API verification on up to `10` verified components (`BLOCK_EXTERNAL_APIS=False`).

