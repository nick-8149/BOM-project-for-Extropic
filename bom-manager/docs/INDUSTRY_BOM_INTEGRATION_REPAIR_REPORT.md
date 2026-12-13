# Industry BOM System — Critical Integration Repair Report

**Date:** 2026-12-08  
**Environment:** Isolated Verification Instance (`BLOCK_EXTERNAL_APIS=True`, `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`)  
**Isolated Database:** `industry_100_reverify.db` (`July_Software_04B_first100_reverify`, BOM ID `abf28973-7a6d-4566-87ef-f234d96c0ed8`)  
**Active Database SHA-256 (Untouched):** `27C0890D4DB7882DF63490A8D3EA93AA5D8BA0C224FE719B9403235D5F1A5D62`  
**Original Excel SHA-256 (Untouched):** `1158196AA134D5753F5ABA20558E26E0DCD85856DB8924FF377911C0AE8D13FA`

---

## 1. Executive Summary

Post-Phase 10 manual browser testing on the 100-component sample from `July_Software_04B.xlsx` exposed systemic disconnects between the SQLite database/backend business rules and what the dashboard, BOM results, identity resolution, lifecycle, compliance, and risk views presented to users. Specifically:

1. **Dashboard KPIs miscalculated scale and match rate** (`19 total / 19 matched / 100%` instead of `100` BOM items, `19` catalog matches, `81` unmatched components, `1` verified manufacturer identity, `99` unresolved identities, and `0%` verified lifecycle coverage).
2. **Identity Resolution returned `0` records** because the endpoint pointed at a missing hardcoded Excel UUID path instead of the authenticated user's persisted `BOMItem` rows, and mapping submissions lacked `manufacturer_name` resolution, blocking admin verification (`400 Bad Request`).
3. **Lifecycle falsely reported `"All active catalog components have stable lifecycle parameters."`** because `LifecyclePage` inspected global catalog `Part` rows (where all `19` had `lifecycle_status=None`), found zero `OBSOLETE`/`NRND` rows, and omitted BOM-scoped coverage, blocked identities, and Nexar vs. DigiKey provenance separation.
4. **Compliance falsely showed `19` parts as `"Compliant"`** (including non-electronic mechanical hardware) because `compliance_info` contained pre-seeded `'Compliant'` rows (`cp-*`) with `NULL` directive reference, certificate link, notes, and verification timestamp — and ORM `default=datetime.utcnow` caused newly created empty rows to appear updated.
5. **Risk Engine scored catalog-matched items at `37.5` (`Low`)** because evidenceless `'Compliant'` rows gave `0.0` compliance risk and catalog string matching (`100%`) gave `0.0` match risk even when `18/19` catalog-matched items had unresolved `IPN`/`AMBIGUOUS` identities.
6. **Remaining Modules** had prototype or crash gaps (`replacement_engine.py` unguarded `None.upper()`, `ReplacementsPage` UI-only review buttons without backend persistence, `PartSearchPage` hiding uploaded BOM components, `alert_engine.py` `datetime`/`date` hazard, and `reports.py` trusting unverified compliance and missing `PartIdentityLifecycle` / parsed BOM MFR provenance).

All identified disconnects were repaired end-to-end while preserving the weighted risk formula (`0.25 / 0.20 / 0.15 / 0.20 / 0.20`), enforcing fail-closed offline isolation (`0` external API calls), and fabricating zero MPN mappings or lifecycle/compliance dates.

---

## 2. Confirmed Defects & Exact Root Causes

| Module | Observed Symptom | Exact Root Cause |
|---|---|---|
| **Dashboard** | Showed `19` total components, `19` matched, `100%` match rate, and `19 Compliant` / `19` Unknown lifecycle. | `dashboard.py` & `DashboardPage.tsx` divided BOM matches (`19`) by global `Part` count (`19`) rather than user BOM items (`100`), conflated catalog string matching with manufacturer identity verification, and counted evidenceless `ComplianceInfo` defaults as compliant. |
| **BOM Results** | Missing original description column, noisy raw manufacturer formatting, opaque risk/confidence rationale. | `BOMItemOut` (`schemas/bom.py` / `endpoints/bom.py`) did not project `parsed_manufacturers`, `part_classification`, `identity_resolution_status`, `identity_lookup_allowed`, or `risk_notes`; `BOMResultsPage.tsx` lacked Description, parsed MFR chips with raw preservation, and Identity status badges. |
| **Identity Resolution** | Displayed `0` records despite `100` uploaded components (`62` ambiguous, `37` requiring MPN mapping, `1` resolved); drafts could not be approved. | `identity_resolution.py` attempted to read a missing hardcoded file `uploads/6004ce57-1c92-4b0e-b4b7-d782630adeb0.xlsx` instead of querying user `BOMItem` records. `IdentityActionDialog.tsx` omitted `manufacturer_id` / `manufacturer_name` when saving DRAFT mappings, causing `part_mappings.py` verification to fail with `400`. |
| **Lifecycle & EOL** | Displayed `"All active catalog components have stable lifecycle parameters."` on `19` unverified parts. | `LifecyclePage.tsx` queried `/api/v1/parts/` (`19` parts with `lifecycle_status=None`) and rendered a fallback "all stable" banner when zero obsolete/NRND rows were found. |
| **Compliance** | Showed `19` parts as RoHS `"Compliant"` (including mechanical parts like seals, belts, mounting pads). | Pre-seeded `compliance_info` rows had `rohs_status='Compliant'` with all evidence fields `NULL`. Existing serializers and `risk_engine.py` / `reports.py` / `alert_engine.py` accepted `rohs_status` without checking directive/certificate/verification evidence. |
| **Risk Assessment** | Catalog-matched items scored `37.5` (`Low`) despite `Unknown` lifecycle, `Unknown` EOL, `100%` unapproved supplier risk, unresolved IPNs, and unverified compliance. | `risk_engine.py` treated evidenceless `'Compliant'` rows as `compliance_risk=0.0` and used catalog string `confidence_score=100%` for `match_confidence_risk=0.0` without penalizing unresolved `IPN`/`AMBIGUOUS` identities. |
| **Replacements / Search / Alerts / Reports** | Unpersisted Accept/Reject review buttons; potential `AttributeError` on `None` lifecycle; BOM search omitted uploaded items; `rohs` export reported fake `'Compliant'`. | `replacement_engine.py` lacked verified-compliance and verified-ACTIVE gates plus `None` guards; `ReplacementsPage.tsx` did not call `submitHumanReplacementReview`; `PartSearchPage.tsx` only queried `/api/v1/parts/search`; `reports.py` and `alert_engine.py` lacked `compliance_policy` checks and `PartIdentityLifecycle` checks. |

---

## 3. Files Changed / Added

### Backend
- **Created:** `bom-manager/backend/app/services/compliance_policy.py` — centralized `has_verified_compliance_evidence()` and `resolve_compliance_record()`, distinguishing verified directives/certificates from `UNVERIFIED_DEFAULT` (`Unknown (Unverified)`) and `MISSING`.
- `bom-manager/backend/app/services/risk_engine.py` — separated catalog confidence (`catalog_confidence`) from identity resolution (`match_confidence_risk >= 50.0` when unresolved), gated `0.0` compliance risk behind verified compliance evidence (`50.0` for `UNVERIFIED_DEFAULT`/`MISSING`), preserved exact weights `0.25/0.20/0.15/0.20/0.20`, and added `risk_contributions`, `identity_status`, `compliance_evidence_status`, and human-readable `notes`.
- `bom-manager/backend/app/schemas/risk.py` & `bom-manager/backend/app/api/v1/endpoints/risk.py` — exposed separated catalog vs. identity confidence, compliance evidence status, and structured factor contributions.
- `bom-manager/backend/app/api/v1/endpoints/dashboard.py` — scoped KPI summary, lifecycle distribution, risk distribution, compliance overview, and supplier risk to the authenticated user's uploaded BOM items when present, separating catalog matches from identity verification and verified lifecycle coverage.
- `bom-manager/backend/app/schemas/bom.py` & `bom-manager/backend/app/api/v1/endpoints/bom.py` — enriched `BOMItemOut` with `parsed_manufacturers`, `part_classification`, `identity_resolution_status`, `identity_lookup_allowed`, and `risk_notes`.
- `bom-manager/backend/app/api/v1/endpoints/identity_resolution.py` — connected `/summary` and `/records` to user `BOMItem` records, added `description`, `proposed_mpn`, `mapping_notes`, `mapping_source`, `bom_id`, and `bom_name`.
- `bom-manager/backend/app/schemas/part_mapping.py` & `bom-manager/backend/app/api/v1/endpoints/part_mappings.py` — accepted `manufacturer_name` to resolve/create `Manufacturer.id` safely on DRAFT mapping creation so Admin approval succeeds cleanly.
- `bom-manager/backend/app/api/v1/endpoints/lifecycle.py` — added `GET /api/v1/lifecycle/bom-summary` with BOM-scoped coverage, blocked identity counts, Historical Nexar vs. DigiKey separation, and `"Not provided"` date handling.
- `bom-manager/backend/app/schemas/part.py` & `bom-manager/backend/app/api/v1/endpoints/parts.py` — added `GET /api/v1/parts/compliance-summary`, `GET /api/v1/parts/bom-search`, and `_serialize_part_with_truthful_compliance` across `list_parts`, `search_parts`, and `get_part`.
- `bom-manager/backend/app/services/replacement_engine.py` — guarded `None.upper()`, required verified `ACTIVE` lifecycle and verified compliance evidence.
- `bom-manager/backend/app/api/v1/endpoints/reports.py` — updated lifecycle/RoHS report builders to use `PartIdentityLifecycle`, `resolve_compliance_record`, and parsed BOM manufacturer fallback.
- `bom-manager/backend/app/services/alert_engine.py` — fixed `datetime`/`date` arithmetic and enforced `resolve_compliance_record` evidence checks.
- **Created:** `bom-manager/backend/tests/test_industry_bom_integration_repair.py` — integration regression suite covering Dashboard truth, BOM item enrichment, Identity Resolution workflow, Compliance evidence rejection, Risk breakdown separation, Lifecycle BOM summary, BOM Search, and RoHS Excel export.
- `bom-manager/backend/tests/test_phase8b_cache_retention.py` — updated synthetic `test_15` fixture (`c-1` directive ref and `PN-UNAVAIL` manufacturer) so Phase 8B tests cache freshness isolation without weakening production identity/compliance guards.

### Frontend
- `bom-manager/frontend/src/pages/DashboardPage.tsx` — updated KPI cards and charts to display BOM items, unique components, catalog matches vs. unmatched, verified manufacturer identities vs. unresolved identities, and verified lifecycle coverage.
- `bom-manager/frontend/src/pages/BOMResultsPage.tsx` — added Original Description column, parsed manufacturer tags with raw string tooltip/preservation, identity classification & resolution badges, separated `Catalog %` + risk basis/notes, and explicit `Missing` quantity display.
- `bom-manager/frontend/src/api/identityClient.ts`, `bom-manager/frontend/src/components/IdentityResolution/IdentityReviewTable.tsx`, `bom-manager/frontend/src/components/IdentityResolution/IdentityActionDialog.tsx` — added Description, Draft MPN preview, mapping notes input, and `manufacturer_name` persistence.
- `bom-manager/frontend/src/pages/LifecyclePage.tsx` — replaced false stability banner with BOM-scoped lifecycle coverage, Unknown/Unverified and Blocked Identity counters, filters, Historical Nexar vs. Current DigiKey tags, and `"Not provided"` EOL dates.
- `bom-manager/frontend/src/pages/CompliancePage.tsx` — added BOM-scoped compliance summary distinguishing verified directives/certificates from `Unknown (Unverified)` / `UNVERIFIED_DEFAULT`.
- `bom-manager/frontend/src/pages/ReplacementsPage.tsx` — wired human Accept/Reject review buttons to `submitHumanReplacementReview` and clarified unverified empty states.
- `bom-manager/frontend/src/pages/PartSearchPage.tsx` — added uploaded BOM search (`/api/v1/parts/bom-search`) alongside catalog part search.

---

## 4. Before & After Verification on the 100-Component Industry BOM

Verified directly against the isolated `industry_100_reverify.db` instance (`http://127.0.0.1:8010`, `BLOCK_EXTERNAL_APIS=True`, logged in as `reverify_tester`) after re-running `POST /api/v1/bom/abf28973-7a6d-4566-87ef-f234d96c0ed8/process`:

| Metric / Endpoint | Before Repair (Reported) | After Repair (Observed) |
|---|---|---|
| **Dashboard Total / Matches** | `19` total / `19` matched (`100%`) | `100` BOM items (`100` unique), `19` catalog matches, `81` unmatched |
| **Dashboard Identity & Lifecycle Coverage** | Not surfaced / conflated with catalog matches | `1` verified manufacturer identity, `99` unresolved identities, `0%` (`0/100`) verified lifecycle coverage |
| **Dashboard Compliance Overview** | `19` false `Compliant` | `0` compliant, `0` non-compliant, `100` `unknown` (`unverified_compliance_count=100`, `19` `UNVERIFIED_DEFAULT`) |
| **Dashboard Risk Distribution** | `19 Low` (`37.5`), `81` Medium | `0 Low`, `100 Medium`, `0 High`, `0 Critical` |
| **BOM Item `120214406` (IPN, Dual MFR, Default Compliance)** | `37.5` (`Low`) | `57.5` (`Medium`): lifecycle `50*0.25=12.5`, EOL `50*0.20=10`, supplier `100*0.15=15`, compliance `50*0.20=10 (UNVERIFIED_DEFAULT)`, match/identity `50*0.20=10 (Catalog 100% / Identity AMBIGUOUS)` |
| **BOM Item `14099084-9` (Resolved MPN, Unverified Compliance)** | `37.5` (`Low`) | `47.5` (`Medium`): match/identity `0*0.20=0 (RESOLVED)`, rest baseline uncertainty including `UNVERIFIED_DEFAULT` compliance |
| **Identity Resolution `/summary` & `/records`** | `0` records (broken file path) | `100` total rows (`98` IPNs, `1` MPN, `1` ambiguous/unknown); `62 AMBIGUOUS`, `37 REQUIRES_MPN_MAPPING`, `1 RESOLVED`; `/records?page_size=150` returns all `100` |
| **Lifecycle `/bom-summary`** | False `"All active catalog components have stable lifecycle parameters."` | `100` BOM items: `0` verified, `0` DigiKey, `0` historical Nexar, `100` unknown/unverified, `99` blocked identities, `0.0%` coverage |
| **Compliance `/compliance-summary` & RoHS XLSX** | `19` `Compliant` | `0` verified compliant, `100` unknown/unverified (`19` evidenceless defaults); `/reports/bom/.../rohs` returns `9101` byte `.xlsx` with only `['Unknown', 'Unknown (Unverified)']` |
| **BOM Search & Alerts & Offline Guard** | Catalog-only search; potential date crash | `/parts/bom-search?q=320C31` returns `1` match; `/alerts/run` created `38` alerts; `/product-info/bom/{id}` blocked `99` identities and blocked the `1` DigiKey OAuth attempt (`actual_digikey_requests=0`, `transmitted=0`) |

---

## 5. Automated Test & Build Results

- **Backend (`cd bom-manager/backend ; .\venv\Scripts\python.exe -m pytest -v`):**
  - **Result:** `178 passed` (`0` failed, `0` skipped, `8.47s`) — includes `test_industry_bom_integration_repair.py` and the full Phases 7–10 + industry suite.
- **Frontend (`cd bom-manager/frontend ; node --test tests/lifecycleProvider.test.mts ; npm run build ; npm run lint`):**
  - **Unit tests:** `6 passed, 0 failed` (`node --test tests/lifecycleProvider.test.mts`).
  - **Production build:** `tsc -b && vite build` passed (`✓ built in 2.46s`).
  - **Lint (`oxlint`):** `0 errors, 23 warnings` across `38` files.

---

## 6. Verification Scope & Remaining Items

- **Verified:** All backend API endpoints on the running isolated backend (`http://127.0.0.1:8010`), CORS origin headers (`Access-Control-Allow-Origin: http://127.0.0.1:5174`), `GET /api/v1/users/me` (`200 OK`), all 178 backend pytest cases, frontend TypeScript/Vite build, frontend unit tests, `oxlint`, HTTP 200 serving of `http://127.0.0.1:5174/`, and SHA-256 immutability of both `bom_manager.db` and `July_Software_04B.xlsx`.
- **Pending Manual / Explicit Approval:**
  1. **Interactive Manual Browser Testing:** Visual layout, table interactions, filters, and modal workflows in the live browser at `http://127.0.0.1:5174` are prepared and await user manual inspection.
  2. **Live External API Verification:** DigiKey Product Information V4, Gemini AI Replacements, and PCN endpoints remain blocked by `BLOCK_EXTERNAL_APIS=True` and unconfirmed subscription/storage flags (`DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False`, `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`).

---

## 7. Running Isolated Test Servers (For Manual Verification)

- **Frontend URL:** `http://127.0.0.1:5174` (pointing `VITE_API_BASE=http://127.0.0.1:8010`)
- **Backend URL:** `http://127.0.0.1:8010` (`industry_100_reverify.db`, `BLOCK_EXTERNAL_APIS=True`)
- **Temporary Admin Credentials:**
  - **Username:** `reverify_tester`
  - **Password:** `Verify#100Bom!`
