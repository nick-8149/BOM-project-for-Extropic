# Phase 5A — Multiple-Manufacturer Identity Resolution Report

**Date:** 2026-12-09  
**Mode:** Strictly Offline Implementation (`BLOCK_EXTERNAL_APIS=True`, `0` Live DigiKey / OAuth / Gemini / Nexar / PCN Calls)  
**Isolated Database:** `industry_100_reverify.db` (Pre-Phase 5A backup SHA-256: `5D86C1C27EB201944AF33C1314CC893BFEEB65DAADAEF7D9FC20477C49490255`; Post-Phase 5A SHA-256: `8905E8C243D1A4C2700F8C32847C0ABBAC1603B6B50ECB8929C9DA80756F9691`)  
**Original BOM Analyzed (Excl. 100-Item Test Upload):** [July_Software_04B.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/industry_test_data/July_Software_04B.xlsx) (`1,003` valid components)  
**Updated Audit Workbook:** [INDUSTRY_PHASE5A_MULTI_OEM_AUDIT.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/INDUSTRY_PHASE5A_MULTI_OEM_AUDIT.xlsx) (`3f6a7c877a8802b270ad918123d9ad66ee6f436ea04ea9216f13b5c1e3b34d87`)

---

## 1. Executive Summary

Phase 5A upgraded the existing BOM Verification and Obsolescence Management System to inspect, evaluate, approve, reject, and isolate **multiple legitimate manufacturer candidates per BOM part number** without automatically choosing the first manufacturer, overwriting existing verified mappings, weakening Phase 4 acquisition/custom-component safeguards, or cross-contaminating lifecycle, compliance, stock, pricing, or risk evidence across manufacturers.

- **Exact 134 Multi-OEM MPN Audit:** Every one of the `134` multiple-manufacturer MPN candidates from `July_Software_04B.xlsx` (`1,003` items) was audited into 7 mutually exclusive primary categories.
- **Zero Artificial Inflation:** Original industry BOM offline reconciliation remains strictly truthful (`215` resolved, `443` ambiguous including the `134` multi-OEM MPN review candidates, `344` requires MPN mapping, `1` requires manufacturer review = `1,003`).
- **Non-Destructive Multi-OEM Storage:** Added the additive table `manufacturer_identity_mappings` (`ManufacturerIdentityCandidate`, unique on `(internal_part_number, canonical_manufacturer)`), avoiding destructive migrations on `part_number_mappings.internal_part_number` while enabling multiple independent `VERIFIED` OEM identities per part number and preserving `part_number_mappings` (`409 Conflict` overwrite guard).
- **End-to-End Verification:** `193` backend tests passed (`test_phase5a_multi_manufacturer_resolution.py` + full suite), `9/9` frontend tests passed, `tsc -b && vite build` passed, `oxlint` reported `0` errors, and Chrome UI verification on `http://127.0.0.1:5174` / `8010` succeeded with `0` HTTP 500s.

---

## 2. Task 10 Investigation: Risk Record Count (`1,187` vs `1,103`)

Database inspection against `industry_100_reverify.db` solved the `1,187` vs `1,103` discrepancy conclusively:
- **Orphaned risk rows (`bom_item_id IS NULL` or missing `bom_items` parent):** `0`
- **Duplicate risk rows per `BOMItem`:** `0` (`1:1` ratio)
- **Exact User & BOM Breakdown:**
  - `reverify_tester` owns `2` BOMs (`July_Software_04B`: `1,003` items/risk rows + `July_Software_04B_first100_reverify`: `100` items/risk rows) = **`1,103` BOM-scoped items**
  - `admin` owns `2` earlier trial BOMs (`42 + 42`) = **`84` admin-scoped items**
  - **Total DB rows:** `1,103 + 84 = 1,187`

All user-facing APIs (`dashboard`, `bom`, `lifecycle`, `identity-resolution`, `parts`) strictly scope queries by `BOM.uploaded_by == current_user.id`. No defect existed and no legitimate historical risk assessments were deleted.

---

## 3. Audit of the 134 Multiple-Manufacturer MPN Candidates (Task 2)

| # | Mutually Exclusive Primary Category | Count | Share of 134 | Key Notes |
|---:|---|---:|---:|---|
| 1 | Same manufacturer with different names | 4 | 3.0% | E.g. `MF2510E`, `MF253.3E`, `MF2556E`, `MF25680E` flagged for raw variant verification |
| 2 | Manufacturer and division | 2 | 1.5% | `D38999/24MC35PN`, `D38999/33-W-15-R` (`AMPHENOL INTERCONNECT INDIA` / `AMPHENOL(FRANCE)`) |
| 3 | Historical or acquired manufacturer | 46 | 34.3% | Maxim/ADI, Microsemi/Microchip, Harris/Renesas, Tusonix/CTS, Neohm/Tyco (`ACQUISITION_PARENT_MAP` safeguarded) |
| 4 | Multiple distinct approved manufacturers | 49 | 36.6% | E.g. `08051A681JA300J` (`Gujarat Poly`, `KYOCERA AVX`), `LM2901`, SMD MLCCs |
| 5 | Standardized military part with multiple possible OEMs | 23 | 17.2% | E.g. `M39003/01-2792`, `CWR11FH476KD`, `8302401FC` requiring QPL OEM confirmation |
| 6 | Manufacturer information requiring correction | 9 | 6.7% | Malformed `SMART MODULATOR TECHNOLOGY(UNITED`, `KRYSTENIL MAKE()`, truncated strings |
| 7 | Insufficient identity evidence | 1 | 0.7% | `SOCOBC-V1-2011` |
| | **Total** | **134** | **100.0%** | **0/134 have pre-existing Nexar rows** |

*(Full per-item audit tabs are included in [INDUSTRY_PHASE5A_MULTI_OEM_AUDIT.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/INDUSTRY_PHASE5A_MULTI_OEM_AUDIT.xlsx).)*

---

## 4. Architecture & Workflow Implementation (Tasks 3–9)

### Schema & Resolver Isolation
- **[models.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/models/models.py):** Added `ManufacturerIdentityCandidate` (`manufacturer_identity_mappings`) keyed by `UniqueConstraint("internal_part_number", "canonical_manufacturer", name="uq_mfr_ident_ipn_mfr")`. Existing primary `part_number_mappings` and historical Nexar `part_identity_lifecycle` records are completely untouched.
- **[resolver.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/resolver.py):**
  - Added `load_mfr_identity_candidates()`, `ensure_mfr_identity_table()`, and `pil_matches_identity(pil, identity)`.
  - Preserves multiple distinct verified OEM identities separately on `ResolvedPartIdentity.verified_identities`.
  - When a caller explicitly queries a single manufacturer (`len(unique_oems) == 1`) that matches one of the verified identities, `IdentityResolver.resolve()` targets that exact OEM; when an unscoped BOM row lists multiple OEMs with >1 verified identity and no primary override, `manufacturer_canonical` stays `None` (`MULTIPLE_VERIFIED_OEMS_USE_PER_OEM_LOOKUP`) so single-OEM lifecycle lookup stays safely blocked until OEM selection.
- **[part_mappings.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/part_mappings.py):** Added explicit `HTTP 409 Conflict` overwrite protection when attempting to create or mutate over an existing `VERIFIED` mapping.

### Manufacturer-Specific Provider Verification & Review Endpoints
- **[digikey_client.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/digikey_client.py) & [digikey_provider.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/digikey_provider.py):** Added `search_keyword_candidates()` and `lookup_candidates()` reusing `_request_product_api()`, `_deduplicate_candidates()`, `_evaluate_candidate_match()`, and `_build_product_data()` to return all deduplicated candidates evaluated per target OEM without auto-collapsing plausible choices.
- **[identity_resolution.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/identity_resolution.py):**
  - `GET /records`: attaches per-OEM `ambiguity_reason`, `candidate_mapping_id`, `candidate_mpn`, `verification_status`, `match_classification`, `verification_evidence`, `decision_action`, `eligible_for_provider_check`, `verified_manufacturer_count`, and `verified_identities`.
  - `POST /records/{bom_item_id}/verify-manufacturer`: user-triggered read-only candidate evaluation (`EXACT_MATCH`, `VERIFIED_ALIAS`, `MULTIPLE_CANDIDATES`, `ACQUISITION_REVIEW_REQUIRED`, `PARTIAL_MPN_MATCH_ONLY`, `MANUFACTURER_MISMATCH`, `NO_MATCH`, or `BLOCKED_OFFLINE` fail-closed when `BLOCK_EXTERNAL_APIS=True`), scoping `PartNumberAlias` checks strictly to the requested `(raw_pn/queried_mpn, canonical_manufacturer)` and setting `auto_approved=False`, `persisted_to_database=False`.
  - `POST /records/{bom_item_id}/manufacturer-decision`: persists explicit review decisions (`ACCEPT`, `REJECT`, `UNRESOLVED`, `REQUEST_COMPANY_DOCS`), enforcing `403` for non-admin direct `ACCEPT` without `save_as_draft=True`, `400` if `verification_evidence` or commercial MPN is missing on `ACCEPT`, custom-component blocking, and `409` overwrite protection against `VERIFIED` records.

### Cross-Manufacturer Evidence Isolation (Backend & Frontend RAM)
- **[bom.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/bom.py), [dashboard.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/dashboard.py), [lifecycle.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/lifecycle.py), [product_info.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/product_info.py), [risk_engine.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/risk_engine.py), [service.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/service.py):**
  - Applied `pil_matches_identity()` across all BOM, Dashboard, Lifecycle, Product Info, and Risk evaluations so Maker A's cached or historical Nexar record never leaks onto Maker B or an unresolved multi-OEM item.
  - `dashboard.py` counts unique BOM lines (one BOM line with multiple verified OEMs still counts as `1` BOM item) and exposes `canonical_manufacturer` in `session_sync_items`.
- **[transientStore.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/utils/transientStore.ts) & [identityClient.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/api/identityClient.ts):**
  - Scoped RAM transient cache by composite key `${_normMfrKey}::${_normPnKey}` (`_transientByMfrPn`) alongside line-ID keying and conflict tracking (`_ambiguousPnKeys`) so an unscoped PN lookup never returns another OEM's `ACTIVE`/`OBSOLETE` status, RoHS compliance, stock, or unit price.
  - Updated `DashboardPage.tsx`, `BOMResultsPage.tsx`, `LifecyclePage.tsx`, `PartSearchPage.tsx`, and `LifecycleStatusCard.tsx` to pass `canonicalManufacturer` into `getTransientVerification`.
- **[IdentityActionDialog.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/IdentityResolution/IdentityActionDialog.tsx) & [IdentityReviewTable.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/IdentityResolution/IdentityReviewTable.tsx):**
  - Displays separated verified OEM cards, per-manufacturer investigation cards with ambiguity explanation, MPN & evidence inputs, user-triggered `Check DigiKey (Candidate Only)`, and `Leave Unresolved`, `Request Docs`, `Reject`, `Accept & Verify` / `Save Draft` controls.

---

## 5. Offline Re-Evaluation of Original 1,003-Component BOM (Task 12)

Processed strictly offline (`BLOCK_EXTERNAL_APIS=True`, excluding the earlier 100-item test upload):

| Resolution / Classification Bucket | Baseline (Phase 4) | Phase 5A Re-Evaluated | Reconciliation Notes |
|---|---:|---:|---|
| **Resolved Identities** | **215** | **215** | Unchanged — candidate review UI never auto-approves or inflates resolved count |
| **Ambiguous (`AMBIGUOUS`)** | **443** | **443** | Includes all **`134`** multi-OEM MPN candidates now reviewable per OEM in UI + non-MPN/text ambiguous rows |
| **Requires MPN Mapping (`REQUIRES_MPN_MAPPING`)** | **344** | **344** | IPNs, internal 4-4-2 catalog IDs, and `8` custom PCB/mechanical items |
| **Requires Manufacturer Review (`REQUIRES_MANUFACTURER_REVIEW`)** | **1** | **1** | Distributor-only entry without OEM |
| **Total Original BOM Components** | **1,003** | **1,003** | Reconciled 100% (`215 + 443 + 344 + 1 = 1,003`) |

Part classification totals across the 1,003 rows: `640` `IPN`, `349` `MPN`, `8` `CUSTOM`, `6` `AMBIGUOUS` (`= 1,003`).

---

## 6. Test Results, Build & Lint (Task 11)

- **Backend Suite (`pytest -q --tb=short` with `BLOCK_EXTERNAL_APIS=True`):** **`193 passed`**, `0 failed`, `0 skipped` (`22.67s`), including all 21 Phase 5A scenarios in [test_phase5a_multi_manufacturer_resolution.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase5a_multi_manufacturer_resolution.py).
- **Frontend Unit Tests (`node --experimental-strip-types --test tests/*.test.mts`):** **`9 passed`**, `0 failed` (including new multi-OEM RAM transient isolation test in [sessionReconciliation.test.mts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/tests/sessionReconciliation.test.mts)).
- **Frontend Build (`tsc -b && vite build`):** Passed cleanly in `2.65s`.
- **Frontend Lint (`oxlint`):** `0 errors` (`24` pre-existing React/hook warnings).

---

## 7. Browser Verification Results (`http://127.0.0.1:5174` / `8010`)

Verified live against the isolated `industry_100_reverify.db` backend (`BLOCK_EXTERNAL_APIS=True`, user `reverify_tester`):
- **Dashboard (`/`)**: Total BOM Items `1103`, Unique Components `1003`, Verified Mfr Identities `216`, Unresolved Identities `887`, Verified Lifecycle `21 / 1103 (1.9%)`, Historical Nexar `21`, Transient DigiKey `0`, `0` console errors, `0` failed API calls — [Dashboard Screenshot](file:///C:/Users/nikhi/.gemini/antigravity/brain/66901dec-0a42-4303-8696-e767767f08a1/.system_generated/steps/91/media_0.png).
- **Identity Resolution (`/identity-resolution`, `M39003/01-2792`)**: Opened `Review OEMs` -> verified all 5 separate OEM cards (`Vishay`, `KEMET`, `KYOCERA AVX`, `Bourns`, `Vishay Precision Group`) with canonical names, `CONFIRMED ALIAS`, MIL QPL ambiguity explanation, evidence fields, and review actions — [Modal Screenshot](file:///C:/Users/nikhi/.gemini/antigravity/brain/66901dec-0a42-4303-8696-e767767f08a1/.system_generated/steps/124/media_0.png).
- **Fail-Closed Offline Guard (`Check DigiKey (Candidate Only)`)**: Returned HTTP `200` with `Provider Check: BLOCKED_OFFLINE | Auto-approved: No | Persisted: No` and `"DigiKey OAuth2 request blocked by fail-closed offline guard."`, leaving DB counters unchanged — [Offline Block Screenshot](file:///C:/Users/nikhi/.gemini/antigravity/brain/66901dec-0a42-4303-8696-e767767f08a1/.system_generated/steps/131/media_0.png).
- **BOM Results, Lifecycle & Supply, Compliance, Part Search**: All views rendered cleanly with `0` HTTP 500s (`0` console errors on Dashboard, BOM Results, Lifecycle & Supply, Compliance, and Part Search) — [BOM Results Screenshot](file:///C:/Users/nikhi/.gemini/antigravity/brain/66901dec-0a42-4303-8696-e767767f08a1/.system_generated/steps/155/media_0.png), [Lifecycle Screenshot](file:///C:/Users/nikhi/.gemini/antigravity/brain/66901dec-0a42-4303-8696-e767767f08a1/.system_generated/steps/165/media_0.png).

---

## 8. Proposed Controlled Phase 5A Live Validation Plan (Task 13 — Awaiting Approval)

Not executed (`0` live requests). Selected **10 representative components** from the `134` multi-OEM MPN audit within a strict maximum budget of **15 DigiKey product requests** and **2 OAuth requests**:

| # | Sl.No | Part Number | Category | Proposed OEM Query | Est. Reqs |
|---:|---:|---|---|---|---:|
| 1 | 896 | `D38999/24MC35PN` | Manufacturer & division | `AMPHENOL INTERCONNECT INDIA PVT. LTD.` (+ `Amphenol` check) | 2 |
| 2 | 422 | `4101-002` | Historical / acquired | `CTS Corporation` | 2 |
| 3 | 447 | `CRG0805F10R` | Historical / acquired | `NEOHM` | 2 |
| 4 | 448 | `CRG0805F130R` | Historical / acquired | `NEOHM` | 2 |
| 5 | 411 | `08051A681JA300J` | Multiple distinct OEMs | `Gujarat Poly-Electronics` | 2 |
| 6 | 412 | `08051C101KA300J` | Multiple distinct OEMs | `Gujarat Poly-Electronics` | 1 |
| 7 | 413 | `08051C102KA300J` | Multiple distinct OEMs | `Gujarat Poly-Electronics` | 1 |
| 8 | 427 | `8302401FC` | Standardized MIL MPN | `AGILENT TECHNOLOGIES` | 1 |
| 9 | 456 | `CWR11FH476KD` | Standardized MIL MPN | `Vishay` | 1 |
| 10 | 415 | `08051C104KA300J` | Mfr info requiring correction | `Gujarat Poly-Electronics` | 1 |
| | | | **Total Proposed Budget** | **10 Components** | **15 Product / <= 2 OAuth** |

- **Acceptance Criteria:** Exact normalized MPN + canonical OEM match (or verified `PartNumberAlias`), single unambiguous product, non-custom, plus human administrator confirmation + independent datasheet/AML evidence.
- **Rejection Criteria:** OEM mismatch, acquisition-only unverified match, partial MPN prefix/suffix, multiple differing variants, or zero hits.

---

## 9. Files Modified & Created

- **Backend:**
  - [models.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/models/models.py)
  - [models.py (identity)](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/models.py)
  - [resolver.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/identity/resolver.py)
  - [identity_resolution.py (schemas)](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/schemas/identity_resolution.py)
  - [identity_resolution.py (endpoints)](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/identity_resolution.py)
  - [part_mappings.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/part_mappings.py)
  - [digikey_client.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/digikey_client.py)
  - [digikey_provider.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/digikey_provider.py)
  - [service.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/lifecycle/service.py)
  - [risk_engine.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/services/risk_engine.py)
  - [bom.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/bom.py)
  - [dashboard.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/dashboard.py)
  - [lifecycle.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/lifecycle.py)
  - [parts.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/parts.py)
  - [product_info.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/app/api/v1/endpoints/product_info.py)
  - [test_phase5a_multi_manufacturer_resolution.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_phase5a_multi_manufacturer_resolution.py)
  - [test_multi_provider.py](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/backend/tests/test_multi_provider.py)
- **Frontend:**
  - [transientStore.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/utils/transientStore.ts)
  - [identityClient.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/api/identityClient.ts)
  - [sessionReconciliation.ts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/utils/sessionReconciliation.ts)
  - [IdentityReviewTable.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/IdentityResolution/IdentityReviewTable.tsx)
  - [IdentityActionDialog.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/IdentityResolution/IdentityActionDialog.tsx)
  - [LifecycleStatusCard.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/components/Lifecycle/LifecycleStatusCard.tsx)
  - [DashboardPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/DashboardPage.tsx)
  - [BOMResultsPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/BOMResultsPage.tsx)
  - [LifecyclePage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/LifecyclePage.tsx)
  - [PartSearchPage.tsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/src/pages/PartSearchPage.tsx)
  - [sessionReconciliation.test.mts](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/frontend/tests/sessionReconciliation.test.mts)

---

## 10. Integrity & Safety Verification

- **Production Database (`bom_manager.db`) SHA-256:** `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` (**Unchanged**)
- **Original Excel (`July_Software_04B.xlsx`) SHA-256:** `1158196aa134d5753f5aba20558e26e0dcd85856db8924ff377911c0ae8d13fa` (**Unchanged**)
- **Isolated DB Integrity (`PRAGMA integrity_check` / `foreign_key_check`):** `ok` / `[]` (`0` violations)
- **Historical Nexar Verified Records Preserved:** `21`
- **Persisted DigiKey Lifecycle Records:** `0` (`DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`)
- **Live External API Calls Executed During Phase 5A:** `0` DigiKey, `0` OAuth, `0` Gemini, `0` Nexar, `0` PCN.
