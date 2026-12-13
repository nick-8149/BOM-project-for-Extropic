# Industry BOM — IPN/MPN Identity Resolution Feasibility Study

**Date:** 2026-12-09  
**Study Mode:** Strictly Read-Only Offline Feasibility Study (`0` code edits, `0` DB writes, `0` live external API calls)  
**Primary Subject:** Original Company BOM `industry_test_data/July_Software_04B.xlsx` (`1,003` valid components; separate 100-component test BOM excluded)  
**Deliverables:**
- Report: [INDUSTRY_IDENTITY_FEASIBILITY_REPORT.md](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/INDUSTRY_IDENTITY_FEASIBILITY_REPORT.md)
- Audit Workbook: [INDUSTRY_COMPONENT_RESOLUTION_AUDIT.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/INDUSTRY_COMPONENT_RESOLUTION_AUDIT.xlsx)
- 46-Component Test Plan CSV: [INDUSTRY_46_COMPONENT_TEST_PLAN.csv](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/INDUSTRY_46_COMPONENT_TEST_PLAN.csv)

---

## 1. Executive Summary

- Out of **`1,003` unique valid components** in `July_Software_04B.xlsx`, only **`210` (`20.94%`)** currently have `RESOLVED` identities (`26` existing verified mappings + `184` single-OEM direct MPNs, of which `8` are custom PCBs/HAL drawings misclassified as COTS MPNs), while **`793` (`79.06%`)** remain blocked (`284` `REQUIRES_MPN_MAPPING` + `509` `AMBIGUOUS`).
- **Highest-Yield Software Recoveries Without New Company Files (`+146` to `+175` components):**
  1. **Multi-Manufacturer Disambiguation (`146` valid MPNs in Method G):** Separating mixed distributors (`28`), deduplicating regional/subsidiary names (`60`), and surfacing per-OEM selection in UI instead of flat blocking recovers legitimate commercial/MIL MPNs immediately.
  2. **Description IC/Opto Clues & Spec Extraction (`6` Method C + `22` Method E = `28` components):** Expanding extraction to recognize `320C31`, `HCPL0211`, `(664TD-UNI)`, `(845SQ)` alongside `LM2901` / `AD7228U` surfaces verifiable candidate lists for engineer confirmation.
- **Hard Ceiling Without Company ERP/AML Data (`90%` Target = `903` Components):** **`617` non-MPN components (`61.52%`)** carry purely internal numeric (`406`) or `4-4-2` (`229`) ERP IDs paired with generic one- or two-word descriptions (`RESISTOR`, `CAPACITOR`, `CONNECTOR`, `IC`, `SEAL RING`) containing zero electrical specs or MPN clues. Even with optimal software parsing and DigiKey discovery, automated + heuristic resolution without company records tops out near **`~36.8%` (`~369 / 1,003`)**. Reaching `>= 90%` strictly requires company-supplied **ERP Material Master / AML / AVL / PO cross-references**, plus supplementary aerospace/mechanical sources and DigiKey persistent-storage agreement confirmation.

---

## 2. Exact Original BOM Component Counts (`July_Software_04B.xlsx`)

- **Physical Workbook Rows (`Table 1`):** `1,028` rows = `1` title row (`Annexure-A1`) + `1` header row (`Sl. No.`, `Part Number`, `Description`, `Manufacturer`) + `21` blank separator rows + `2` stray PDF artifact rows without part numbers (rows `45` `'I'` and `46` `'I I\nI'`) + **`1,003` unique valid components** (`100.0%` distinct part numbers).

| Audit Metric | Count | % of 1,003 | Notes |
|---|---:|---:|---|
| 1. Classified Direct MPNs (`PartClassifier == MPN`) | 357 | 35.59% | Includes `8` custom PCB/HAL drawing PNs misclassified as MPN |
| 2. Purely Numeric Part Numbers | 406 | 40.48% | `403` 9-digit (`1889xxxxx` etc.) + `3` 8-digit |
| 3. Internal ERP Identifiers (Numeric + Rev/12NC) | 411 | 40.98% | Excludes `229` `4-4-2` dashed internal IDs (`411 + 229 = 640` `IPN`) |
| 4. All Hyphenated / Revision Numbers | 350 | 34.90% | `229` `4-4-2` internal + `2` `9-digit-rev` + `119` MPN/drawing/assembly |
| 5. Ambiguous Text Identifiers (`PartClassifier == AMBIGUOUS`) | 6 | 0.60% | `MF2510E+1PER 100PPM`, `MF25680E+1PER 100PPM`, `G3INS MOTHER BOARD`, `TNC(F) TO MCX(M)`, `XCVR4 QUAD1553B`, `SAB-0(NL)` |
| 6. PCB & Custom Assembly Identifiers | 13 | 1.30% | `8` classified `MPN` (`SML-1084-*`, `723944-B`, `5148A-10`), `5` `IPN`/`AMBIGUOUS` |
| 7. Single-Manufacturer Components | 486 | 48.45% | Parsed arity `= 1` |
| 8. Multiple-Manufacturer Components | 517 | 51.55% | Arity `2`: `261`, `3`: `152`, `4`: `68`, `5`: `25`, `6`: `9`, `7`: `2` |
| 9. Existing Verified IPN/MPN Mappings (DB) | 26 | 2.59% | `12` single-OEM + `14` multi-OEM (`19` matched in local catalog) |
| 10. Non-MPNs with Genuine Description MPN Clues | 6 | 0.60% | Exact `6` prompt examples (+ `9` family/mech/value tokens) |
| 11. Components with Useful Technical Specifications | 193 | 19.24% | Only `28` among the `646` non-MPN rows |
| 12. Non-MPNs with Generic/Insufficient Info | 617 | 61.52% | Generic nouns (`RESISTOR`, `CAPACITOR`, `CONNECTOR`, `IC`, `SEAL RING`) |

---

## 3. IPN / MPN Classification Breakdown (`1,003` Components)

- **`IPN` (`640` / `63.81%`):** `403` 9-digit ERP codes, `3` 8-digit numeric codes, `229` `4-4-2` internal dashed codes (`1308-*`, `1380-*`, `1440-*`, `1480-*`), `2` 9-digit `-rev` codes (`260947968-B`, `262172829-00`), `2` `185289070 I`, `1` spaced 12NC (`4530 119 101 66`). Correctly blocked from DigiKey.
- **`MPN` (`357` / `35.59%`):** `222` standard alphanumeric, `115` hyphenated OEM MPNs, `20` slash MIL/connector specs (`D38999/*`, `M39003/*`, `JAN*`). **Over-permissive edge found:** `8` custom PCB/HAL items (`SML-1084-12-001/1.00..005/1.00`, `723944-B`, `5148A-10`) pass regex but are custom drawings, not DigiKey COTS MPNs.
- **`AMBIGUOUS` (`6` / `0.60%`):** Descriptive strings/assemblies correctly blocked.
- **Current Gatekeeper Status (`1,003`):** `210 RESOLVED` (`20.94%`) | `284 REQUIRES_MPN_MAPPING` (`28.32%`) | `509 AMBIGUOUS` (`50.75%`).

---

## 4. Solution-Wise Component Counts (`A`–`J`, Mutually Exclusive = `1,003`)

| Method | Status Scope | Count | % of 1,003 | % of Unresolved (`793`) |
|---|---|---:|---:|---:|
| **A. Existing verified IPN-to-MPN mapping** | Resolved | 26 | 2.59% | — |
| **B. Direct MPN and manufacturer verification** | Resolved (`8` custom PCBs flagged for `I`) | 184 | 18.34% | — |
| **C. MPN extraction from description** | Unresolved | 6 | 0.60% | 0.76% |
| **D. Controlled numeric part number search** | Unresolved | 21 | 2.09% | 2.65% |
| **E. Manufacturer and technical specification search** | Unresolved | 22 | 2.19% | 2.77% |
| **F. Manufacturer-specific catalog or drawing investigation** | Unresolved | 76 | 7.58% | 9.58% |
| **G. Multiple-manufacturer candidate resolution** | Unresolved | 146 | 14.56% | 18.41% |
| **H. Company-provided IPN-to-MPN mapping required** | Unresolved | 513 | 51.15% | 64.69% |
| **I. Custom component or PCB documentation required** | Unresolved (`+8` from `B` = `14`) | 6 | 0.60% | 0.76% |
| **J. Insufficient information** | Unresolved | 3 | 0.30% | 0.38% |
| **TOTAL** | **All Valid BOM Components** | **1,003** | **100.00%** | **793 (`100.00%`)** |

---

## 5. Description-Based MPN Clue Analysis

All `6` prompt examples exist verbatim in `July_Software_04B.xlsx` and constitute the **only `6` genuine IC/Opto MPN clues** across all `646` non-MPN rows:

| Sl. No. | IPN | Original Description | Extracted vs. Actual Clue | Classification | Existing Regex Hit? |
|---:|---|---|---|---|---|
| 64 | `185489328` | `INTEGRATED COMPONANT SMT 320C31 DSP` | `320C31` (partial TI `TMS320C31` DSP) | Partial MPN / Family | **No (Missed)** |
| 72 | `185586226` | `INTEGRATED COMPONANT SMT LM2901` | `LM2901` (base MPN; suffix & OEM needed) | Partial / Generic Base MPN | Yes |
| 128 | `186440693` | `OPTO-ISOLATOR SMT HCPL0211 SO8 SP` | `HCPL0211` + `SO8` package | Near-Exact MPN + Package | **No (Missed)** |
| 763 | `1380-0664-01` | `IC,DAC 12-BIT QUAD (664TD-UNI)` | `(664TD-UNI)` -> ADI `AD664TD` | Partial Grade/Suffix Clue | **No (Missed)** |
| 769 | `1380-0845-00` | `IC,OP AMP 16MHZ (845SQ)` | `(845SQ)` -> ADI `AD845SQ` | Partial Grade/Suffix Clue | **No (Missed)** |
| 778 | `1380-7228-01` | `IC, DAC, 8BIT, OCT (AD7228U)` | `AD7228U` (ADI vs Maxim + grade) | Exact Family/Prefix MPN | Yes |

Additional non-MPN description tokens audited (`9` secondary clues, NOT MPNs): `4` 3M connector family clues (`HE10 14CONT/16CONT/20CONT/34C`), `2` Vishay Dale resistor values (`3K01`, `549 OHM`), `1` Hellermann mechanical belt series (`H6P`), `1` British Standard metal seal ring (`BS-A3 20A8`), and `1` internal PCB ref (`95N/50HAC`). Remainder are packages (`TO-5`, `TO39`, `SO8`, `1210`) or generic nouns (`617` rows). **Rule preserved:** partial clues must never auto-approve mappings.

---

## 6. Numeric and Drawing Number Analysis

- **Purely Numeric (`406`):** `403` 9-digit ERP codes (`1889xxxxx` resistors `41`, `1891xxxxx` `22`, `1890xxxxx` `20`, `1853xxxxx` `18`, `1861xxxxx` `12`, `1919xxxxx` `13`, `1927xxxxx` `12`, etc.) + `3` 8-digit codes (`20014341` etc.). These are company ERP material codes rather than OEM MPNs; only `21` single-OEM electronics rows warrant controlled DigiKey numeric keyword trials (`D`), while the remaining `385` require company mappings (`H` / `E`).
- **`4-4-2` Hyphenated Internal Numbers (`229`):** Commodity-classed company numbers (`1308-*` resistors `49`, `1380-*` ICs `27`, `1321-*` capacitors `21`, `1440-*` connectors `21`, `1359-*`, `1480-*` Samtec headers, etc.) — internal ERP identifiers requiring catalog/company cross-references (`F`/`H`), rightly blocked.
- **Standard Hyphenated/Slash OEM MPNs (`135`):** Genuine commercial/MIL MPNs (`87831-1411`, `3-487952-0`, `4101-002`, `ADSP-21060CZ-133`, `D38999/20WE35PB-CA2`, `M39003/01-2792`) are **not** blocked by `PartClassifier` when single-OEM (`B`) and wait only on OEM selection when multi-OEM (`G`). Conversely, `SML-1084-12-001/1.00..005/1.00`, `723944-B` (`HALHYDERABAD`), and `5148A-10` (`Nasik`) should be reclassified as custom drawings (`I`).

---

## 7. Multiple-Manufacturer Analysis (`517` Rows in `1,003` BOM; `503` Unresolved `AMBIGUOUS`)

| Root-Cause Category | Count | % of 517 | Example | Resolution Path |
|---|---:|---:|---|---|
| **Acquisition / Legacy OEM Alias** | 350 | 67.70% | `DRALORIC (VISHAY), VISHAY ELECTRONIC`; `NATIONAL SEMICONDUCTOR, TI` | Legacy/subsidiary brands under one parent; cannot assume MPN equivalence without datasheet check |
| **Multiple Distinct Approved OEMs** | 74 | 14.31% | `ON Semiconductor, ST Micro, NXP` | Legitimate multi-source AVL; requires engineer OEM selection (`G` / company AVL) |
| **Duplicate / Regional Name for Same OEM** | 60 | 11.61% | `GUJRAT POLY AVX(INDIA), Gujrat Poly-Electronics Ltd(INDIA)`; `3M, USA, TROIS M(FRANCE)`; `ST. MICRO, STMICROELECTRONICS` | Same canonical OEM entered twice — strong software recovery candidate without guessing |
| **Manufacturer + Distributor Mixed** | 28 | 5.42% | `RS COMPONENTS`, `Smart electronics Delhi`, `FARNELL`, `ARROW` | Stripping distributor tokens isolates the real OEM without weakening verification |
| **Parser / Source Typo** | 5 | 0.97% | `,DDC, UAS(UNITED STATES)` (`440 BU61688P3-110`, `145802812`, etc.) | `'UAS'` typo for `'USA'` splits DDC into `['DDC', 'UAS(UNITED STATES)']` (`5` rows total) |

**Workflow Recommendation:** Support multi-OEM **separate candidate verification** per row (never auto-picking the first manufacturer and never conflating acquisition aliases with drop-in equivalence).

---

## 8. Company Information Requirements (`Missing Information Analysis`)

- **`~600–690` components (`59.8%–68.8%`) strictly depend on company artifacts:**
  - **ERP Material Master + IPN-to-MPN Table:** `513` Method `H` + `76` Method `F` internal codes (`589` lines).
  - **Approved Manufacturer / Vendor List (AML/AVL) & PO History:** Disambiguating `74` distinct multi-OEM entries + `350` legacy/subsidiary OEM pairs + `28` distributor-tagged items.
  - **Custom PCB Gerber/FAB Drawings & Mechanical Prints:** `13–14` PCB/HAL/plastic mold items (`SML-1084-*`, `236418874`, `260947968-B`, `262172829-00`, `723944-B`, `5148A-10`).
  - **Component Electrical Specifications (BOM Enrichment):** Replacing generic `RESISTOR`/`CAPACITOR`/`INDUCTOR` strings with value/voltage/tolerance/footprint.

---

## 9. Controlled DigiKey Feasibility Test Plan (`46`-Component Sample)

- **Existing DigiKey Client Capabilities (`digikey_client.py`):**
  - Supports **exact MPN keyword search**, **numeric keyword search**, and free-text keyword queries via `POST /products/v4/search/keyword` (`Keywords`, `Limit` up to `50`, `Offset: 0`) and single-PN `GET /products/v4/search/{productNumber}/productdetails`.
  - **Limitations:** No DigiKey API-side Manufacturer ID filter sent in `KeywordSearch` payload (filtering happens post-response in `_evaluate_candidate_match()`), and `_select_best_match()` returns only `1` winner (collapsing multi-match responses to `UNKNOWN` rather than returning a list of unverified candidates).
- **Selected 46-Component Sample (`INDUSTRY_46_COMPONENT_TEST_PLAN.csv`):** `10 Direct MPN + 10 Numeric ID + 10 Hyphenated ID + 6 Description Clues + 10 Spec Search = 46` unique components.
- **Controlled Budget (Zero Calls Executed Now — Awaiting Explicit User Approval):**
  - **Eligible DigiKey Queries in Sample:** **`31` unique queries** (`15` internal generic/PCB rows blocked as `Live DigiKey Appropriate = No`).
  - **Estimated Requests:** **`1` OAuth request** (`max_budget = 2`), **`31` KeywordSearch requests** (`Limit = 10`, duplicate elimination enabled, `max_budget = 35` product calls), `0` Gemini calls, `0` Nexar calls.
  - **Safety Controls & Acceptance Criteria:** Exponential backoff on `429` (`Retry-After`), fail-fast halt on `quota_exhausted`, strict `_evaluate_candidate_match` MPN + canonical OEM acceptance (reject partial MPNs and OEM mismatches), multi-candidate return marked `UNVERIFIED_CANDIDATE` until engineer approval, and `0` persistent DigiKey DB writes (`DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`).

---

## 10. 90% Coverage Feasibility Evaluation

- **Scope of Work Note:** No standalone company SOW file exists in `bom-manager/`; per task directive, **`90%` of `1,003` components = minimum `903` components**.
- **Measured Current Metrics vs. Achievable Bounds:**

| Coverage Dimension | Current Measured (`1,003`) | Short-Term Recoverable (Software Only, No New Company Docs) | Target (`90%` = `903`) Assessment |
|---|---:|---:|---|
| 1. **Local Catalog Coverage** | `19` (`1.89%`) | Static unless catalog populated | Separate from verification |
| 2. **Manufacturer Field Coverage** | `1,003` (`100.0%` raw strings; `546` / `54.4%` clean single-OEM incl. dup dedup) | `~574+` (`57.2%` after distributor & `UAS` cleanup) | Clean OEM data still insufficient without MPN |
| 3. **Resolved Identity Coverage** | `210` (`20.94%`; `202` excluding `8` misclassified PCBs) | **`~290–369` (`28.9%–36.8%`)** via G/C/E/D | **Cannot reach `903` (`90%`) without Company IPN mappings** |
| 4. **Historical Nexar Lifecycle Coverage** | `21` (`2.09%`) | Frozen historical baseline | Preserved read-only |
| 5. **Persisted DigiKey Coverage** | `0` (`0.00%`) | `0` persisted (`DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`) | Transient session only until portal agreement confirmed |
| 6. **Components Requiring Company Docs** | `~600–690` (`59.8%–68.8%`) | Strictly dependent on ERP/AML/PO/Drawings | Mandatory prerequisite for `>= 90%` |
| 7. **Outside DigiKey COTS Scope** | Est. `~150–220` (`15%–22%`) | Custom PCBs (`13`), mech/seals (`~70`), MIL-STD/883 (`~50+`), India-local vendors | Requires supplementary aerospace/mechanical databases |

**Conclusion:** Reaching `90%` component coverage is **not feasible offline from the BOM file alone** because `617` (`61.5%`) rows are opaque internal IDs with generic descriptions. Reaching `90%` is achievable **only by combining** (1) company ERP/AML/AVL/PO IPN-to-MPN ingestion (`+550–650`), (2) multi-OEM & distributor deduplication (`+80–146`), (3) description/spec candidate discovery (`+15–28`), and (4) DigiKey persistent-storage agreement confirmation plus defense/mechanical coverage.

---

## 11. Recommended Implementation Priorities (Not Implemented Yet — Study Only)

| Priority | Method / Change | Components Impacted | Reliability | Est. API Cost | Human Verification? | Source Changes Needed Later |
|---:|---|---:|---|---|---:|---|
| **P1** | **Company ERP / AML / PO Bulk IPN-to-MPN Import (`H`/`F`)** | `589–650` | Very High | `0` API calls | Admin approval (`PartNumberMapping`) | Extend existing CSV/XLSX mapping import workflow |
| **P2** | **Same-OEM Dedup, Distributor Stripping & `'UAS'` Parser Fix (`G`)** | `~93` (`60` same-OEM + `28` dist + `5` `'UAS'`) | High (`>95%`) | `0` extra (`<=1` per MPN) | Minimal (auto-dedup identical canonical OEMs only) | Update `ManufacturerParser` (`UAS`, distributors) & `resolver.py` |
| **P3** | **Per-OEM Candidate Review UI for Multi-Manufacturer MPNs (`G`)** | `~58–74` MPNs | High | `1` per selected OEM | Engineer selects OEM | Reuse `IdentityResolutionPage` to verify per-OEM choice |
| **P4** | **Enhanced Description Clue & Parametric Search Discovery (`C`/`E`)** | `28` (`6` C + `22` E) | Medium-High | `~28` KeywordSearch (`Limit=10`) | Strict engineer approval required | Add multi-candidate list mode to `digikey_client.py` (unverified until approved) |
| **P5** | **Downgrade Custom PCB/HAL Regex False-Positives (`I`)** | `8` misclassified MPNs | High | Saves `8` wasted API calls | N/A | Update `PartClassifier` to block `SML-*`, `/1.00`, `HALHYDERABAD` |
| **P6** | **Controlled Numeric Trial on Single-OEM Electronics (`D`)** | `21` | Low-Medium | `21` KeywordSearch | Strict exact MPN + OEM proof | Manual review workflow only |

---

## 12. Remaining Blockers & Integrity Verification

- **Blockers:** Missing company ERP/AML/PO cross-references (`617` generic internal IPNs); `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`; `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`; MIL/aerospace & mechanical hardware unavailable on DigiKey India.
- **Integrity Verification (After Generating All Deliverables):**
  - `industry_test_data/July_Software_04B.xlsx` SHA-256: `1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa` (unchanged)
  - `backend/bom_manager.db` SHA-256: `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` (unchanged)
  - `industry_100_reverify.db` (`?mode=ro` read-only check): `PRAGMA integrity_check == [('ok',)]`, `PRAGMA foreign_key_check == []`
- **External API Requests Executed:** DigiKey `0` | Gemini `0` | Nexar `0`
