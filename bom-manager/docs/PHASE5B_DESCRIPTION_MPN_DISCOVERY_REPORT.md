# Phase 5B — Description-Based MPN Discovery and Identity Resolution Report

**Date:** 2026-12-09  
**Mode:** Strictly Offline Development, Auditing & UI Verification (`BLOCK_EXTERNAL_APIS=True`, `BLOCK_GEMINI_APIS=True`, `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`)  
**Scope:** Description-based manufacturer part number (MPN) clue extraction, false-positive technical token rejection, restricted candidate verification safeguards, and UI workflow integration for the 1,003-component original industry BOM (`July_Software_04B.xlsx`). **Zero live DigiKey/Gemini/Nexar/PCN calls executed; Phase 5C (specification-based search) and Phase 6 (company mapping ingestion) were not started.**

---

## 1. Executive Summary

- **Legacy Gap Fixed:** Prior `PartClassifier.extract_mpn_clue()` detected only **2 of 6** primary description clues (`LM2901` and `AD7228U`) and missed **4** (`320C31`, `HCPL0211`, `664TD-UNI`, `845SQ`). Phase 5B upgraded deterministic extraction (`DescriptionClueResult` + `PartClassifier.extract_mpn_clue_details()`) so **6 of 6** primary target clues are recovered along with **4** additional connector-series clues (`HE10`), while strictly rejecting **136** component rows containing false-positive technical specifications, packages, dimensions, MIL headers, and custom drawing tokens (`75` unresolved rows classified solely as `TECHNICAL_SPECS_ONLY_NO_CLUE`).
- **Identity Discipline Preserved:** Confirmed industry BOM identity coverage stays strictly at **215 / 1,003 (21.44%)** offline (`0` auto-approvals, `0` persisted DigiKey rows, `21` historical Nexar rows preserved). Description clues remain explicitly unverified (`EXACT_CLUE_MATCH_UNVERIFIED`) until an authorized administrator approves an identity backed by independent company evidence (ERP/AML/PO + OEM datasheet + orderable suffix verification).
- **Verification Results:**
  - **Backend pytest suite:** `196 passed, 0 failed` (`tests/test_phase5b_description_mpn_discovery.py` + all Phase 1–5A suites).
  - **Frontend verification:** `9 passed, 0 failed` (`node --test`), `oxlint` (`0 errors`), production build `tsc -b && vite build` (`built in 3.04s`).
  - **Browser & API verification:** Verified Dashboard, BOM Results (`1,003` rows), Lifecycle & Supply, Compliance, Part Search, and Identity Resolution (`185586226` / `LM2901` and `185489328` / `320C31`) on the isolated offline stack (`http://127.0.0.1:5174` / `8010`) with **zero HTTP 500s** and **`Auth Calls: 0 • Product Calls: 0`**.

---

## 2. Safety & Baseline Integrity Verification

| Artifact / Check | Location / Command | Verified Result / SHA-256 |
|---|---|---|
| Production Database | `bom-manager/backend/bom_manager.db` | `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` (Unchanged) |
| Original Industry Excel | `bom-manager/industry_test_data/July_Software_04B.xlsx` | `1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa` (Unchanged) |
| Isolated Test DB Backup (Pre-Phase 5B) | `brain/.../scratch/industry_100_reverify_phase5b_pre.db` | `8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691` |
| Isolated Test DB (Post-Phase 5B) | `brain/.../scratch/industry_100_reverify.db` | `8905e8c243d1a4c2700f8c32847c0abbac1603b6b50ecb8929c9da80756f9691` (Zero writes) |
| SQLite Integrity & FKs | `PRAGMA integrity_check` / `foreign_key_check` | `ok` / `0` violations |
| Historical Nexar Evidence | `part_identity_lifecycle` (`provider='nexar'`, `VERIFIED`) | `21` rows preserved |
| Persisted DigiKey Rows | `part_identity_lifecycle` (`provider='digikey'`) | `0` rows |
| Existing Verified Mappings | `part_number_mappings` | `26 VERIFIED`, `1 DRAFT` preserved (`0` `manufacturer_identity_mappings`) |
| External API Runtime Flags | Backend env (`8010`) & `pytest` | `BLOCK_EXTERNAL_APIS=True`, `BLOCK_GEMINI_APIS=True`, `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False` |

---

## 3. Original 1,003-Component BOM Audit (100-Item Upload Excluded)

Audit workbook generated: `docs/INDUSTRY_PHASE5B_DESCRIPTION_CLUE_AUDIT.xlsx` (`SHA-256: 08fb35ee41a45adeb36f09436d5ff8bb8cae16f27eebb6f16dafe7d51aae5020`, 7 worksheets: `Summary`, `All_1003_Audit`, `Primary_6_Components`, `Additional_Clues`, `Rejected_False_Positives`, `Manufacturer_Review`, `Proposed_Live_Validation`).

### 3.1 Mutually Exclusive Phase 5B Reconciliation (All 1,003 Components)

| Primary Phase 5B Category | Count | Share of 1,003 | Notes |
|---|---:|---:|---|
| `ALREADY_RESOLVED_IDENTITY` | 215 | 21.44% | Existing verified identity (includes 2 rows that also have description clues) |
| `RELIABLE_FULL_MPN_CLUE` | 1 | 0.10% | `1380-7228-01` (`AD7228U`) — still unverified until package/grade & OEM confirmed |
| `PARTIAL_MPN_CLUE` | 3 | 0.30% | `186440693` (`HCPL0211`), `1380-0664-01` (`664TD-UNI`), `1380-0845-00` (`845SQ`) |
| `PRODUCT_FAMILY_CLUE` | 2 | 0.20% | `185489328` (`320C31`), `185586226` (`LM2901`) |
| `AMBIGUOUS_CLUE` | 4 | 0.40% | `HE10` connector series lock/clip rows (`185341250`, `185374080`, `185752578`, `186352421`) |
| `CUSTOM_DOCUMENTATION_REQUIRED` | 17 | 1.70% | Custom bare PCBs and HAL aircraft drawings |
| `TECHNICAL_SPECS_ONLY_NO_CLUE` | 75 | 7.48% | Descriptions contain technical/package/drawing values rejected as MPNs |
| `NO_USEFUL_IDENTITY_CLUE` | 686 | 68.40% | Generic descriptions requiring company ERP/AML IPN-to-MPN mapping |
| **Total Reconciled Components** | **1,003** | **100.00%** | Exact 1,003 reconciliation (`215 + 1 + 3 + 2 + 4 + 17 + 75 + 686 = 1,003`) |

### 3.2 Identity Resolution & Part Classification Baseline (Original 1,003 Rows)

- **Identity Resolution Status:** `RESOLVED = 215`, `AMBIGUOUS = 443`, `REQUIRES_MPN_MAPPING = 344`, `REQUIRES_MANUFACTURER_REVIEW = 1` (`Total = 1,003`).
- **Part Number Types:** `IPN = 640`, `MPN = 349`, `CUSTOM = 8`, `AMBIGUOUS = 6` (`Total = 1,003`).
- **Secondary Indicators:**
  - Unresolved rows with multiple OEMs: `483`
  - Component rows with rejected false-positive tokens (all rows / unresolved rows): `136` / `89`
  - Rows with separated distributor entries: `27`

*(Implementation note from audit: in `July_Software_04B.xlsx`, column `Sl. No.` carries `763, 769, 778` for the `1380-*` rows, while imported `BOMItem.serial_number` values around row 700 are offset by `-1` at `762, 768, 777`. Auditing and UI queries filter strictly by `original_part_number` rather than serial number.)*

---

## 4. Detailed Findings: Primary 6 Clues & Additional Clues

### 4.1 The 6 Primary Target Components

| Excel Sl.No / DB SN | Original IPN | Original Description | Parsed OEMs | Extracted Clue | Clue Classification | Rejected Tech Tokens |
|---:|---|---|---|---|---|---|
| 64 / 64 | `185489328` | `INTEGRATED COMPONANT SMT 320C31 DSP` | `TEXAS INSTRUMENTS (NSC)(UNITED STATES)` | `320C31` | `PRODUCT_FAMILY_CLUE` | — |
| 72 / 72 | `185586226` | `INTEGRATED COMPONANT SMT LM2901` | `TEXAS INSTRUMENTS (NSC)(UNITED STATES)`; `ST. MICRO ELECTRONICS(SWITZERLAND)`; `ON Semiconductor (Motorola)(UNITED` | `LM2901` | `PRODUCT_FAMILY_CLUE` | — |
| 128 / 128 | `186440693` | `OPTO-ISOLATOR SMT HCPL0211 SO8 SP` | `Avago Technologies(UNITED STATES)` | `HCPL0211` | `PARTIAL_MPN_CLUE` | `SO8` |
| 763 / 762 | `1380-0664-01` | `IC,DAC 12-BIT QUAD (664TD-UNI)` | `ANALOG DEVICES, USA(UNITED STATES)` | `664TD-UNI` | `PARTIAL_MPN_CLUE` | `12-BIT` |
| 769 / 768 | `1380-0845-00` | `IC,OP AMP 16MHZ (845SQ)` | `ANALOG DEVICES, USA(UNITED STATES)` | `845SQ` | `PARTIAL_MPN_CLUE` | `16MHZ` |
| 778 / 777 | `1380-7228-01` | `IC, DAC, 8BIT, OCT (AD7228U)` | `ANALOG DEVICES, USA(UNITED STATES)`; `MAXIM(UNITED STATES)` | `AD7228U` | `FULL_MPN_CANDIDATE` | — |

Key investigation guarantees enforced for these 6 targets:
1. `320C31` and `HCPL0211` are **never** auto-expanded into guessed prefixes/suffixes (`TMS320C31...`, `HCPL-0211-000E`).
2. `LM2901` keeps TI, STMicroelectronics, and ON Semiconductor strictly separate during per-OEM candidate lookup; package and temperature grades are not assumed equivalent.
3. `HCPL0211` (`Avago Technologies`) remains subject to Phase 4/5A Avago/Broadcom acquisition review (`ACQUISITION_REVIEW_REQUIRED` unless a verified alias exists).
4. `664TD-UNI` and `845SQ` preserve their extracted parenthesized form without auto-prepending `AD`.
5. `AD7228U` (`FULL_MPN_CANDIDATE`) remains unverified until ADI vs Maxim OEM selection, package, and grade suffix are confirmed by company records.

### 4.2 Additional Clues & Rejected False-Positive Samples

- **Additional Clues Discovered (`4` rows):**
  - `185341250` (`LOCK METAL P CONN FEM HE10 16CONT`), `185374080` (`... HE10 20CONT`), `185752578` (`... HE10 14CONT`), `186352421` (`CLIP LOCK P CONN FEM HE10 34C`) for `3M, USA(UNITED STATES); TROIS M(FRANCE)` -> extracted `HE10` as `AMBIGUOUS_CLUE` (connector series code only; rejects contact tokens `16CONT`, `20CONT`, `14CONT`, `34C`).
- **False-Positive Spec/Package/Drawing Tokens Rejected (Verified Unresolved Examples):**
  - Electrical specs & packages rejected across both tests and the 1,003-row audit: `220UH` (`186221382`), `1206` (`185333068`), `127` (`185274925`), `1553` (`186438309`), `H6P` (`185958625`), `SO8` (`186440693`), `12-BIT` (`1380-0664-01`), `16MHZ` (`1380-0845-00`), as well as `3300PF`, `549 OHM`, `3K01`, `12V`, `DIP16`, `TO39`, `64KX8`, `200NS`, and PCB/drawing refs.

---

## 5. Code Changes & Architectural Safeguards

| Area | File Modified | Summary of Phase 5B Changes |
|---|---|---|
| Clue Extraction Engine | `bom-manager/backend/app/services/identity/part_classifier.py` | Added `DescriptionClueResult` dataclass, `PartClassifier.extract_mpn_clue_details()`, and updated `extract_mpn_clue()` with deterministic clue classification (`FULL_MPN_CANDIDATE`, `PARTIAL_MPN_CLUE`, `PRODUCT_FAMILY_CLUE`, `AMBIGUOUS_CLUE`, `NO_RELIABLE_CLUE`) and technical-token filtering. |
| Identity API Schemas | `bom-manager/backend/app/schemas/identity_resolution.py` | Extended `IdentityResolutionRecord` with `clue_raw`, `clue_classification`, `clue_extraction_reason`, `clue_requires_suffix_review`, `clue_evidence_requirements` and `ManufacturerVerifyResponse` with `is_clue_discovery`, `clue_classification`, `clue_search_note`. |
| Identity API Endpoints & Gatekeeper | `bom-manager/backend/app/api/v1/endpoints/identity_resolution.py` | Surfaced clue metadata in `GET /records`; hardened `POST /records/{bom_item_id}/verify-manufacturer` with `permitted_query_tokens` gate (blocks arbitrary unapproved search terms on IPNs with HTTP 400), `EXACT_CLUE_MATCH_UNVERIFIED` separation from verified `EXACT_MATCH`, `mfr_mismatch_count` outcome priority before partial matches (`LM2901` ST vs TI -> `MANUFACTURER_MISMATCH`), and trivial-evidence validation in `manufacturer-decision`. |
| Frontend API Client | `bom-manager/frontend/src/api/identityClient.ts` | Added TypeScript fields for Phase 5B clue metadata (`clue_raw`, `clue_classification`, `clue_extraction_reason`, `clue_requires_suffix_review`, `clue_evidence_requirements`, `is_clue_discovery`, `clue_search_note`). |
| Identity Review Table | `bom-manager/frontend/src/components/IdentityResolution/IdentityReviewTable.tsx` | Displays `Clue (Unverified): <clue>` and clue-classification badge (`PRODUCT FAMILY CLUE`, `PARTIAL MPN CLUE`, `FULL MPN CANDIDATE`, `AMBIGUOUS CLUE`) on unresolved rows without inflating resolved metrics. |
| Identity Review Modal | `bom-manager/frontend/src/components/IdentityResolution/IdentityActionDialog.tsx` | Renders unverified clue box, extraction reason, required independent evidence checklist, `Use Clue for Candidate Check` quick-fill button, and per-OEM investigation cards for both multi-OEM and single-OEM clue IPNs (`showCandidateInvestigationCards`). |
| Phase 5B Automated Tests | `bom-manager/backend/tests/test_phase5b_description_mpn_discovery.py` | New Phase 5B regression test suite (`2` test functions covering 30 scenarios: extraction, classification, OCR/spec rejection, arbitrary-query blocking, `EXACT_CLUE_MATCH_UNVERIFIED`, manufacturer mismatch isolation, RBAC/non-admin blocking, and zero persistence). |

---

## 6. Verification & Test Evidence

### 6.1 Automated Test Suites (`BLOCK_EXTERNAL_APIS=True`)

- **Backend Targeted Suite (`pytest tests/test_phase5b_description_mpn_discovery.py -v --tb=short`):**
  - `test_1_to_14_description_clue_extraction_classification_and_false_positive_rejection` — **PASSED**
  - `test_15_to_30_restricted_discovery_isolation_security_and_safeguards` — **PASSED** (`2 passed` functions covering 30 scenarios in `2.28s`).
- **Backend Full Suite (`pytest -q --tb=short`):**
  - **`196 passed, 0 failed`** in `12.25s`.
- **Frontend Unit Tests (`node --test tests\lifecycleProvider.test.mts tests\sessionReconciliation.test.mts`):**
  - **`9 passed, 0 failed`** in `1489.96ms`.
- **Frontend Lint & Build:**
  - `npm run lint` (`oxlint`): **`0 errors`** (`24 warnings`).
  - `npm run build` (`tsc -b && vite build`): **Succeeded** (`built in 3.04s`).

### 6.2 Browser & Live Isolated Endpoint Checks (`http://127.0.0.1:5174` -> `http://127.0.0.1:8010`)

- **Application Pages Verified (Read-Only):**
  - **Dashboard:** Shows `TOTAL BOM ITEMS: 1103` (`1003 unique • 19 catalog parts`), `TOTAL BOMS: 2` (`July_Software_04B` `1003 items`, `July_Software_04B_first100_reverify` `100 items`), `VERIFIED MFR IDENTITIES: 216`, `UNRESOLVED IDENTITIES: 887`, `VERIFIED LIFECYCLE COVERAGE: 21 / 1103 (1.9%)`, `Auth Calls: 0 • Product Calls: 0`.
  - **BOM Results, Lifecycle & Supply, Compliance, Part Search:** Rendered cleanly with zero console errors and zero HTTP 500s (`1103` Compliance Unknown / Unverified, `1082` Lifecycle Unknown / Unverified).
- **Identity Resolution Clue Workflow Verified (`/identity-resolution`):**
  - Searched `185586226`: table row showed `Clue (Unverified): LM2901` + `PRODUCT FAMILY CLUE` pill across 3 OEMs; modal rendered `Description MPN Clue (Unverified): LM2901`, extraction reason, 3 required evidence bullets, and 3 `Per-Manufacturer Identity Investigation` cards.
  - Clicked `Use Clue for Candidate Check` (populated `LM2901` into all 3 OEM candidate inputs); clicked `Check DigiKey (Candidate Only)` once on `TEXAS INSTRUMENTS (NSC)(UNITED STATES)`, receiving HTTP `200` with fail-closed offline response: `Provider Check: BLOCKED_OFFLINE | Clue Candidate Only (PRODUCT_FAMILY_CLUE) | Auto-approved: No | Persisted: No` — `"DigiKey OAuth2 request blocked by fail-closed offline guard."`. Closed dialog without saving.
  - Searched `185489328`: table row showed `Clue (Unverified): 320C31` + `PRODUCT FAMILY CLUE` pill cleanly.
  - API spot checks confirmed `185586226` (`LM2901` / `PRODUCT_FAMILY_CLUE`), `185489328` (`320C31` / `PRODUCT_FAMILY_CLUE`), and `1380-7228-01` (`AD7228U` / `FULL_MPN_CANDIDATE`) all return `clue_requires_suffix_review: true` cleanly with zero HTTP 500s.

---

## 7. Proposed Controlled Live Validation Plan (NOT EXECUTED)

Requires explicit user authorization before enabling live DigiKey requests. Budget ceiling: **≤ 12 KeywordSearch calls** (`10` planned) + **≤ 2 OAuth calls**, `0` Gemini, `0` Nexar, `0` ProductDetails, `0` PCN, `0` database mutations:

| # | Excel Sl.No | IPN | Extracted Clue | Clue Class | Target Manufacturers / Role | Planned KeywordSearch Calls |
|---:|---:|---|---|---|---|---:|
| 1 | 541 | `BLM18AG102SN1D` | Positive Control | `VERIFIED_POSITIVE_CONTROL` | `Murata Electronics` (control; abort remaining calls on failure) | 1 |
| 2 | 64 | `185489328` | `320C31` | `PRODUCT_FAMILY_CLUE` | `Texas Instruments` | 1 |
| 3 | 72 | `185586226` | `LM2901` | `PRODUCT_FAMILY_CLUE` | `Texas Instruments`, `STMicroelectronics`, `ON Semiconductor / onsemi` (separate candidate checks) | 3 |
| 4 | 128 | `186440693` | `HCPL0211` | `PARTIAL_MPN_CLUE` | `Avago Technologies` (expect `ACQUISITION_REVIEW_REQUIRED` vs Broadcom unless alias exists) | 1 |
| 5 | 763 | `1380-0664-01` | `664TD-UNI` | `PARTIAL_MPN_CLUE` | `Analog Devices` | 1 |
| 6 | 769 | `1380-0845-00` | `845SQ` | `PARTIAL_MPN_CLUE` | `Analog Devices` | 1 |
| 7 | 778 | `1380-7228-01` | `AD7228U` | `FULL_MPN_CANDIDATE` | `Analog Devices`, `Maxim Integrated` (separate OEM & acquisition boundary check) | 2 |
| **Total** | — | — | — | — | **Control + 6 Primary Clue Targets** | **10** |

---

## 8. Remaining Limitations & Next Step Boundary

- **Company Mapping Coverage Remains Required:** Only `10` unresolved rows in the 1,003-component BOM yield extractable description clues (`6` primary targets + `4` `HE10` connector series). The remaining `778` unresolved components (`686` generic descriptions, `75` spec-only descriptions, `17` custom PCB/drawing items) require Phase 5C specification-assisted discovery (for the `75` spec-rich rows) and company ERP/AML IPN-to-MPN documentation (`Phase 6`).
- **No Unverified Auto-Approval:** Clue candidate matches (`EXACT_CLUE_MATCH_UNVERIFIED`) never verify lifecycle, compliance, pricing, or risk until an administrator explicitly approves a documented mapping.
- **Boundary:** Phase 5B is complete offline. **Isolated offline servers remain running on `http://127.0.0.1:5174` and `http://127.0.0.1:8010` (`BLOCK_EXTERNAL_APIS=True`), awaiting explicit user approval before conducting controlled live validation.**
