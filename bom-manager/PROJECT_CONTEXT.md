# BOM Verification & Obsolescence Management System — Project Context & DigiKey Migration Analysis

> [!IMPORTANT]
> **Historical Baseline Document + Phase 10 Status Note:** Sections 1–11 below document the original **2026-12-01 pre-migration Nexar snapshot** for architectural traceability. As of **Phase 10 (2026-12-08)**, live Nexar integration and credentials have been decommissioned in favor of **DigiKey Product Information V4** (`LIFECYCLE_PROVIDER=digikey`), Phase 8A–10 security, upload, export, alert, and deterministic AI replacement controls are implemented (`173` backend tests / `6` frontend tests passing offline), `21` historical Nexar records remain preserved as `HISTORICAL — NOT RECENTLY VERIFIED`, and `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED=False` / `DIGIKEY_PCN_ENDPOINT_CONFIRMED=False`. See `README.md`, `docs/ARCHITECTURE.md`, and `docs/DIGIKEY_PHASE10_FINAL_PRODUCTION_READINESS_REPORT.md` for current state.

**Generated:** 2026-12-01 (Baseline Snapshot; Phase 10 Status Note added 2026-12-08)  
**Analysis Scope:** Read-only inspection of source code, SQLite database schema/data, configuration, tests, and Git history.  
**Security Notice:** All credentials, API keys, client secrets, tokens, and passwords in this document are replaced with `REDACTED`.

---

## 1. Project Overview

### 1.1 Purpose and Objectives
The **BOM Verification & Obsolescence Management System** (`BOM Verification cum Obsolescence Manager`) is a full-stack engineering platform for analyzing electronic Bills of Materials (BOMs). Its primary objectives are:
1. Ingest multi-format engineering BOM spreadsheets (`.xlsx`, `.xls`, `.csv`) with inconsistent headers and multi-manufacturer strings.
2. Classify part numbers into Manufacturer Part Numbers (**MPN**) vs. Internal Part Numbers (**IPN**) and enforce human-verified IPN-to-MPN mappings prior to external API calls.
3. Prevent wasted API quota and false matches via a deterministic **Identity Safety Gatekeeper** and a **Database-First** lookup cache.
4. Retrieve component lifecycle statuses (Active, NRND, EOL, Obsolete) via a pluggable provider layer (currently **Nexar**, planned migration to **DigiKey Product Information V4**).
5. Score component and BOM-level sourcing, compliance, and obsolescence risks (0–100).
6. Recommend replacement components using deterministic catalog filtering and an **AI Smart Replacement Engine** (Google Gemini).
7. Maintain a human-in-the-loop controlled alias review workflow with immutable audit logging.

### 1.2 Existing Features & Functionalities
| Domain | Implemented Features | Verification Status |
|---|---|---|
| **Authentication & RBAC** | JWT (HS256) login (`/api/v1/auth/login`), registration (`/api/v1/auth/register`), bcrypt password hashing, admin role guard (`get_current_active_admin`). | Verified in `app/api/v1/endpoints/auth.py`, `app/core/security.py`, `app/api/v1/deps.py` |
| **BOM Ingestion & Matching** | Excel/CSV dynamic header detection, PN/manufacturer normalization, 4-level local catalog matching (Exact, Normalized, MFR+MPN, RapidFuzz fuzzy), BOM item status tracking. | Verified in `app/services/bom_parser.py`, `bom_normalizer.py`, `bom_processor.py`, `matcher.py` |
| **Identity Resolution & Gatekeeping** | `PartClassifier` (IPN vs MPN), `ManufacturerParser` (parenthesis-aware comma split), `ManufacturerCanonicalizer` (in-memory alias dict), `PartNumberMapping` (DRAFT $\rightarrow$ VERIFIED/REJECTED), `IdentityResolver.can_lookup_lifecycle`. | Verified in `app/services/identity/*`, `app/api/v1/endpoints/part_mappings.py` |
| **Lifecycle Integration** | Abstract `LifecycleProvider`, `LifecycleProviderRegistry`, `MockLifecycleProvider`, `NexarClient` (OAuth2 + GraphQL), `NexarLifecycleProvider`, `LifecycleService` (gatekeeper + DB-first cache + batch BOM lifecycle processing). | Verified in `app/services/lifecycle/*`, `app/api/v1/endpoints/lifecycle.py` |
| **Alias & Variant Governance** | Two-phase alias review (`AliasReviewCandidate` $\rightarrow$ `DRAFT` `PartNumberAlias` $\rightarrow$ `VERIFIED`/`REJECTED`), mandatory evidence ($\ge 5$ chars), strict blocking of `QUALIFICATION_VARIANT`, `AuditLog` persistence. | Verified in `app/api/v1/endpoints/aliases.py`, `frontend/src/pages/AdminPage.tsx` |
| **Risk Scoring** | Multi-factor weighted risk score (`0–100`: Lifecycle 25%, EOL 20%, Compliance 20%, Match Confidence 20%, Supplier 15%), prioritizing verified `PartIdentityLifecycle` over catalog seed data. | Verified in `app/services/risk_engine.py` |
| **AI Smart Replacements** | RapidFuzz candidate pre-selection + Google Gemini structured JSON compatibility analysis + conversational explanation chat + human review persistence. | Verified in `app/services/ai/*`, `app/api/v1/endpoints/ai_replacements.py` |
| **Catalog, PCNs, Reports, Alerts** | Parts/Manufacturers/Suppliers CRUD, Document/PCN management, 4 Excel export reports (`availability`, `lifecycle`, `rohs`, `country-of-origin`), Alert engine & alert management endpoints. | Verified in `endpoints/parts.py`, `pcn.py`, `reports.py`, `alerts.py` (Note: `alert_engine.py` has missing settings attributes — see Section 10) |
| **Frontend SPA** | 16 routes covering Dashboard, BOM Upload/Results, Identity Resolution, Catalog Search/Detail, Lifecycle, Compliance, Replacements, AI Replacements, Alerts, Reports, Manufacturers, Suppliers, Admin. | Verified in `frontend/src/App.tsx` |

### 1.3 Complete Technology Stack
- **Backend Language & Runtime:** Python 3.13 (observed `Python 3.13.5` in local `venv` and `.pyc` tags; README notes 3.11–3.13)
- **Backend Web Framework:** FastAPI `0.115.12`, Uvicorn `0.34.3`, python-multipart `0.0.20`
- **ORM & Database:** SQLAlchemy `2.0.41` (Asyncio), `aiosqlite` `0.21.0`, SQLite (`bom_manager.db`), Alembic `1.16.1` (installed in `requirements.txt`, not actively used for migrations; ad-hoc Python migration scripts used instead)
- **Validation & Configuration:** Pydantic `2.11.4`, Pydantic-Settings `2.9.1`
- **HTTP Client:** `httpx` `0.28.1` (async requests to Nexar OAuth2 and GraphQL endpoints)
- **Data Processing & Matching:** `pandas` `2.3.0`, `openpyxl` `3.1.5`, `rapidfuzz` `3.13.0`
- **Security:** `python-jose[cryptography]` `3.4.0` (JWT HS256), `passlib[bcrypt]` `1.7.4`, `bcrypt` `4.3.0`
- **AI SDK:** `google-generativeai` (imported lazily inside `app/services/ai/providers.py`, **missing from `requirements.txt`**)
- **Testing:** `pytest` `8.3.5`, `pytest-asyncio` `0.26.0`, `anyio`
- **Frontend Languages & Frameworks:** React `19.2.8`, TypeScript `~6.0.2`, React Router DOM `7.18.2`
- **Frontend Build & Tooling:** Vite `8.2.0` (Rolldown), `@vitejs/plugin-react` `6.0.4`, `oxlint` `1.75.0`
- **Frontend Styling & UI:** TailwindCSS `4.3.3` (`@tailwindcss/postcss`), `autoprefixer` `10.5.4`, `lucide-react` `1.33.0`, `recharts` `3.10.1`, `react-dropzone` `20.1.1`

### 1.4 Current Implementation Status
- **Stable & Operational:** Core FastAPI backend, React frontend (`frontend/dist/` built), 13 backend test files (with isolated temporary SQLite test DB via `tests/conftest.py`), and `backend/bom_manager.db` containing **21 verified real Nexar lifecycle records**, **26 verified IPN/MPN mappings**, **102 alias records**, **92 alias review candidates**, and **2 trial BOMs (42 items each)**.
- **Paused State:** Development paused at Step 55 baseline (`backend/bom_manager_backup_20261026_002631_step55_pre.db` created `2026-10-26`, identical to current `bom_manager.db`).
- **Stubbed / Unconfigured:** Secondary lifecycle providers (`z2data`, `siliconexpert`), `OpenAIProvider`, `OllamaProvider`, SMTP email alerts.

---

## 2. Project Structure

*(Note: Git repository top-level is `scratch/`, which contains `bom-manager/`, `Reports/`, `audit_db_integrity.py`, `db_audit_result.json`, and an outer `README.md`. The application project root is `bom-manager/`.)*

### 2.1 Directory Tree (`bom-manager/`)
```text
bom-manager/
├── .gitignore
├── README.md
├── docs/
│   ├── ARCHITECTURE.md                  # Pipeline, alias workflow, multi-provider design docs
│   └── HANDOVER.md                      # Operations, backup, env, and test handover guide
├── backend/
│   ├── .env                             # Active environment config (secrets REDACTED)
│   ├── .env.example                     # Template environment configuration
│   ├── requirements.txt                 # Python dependencies
│   ├── bom_manager.db                   # Active SQLite database (1,671,168 bytes)
│   ├── bom_manager.db.backup_*          # Multiple point-in-time DB backups (6 files)
│   ├── app.db / bom.db / sqlite.db      # Empty 0-byte leftover DB files (technical debt)
│   ├── init_db.py                       # Creates SQLAlchemy tables via Base.metadata.create_all
│   ├── seed_data.py                     # Seeds demo manufacturers, suppliers, and synthetic parts
│   ├── uploads/                         # Uploaded BOM spreadsheets (.xlsx, .csv)
│   ├── [~33 standalone scripts]         # One-off POCs, migrations, audits, batch runners (steps 18-46)
│   ├── tests/                           # Pytest suite (13 test files + conftest.py)
│   │   ├── conftest.py                  # Session-scoped isolated temp SQLite DB & get_db override
│   │   ├── test_alias_api.py            # Controlled alias workflow tests
│   │   ├── test_alias_candidates.py     # Pending alias candidate conversion/rejection tests
│   │   ├── test_data_integrity.py       # Real-data protection & mock quarantine tests
│   │   ├── test_identity.py             # Classifier, parser, canonicalizer, gatekeeper tests
│   │   ├── test_identity_api.py         # Identity summary & records endpoint tests
│   │   ├── test_isolation.py            # Verifies tests never mutate active bom_manager.db
│   │   ├── test_lifecycle.py            # MockLifecycleProvider & LifecycleService tests
│   │   ├── test_lifecycle_db_lookup.py  # DB-first lookup behavior tests
│   │   ├── test_multi_provider.py       # Provider registry, adapter, fallback orchestration tests
│   │   ├── test_nexar_client.py         # NexarLifecycleData, normalization, match evaluation tests
│   │   ├── test_nexar_provider_activation.py # Provider activation & diagnostic summary tests
│   │   └── test_step44_provenance_and_refresh.py # 401 token refresh & risk provenance priority tests
│   └── app/
│       ├── main.py                      # Backend entrypoint (FastAPI app, CORS, /health, /users/me)
│       ├── config.py                    # Pydantic Settings singleton
│       ├── database.py                  # Async SQLAlchemy engine, sessionmaker, Base, get_db
│       ├── core/
│       │   └── security.py              # Bcrypt hashing & JWT HS256 token creation
│       ├── models/
│       │   ├── __init__.py              # Exports models + PartIdentityLifecycle
│       │   ├── models.py                # Core SQLAlchemy ORM models (19 tables)
│       │   └── lifecycle.py             # PartIdentityLifecycle ORM model
│       ├── schemas/                     # Pydantic request/response schemas (10 files)
│       │   ├── alias.py, bom.py, identity_resolution.py, manufacturer.py,
│       │   ├── part.py, part_mapping.py, pcn.py, risk.py, supplier.py, user.py
│       ├── api/v1/
│       │   ├── api.py                   # Aggregates 15 APIRouter modules under /api/v1
│       │   ├── deps.py                  # OAuth2PasswordBearer, get_current_user, get_current_active_admin
│       │   └── endpoints/               # 15 route modules
│       │       ├── ai_replacements.py, alerts.py, aliases.py, auth.py, bom.py,
│       │       ├── dashboard.py, identity_resolution.py, lifecycle.py, manufacturers.py,
│       │       ├── part_mappings.py, parts.py, pcn.py, reports.py, risk.py, suppliers.py
│       └── services/
│           ├── alert_engine.py          # Multi-rule alert evaluator
│           ├── bom_normalizer.py        # Part number & manufacturer string normalization
│           ├── bom_parser.py            # Pandas Excel/CSV parser & flexible column mapper
│           ├── bom_processor.py         # Persists uploaded file, BOM header, and BOMItems
│           ├── excel_exporter.py        # OpenPyXL styled Excel report builder
│           ├── matcher.py               # 4-level local catalog matching engine
│           ├── replacement_engine.py    # Deterministic & AI-candidate retrieval
│           ├── risk_engine.py           # Weighted risk calculation (0-100)
│           ├── ai/                      # Gemini AI replacement analysis & explanation service
│           │   ├── __init__.py, prompts.py, providers.py, replacement_service.py, schemas.py
│           ├── identity/                # Identity classification, parsing, canonicalization, gatekeeper
│           │   ├── __init__.py, manufacturer_canonicalizer.py, manufacturer_parser.py,
│           │   ├── models.py, part_classifier.py, resolver.py
│           └── lifecycle/               # Provider abstraction, registry, Nexar client/adapter, service
│               ├── __init__.py, mock_provider.py, models.py, nexar_client.py,
│               ├── nexar_provider.py, provider.py, registry.py, service.py
└── frontend/
    ├── index.html                       # HTML root shell
    ├── package.json / package-lock.json # Node dependencies & scripts
    ├── vite.config.ts                   # Vite bundler config (default React plugin, no proxy)
    ├── tsconfig.json / tsconfig.app.json / tsconfig.node.json
    ├── tailwind.config.js / postcss.config.js / .oxlintrc.json
    └── src/
        ├── main.tsx                     # React DOM mount point
        ├── App.tsx                      # BrowserRouter, AuthProvider, ToastProvider, 16 protected routes
        ├── index.css                    # Global styles & Tailwind directives
        ├── api/
        │   ├── client.ts                # Generic fetch wrapper (API_BASE='http://127.0.0.1:8000')
        │   └── identityClient.ts        # Identity resolution, mapping, and lifecycle API client
        ├── context/
        │   ├── AuthContext.tsx          # JWT localStorage state & /api/v1/users/me hydration
        │   └── ToastContext.tsx         # Toast notifications
        ├── layouts/
        │   └── Layout.tsx               # Collapsible sidebar, unread alerts badge, sign-out modal
        ├── components/
        │   ├── AIComparisonModal.tsx, AIExplanationChat.tsx, AIReviewModal.tsx
        │   ├── LifecycleBadge.tsx, RoHSBadge.tsx
        │   ├── IdentityResolution/
        │   │   ├── IdentityActionDialog.tsx, IdentityReviewTable.tsx, LifecycleLookupStatus.tsx
        │   └── Lifecycle/
        │       └── LifecycleStatusCard.tsx
        └── pages/
            ├── AdminPage.tsx, AIReplacementsPage.tsx, AlertsPage.tsx, BOMResultsPage.tsx,
            ├── BOMUploadPage.tsx, CompliancePage.tsx, DashboardPage.tsx, IdentityResolutionPage.tsx,
            ├── LifecyclePage.tsx, LoginPage.tsx, ManufacturersPage.tsx, Pages.tsx (unused stub),
            ├── PartDetailPage.tsx, PartSearchPage.tsx, ReplacementsPage.tsx, ReportsPage.tsx,
            └── SuppliersPage.tsx
```

### 2.2 Key Entry Points & Configuration Files
- **Backend Entry Point:** `bom-manager/backend/app/main.py` (instantiates `FastAPI`, configures `CORSMiddleware`, mounts `api_router` at `/api/v1`, exposes `/health` and `/api/v1/users/me`).
- **Frontend Entry Point:** `bom-manager/frontend/src/main.tsx` $\rightarrow$ `bom-manager/frontend/src/App.tsx`.
- **Configuration Files:**
  - `backend/app/config.py` (`Settings` via `pydantic_settings.BaseSettings`, reads `backend/.env`).
  - `backend/requirements.txt` (backend packages).
  - `frontend/package.json` (frontend packages and scripts: `dev`, `build`, `lint`, `preview`).
  - `frontend/vite.config.ts` (minimal `@vitejs/plugin-react` config; no API proxy configured).

---

## 3. System Architecture

### 3.1 Component Communication
1. **Frontend $\leftrightarrow$ Backend:** React SPA runs on `http://localhost:5173` and sends direct browser `fetch()` calls to `http://127.0.0.1:8000` (configured in `frontend/src/api/client.ts:1` and `ReportsPage.tsx:34`). Protected endpoints require `Authorization: Bearer <JWT>`. CORS is enabled in `backend/app/main.py:21-27` using `settings.cors_origins_list`.
2. **Backend $\leftrightarrow$ Database:** Async SQLAlchemy (`create_async_engine`) communicates with local SQLite (`backend/bom_manager.db`) via `aiosqlite`.
3. **Backend $\leftrightarrow$ External APIs:**
   - **Nexar API (Lifecycle):** `NexarClient` uses `httpx.AsyncClient` to obtain an OAuth2 token (`https://identity.nexar.com/connect/token`) and query GraphQL (`https://api.nexar.com/graphql`).
   - **Google Gemini API (AI Replacements):** `GeminiProvider` in `app/services/ai/providers.py` uses `google-generativeai` (`generate_content_async`) with `settings.AI_API_KEY`.

### 3.2 Architecture & Data Flow Diagrams

```mermaid
flowchart LR
    User[Engineer Browser :5173] -->|JWT REST Fetch| API[FastAPI Backend :8000]
    API -->|Async SQLAlchemy| DB[(SQLite bom_manager.db)]
    API -->|BOM Upload| Disk[(backend/uploads/)]
    API -->|Identity Gatekeeper + DB Cache Miss| ProviderReg[LifecycleProviderRegistry]
    ProviderReg -->|LIFECYCLE_PROVIDER=nexar| Nexar[Nexar OAuth2 + GraphQL]
    ProviderReg -->|LIFECYCLE_PROVIDER=mock| Mock[MockLifecycleProvider]
    API -->|AI Replacement Analysis| Gemini[Google Gemini API]
```

### 3.3 BOM Upload, Processing, and Lifecycle Analysis Workflow

```mermaid
flowchart TD
    A[POST /api/v1/bom/upload] --> B[bom_parser.parse_and_validate_bom]
    B --> C[Save raw file to UPLOAD_DIR + Create BOM & BOMItem rows]
    C --> D[POST /api/v1/bom/bom_id/process]
    D --> E[matcher.find_match against local Part catalog]
    E --> F[risk_engine.calculate_bom_item_risk]
    F --> F1{Verified PartIdentityLifecycle?}
    F1 -- Yes --> F2[Use Real Provider Status/EOL]
    F1 -- No --> F3[Baseline Uncertainty Risk 50.0]
    
    D -. Separate Trigger .-> G[POST /api/v1/lifecycle/batch/bom_id]
    G --> H[Deduplicate PN + MFR pairs]
    H --> I[IdentityResolver.resolve]
    I --> J{can_lookup_lifecycle?}
    J -- False --> K[Persist BLOCKED in part_identity_lifecycle]
    J -- True --> L{DB Hit in part_identity_lifecycle?}
    L -- Yes --> M[Return cached record: DATABASE_HIT]
    L -- No --> N[LifecycleProviderRegistry -> NexarLifecycleProvider]
    N -- EXACT_MATCH / VERIFIED_ALIAS --> O[Persist SUCCESS + VERIFIED]
    N -- CLOSE_MATCH / NO_MATCH --> P[Return None -> Persist FAILED]
    N -- HTTP/GraphQL Error --> Q[Persist FAILED - Halt fallback]
```

**Detailed Processing Mechanics:**
1. **Upload (`bom_processor.py`):** `BOMUploadPage.tsx` submits multipart `FormData` to `POST /api/v1/bom/upload`. `parse_and_validate_bom()` validates `.csv`/`.xlsx`/`.xls` extensions, scans Excel rows for header keywords (`part number`, `mpn`, `p/n`, etc.) to skip title rows, renames columns dynamically, drops rows without part numbers, and persists `BOM` + `BOMItem` records.
2. **Catalog Matching & Risk (`bom.py:103-157`):** Immediately after upload, `BOMUploadPage.tsx` calls `POST /api/v1/bom/{id}/process`. Each `BOMItem` runs through `matcher.find_match()` (local `parts` catalog only, 4 levels) and `calculate_bom_item_risk()`.
3. **Batch External Lifecycle Resolution (`lifecycle.py:98-114`):** Triggered manually from `BOMResultsPage.tsx` ("Fetch Component Lifecycles" button $\rightarrow$ `POST /api/v1/lifecycle/batch/{bom_id}`). It deduplicates `(original_part_number, original_manufacturer)` pairs, resolves identity, applies the gatekeeper, checks `part_identity_lifecycle` DB cache, calls the active `LifecycleProvider` (`nexar` or `mock`), and upserts `PartIdentityLifecycle`.
4. **Re-scoring Gap:** Note that running `POST /api/v1/lifecycle/batch/{bom_id}` updates `part_identity_lifecycle`, **but does NOT automatically re-run `calculate_bom_item_risk()`** unless `/bom/{id}/process` is called again.

---

## 4. Existing Nexar API Integration

### 4.1 All Files Containing Nexar-Related Code
**Active Application Code (`backend/app/` and `frontend/src/`):**
1. `backend/app/config.py` (lines 63–69): `NEXAR_CLIENT_ID`, `NEXAR_CLIENT_SECRET`, `LIFECYCLE_PROVIDER`.
2. `backend/app/services/lifecycle/nexar_client.py` (lines 1–314): Complete Nexar OAuth2 + GraphQL client, normalization, and match classifier.
3. `backend/app/services/lifecycle/nexar_provider.py` (lines 1–123): `NexarLifecycleProvider(LifecycleProvider)` adapter.
4. `backend/app/services/lifecycle/registry.py` (lines 25, 40–53): Lazy factory `_create_nexar_provider` and registry lookup.
5. `backend/app/services/lifecycle/__init__.py` (lines 10, 23): Exports `NexarLifecycleProvider`.
6. `backend/app/services/lifecycle/service.py` (lines 65–121, 175, 195, 219–220, 263–265, 290): Hardcoded `"nexar"` DB-hit check, provider exclusion check, `ACTUAL_NEXAR_REQUEST` execution type, `actual_nexar_requests` counter.
7. `backend/app/api/v1/endpoints/lifecycle.py` (lines 31–36, 65–66, 108): `/provider/info` (`is_nexar_active`, `nexar_configured`), `/lifecycle/{ipn}` fallback message/source `"nexar"`.
8. `backend/app/services/risk_engine.py` (lines 12, 24, 35, 65–66, 178): Hardcoded `pil_record.provider == "nexar"` check and assessment note.
9. `backend/app/api/v1/endpoints/dashboard.py` (lines 49, 184, 338, 341): Filters `p.provider == "nexar"`, emits `item_provenance = "nexar"`, `verified_nexar_records`, `is_nexar_active`.
10. `backend/app/models/models.py` (line 124): Comment referencing `"nexar"`.
11. `frontend/src/api/identityClient.ts` (lines 128, 150–151): `actual_nexar_requests`, `is_nexar_active`, `nexar_configured`.
12. `frontend/src/pages/BOMResultsPage.tsx` (lines 220, 225, 304–309, 340): Displays `Nexar API Calls`, `ACTUAL_NEXAR_REQUEST` badge, `is_nexar_active`, `nexar_configured`.
13. `frontend/src/components/LifecycleBadge.tsx` (line 41): Maps `source === 'nexar'` to `'Real Nexar'`.
14. `frontend/src/pages/DashboardPage.tsx` (line 538): Maps `item.provenance === 'nexar'` to `'Nexar'`.

**Configuration & Tests:**
- `backend/.env` & `backend/.env.example`
- `backend/tests/test_nexar_client.py`, `test_nexar_provider_activation.py`, `test_multi_provider.py`, `test_step44_provenance_and_refresh.py`, `test_data_integrity.py`, `test_lifecycle_db_lookup.py`, `test_alias_api.py`, `test_alias_candidates.py`

**Standalone / Historical Scripts (outside `app/`):**
- `backend/nexar_poc.py`, `test_nexar.py`, `run_single_live_nexar_test.py`, `step18_poc.py`, `step19_poc.py`, `step21_pipeline.py`, `step23_pipeline.py`, `step28_pipeline.py`, `step30_validate.py`, `step32_audit.py`, `step46_single_live_test.py`, `diagnose.py`, `safety_check.py`, `test_alias_lookup.py`, `migrate_step29.py`, `backup_step44.py`, `verify_db.py`.

### 4.2 Nexar Authentication, Token Generation, and Refresh Mechanism
From `backend/app/services/lifecycle/nexar_client.py`:
- **Endpoints (`lines 14–15`):**
  - Token URL: `https://identity.nexar.com/connect/token`
  - GraphQL URL: `https://api.nexar.com/graphql`
- **OAuth2 Grant (`lines 69–92`):** Uses `client_credentials` form-encoded POST (`grant_type`, `client_id`, `client_secret`) via `httpx.AsyncClient`. Stores `self.access_token` in memory on the `NexarClient` instance (singleton inside `provider_registry._providers["nexar"]`).
- **Token Expiration & Refresh (`lines 161–162, 201–208`):**
  - `NexarClient` does **not** parse or store `expires_in` from the token response.
  - Instead, it lazily authenticates if `self.access_token` is `None`.
  - On HTTP `401` from `NEXAR_GRAPHQL_URL`, it clears `self.access_token = None`, calls `await self.authenticate()`, updates the `Authorization: Bearer` header, and retries the GraphQL POST **exactly once**. If HTTP `401` persists, it raises `NexarClientError`.

```python
# backend/app/services/lifecycle/nexar_client.py:69-92
    async def authenticate(self) -> str:
        """Obtain an OAuth2 access token."""
        self._check_credentials()
        auth_data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret
        }
        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(NEXAR_AUTH_URL, data=auth_data)
                if response.status_code != 200:
                    if response.status_code == 400:
                        raise NexarClientError("Invalid credentials provided to Nexar.")
                    raise NexarClientError(f"Authentication failed: {response.text}")
                token_data = response.json()
                self.access_token = token_data.get("access_token")
                return self.access_token
            except httpx.RequestError as e:
                raise NexarClientError(f"Network error during authentication: {str(e)}")
```

```python
# backend/app/services/lifecycle/nexar_client.py:201-208
                if response.status_code == 401:
                    logger.info("Nexar access token expired or invalid (HTTP 401). Refreshing token and retrying once...")
                    self.access_token = None
                    await self.authenticate()
                    headers["Authorization"] = f"Bearer {self.access_token}"
                    response = await client.post(NEXAR_GRAPHQL_URL, json=payload, headers=headers)
                    if response.status_code == 401:
                        raise NexarClientError("Access token expired or invalid after authentication retry.")
```

### 4.3 GraphQL Query, Request & Response Formats
From `backend/app/services/lifecycle/nexar_client.py:165-195`:
```graphql
query GetLifecycle($mpn: String!) {
    supSearchMpn(q: $mpn, limit: 5) {
        results {
            part {
                id
                mpn
                manufacturer {
                    name
                }
                specs {
                    attribute {
                        shortname
                    }
                    displayValue
                }
            }
        }
    }
}
```
- **Request Payload:** `{"query": query, "variables": {"mpn": mpn}}` with `Authorization: Bearer <token>` and `Content-Type: application/json`.
- **Response Parsing (`lines 220–293`):**
  - Reads `data["data"]["supSearchMpn"]["results"]` (up to 5 candidate parts).
  - Iterates candidates and calls `_evaluate_match(manufacturer, mpn, res_mfr, res_mpn, verified_aliases)`:
    - Normalizes strings via `_safe_normalize_mpn()` (`re.sub(r'[^A-Z0-9]', '', mpn.upper())`, **does NOT strip suffixes**).
    - `EXACT_MATCH`: Normalized MPN equals returned MPN, and normalized requested manufacturer is a substring of returned manufacturer (or vice versa).
    - `VERIFIED_ALIAS`: Matches an entry in `verified_aliases` on both MPN and manufacturer.
    - `CLOSE_MATCH`: Substring MPN match OR exact MPN with manufacturer mismatch.
    - `NO_MATCH`: Otherwise.
  - Parses `specs[]` by `attribute.shortname.lower()`:
    - `"lifecyclestatus"` $\rightarrow$ `raw_status` $\rightarrow$ `_normalize_status()` (`ACTIVE`, `NRND`, `EOL`, `OBSOLETE`, `UNKNOWN`).
    - `"eoldate"`, `"endoflife"` $\rightarrow$ `eol_date`.
    - `"lasttimebuy"`, `"ltbdate"` $\rightarrow$ `ltb_date`.
    - `"lastshipdate"` $\rightarrow$ `last_ship_date`.
  - Sets `source_url = f"https://octopart.com/search?q={returned_mpn}"` (constructed string, not from API).
  - Adapter safety check (`nexar_provider.py:76-84`): `NexarLifecycleProvider.lookup()` **rejects** `CLOSE_MATCH` and `NO_MATCH` by returning `None`, accepting only `EXACT_MATCH` or `VERIFIED_ALIAS`.

### 4.4 Retrieval of Pricing, Stock, Manufacturer/Supplier, and Datasheets
- **Pricing Retrieval:** **Not implemented.** The Nexar GraphQL query does not request `sellers` or `offers` or `prices`, and there are no price columns in any SQLAlchemy model.
- **Stock / Availability Retrieval:** **Not implemented via Nexar.** `NexarLifecycleProvider.lookup()` (`nexar_provider.py:120`) hardcodes `availability_status=None`. (`nexar_poc.py:73` explicitly confirms: `Availability: NOT_RETURNED (not requested in query)`.)
- **Manufacturer & Supplier Retrieval:** Nexar query requests only `part.manufacturer.name`. It does **not** fetch distributor/seller lists (`sellers`, `company`, `inventoryLevel`). Local `suppliers` / `part_suppliers` tables are currently empty (`0` rows).
- **Datasheet & Technical Specification Retrieval:** Nexar query requests `specs { attribute { shortname } displayValue }`, but `nexar_client.py` only inspects the 4 lifecycle/date attributes listed above and discards all other technical specs and does not request `bestDatasheet` or `documents`.

### 4.5 Error Handling, Caching, and Rate-Limit Management
- **Error Handling (`nexar_client.py:201-219, 312-313`):**
  - HTTP `401` $\rightarrow$ refresh token & retry once; raise `NexarClientError` on second `401`.
  - HTTP `429` $\rightarrow$ raise `NexarClientError("Rate limit exceeded.")`.
  - Any non-`200` HTTP status $\rightarrow$ raise `NexarClientError`.
  - GraphQL `"errors"` key $\rightarrow$ raise `NexarClientError`.
  - `httpx.RequestError` $\rightarrow$ raise `NexarClientError`.
  - `LifecycleService.lookup_identity()` catches exceptions, sets `execution_type="FAILED"`, `lookup_status="FAILED"`, and **blocks fallback** to secondary providers so system errors never mask provider failures (`service.py:126-132`).
- **Caching:** Persistent **Database-First Lookup** in `part_identity_lifecycle` (`service.py:58-83`). No TTL/expiration invalidation exists; once a verified record is cached, it is returned indefinitely without calling Nexar. There is no in-memory TTL cache for component data.
- **Rate-Limit Management:** No client-side rate limiter, semaphore, or exponential backoff exists. Protection relies solely on gatekeeping (`can_lookup_lifecycle`), BOM-level deduplication of `(PN, MFR)` pairs (`service.py:182-190`), and DB-first caching.

---

## 5. Database

### 5.1 Database Technology
- **Engine:** SQLite (`backend/bom_manager.db`, size `1,671,168` bytes) accessed asynchronously via `sqlite+aiosqlite:///./bom_manager.db`.
- **ORM:** SQLAlchemy 2.0 declarative models (`app/models/models.py`, `app/models/lifecycle.py`).
- **PostgreSQL Readiness:** `database.py` and `.env.example` support switching `DATABASE_URL` to `postgresql+asyncpg://...`, though `Part` / `LifecycleInfo` / `Alert` rely on string UUIDs (`generate_uuid()`) and SQLite-compatible types (`JSON`, `VARCHAR`, `DATETIME`).

### 5.2 Complete Database Schema & Current Row Counts (Read-Only Verified)

| Table Name | Rows | Primary Key | Foreign Keys | Key Columns & Purpose |
|---|---|---|---|---|
| `users` | 2 | `id` | — | `username`, `email`, `password_hash`, `role` (`admin`, `engineer`), `is_active`, timestamps. |
| `parts` | 19 | `id` | — | `part_number` (unique), `description`, `category`, `package_type`, `standard_cert`, `notes`. |
| `manufacturers` | 27 | `id` | — | `name` (unique), `code`, `country_of_origin`, `website`. |
| `part_manufacturers` | 19 | `id` | `part_id` $\rightarrow$ `parts`, `manufacturer_id` $\rightarrow$ `manufacturers` | `manufacturer_part_number`, `is_primary`. |
| `suppliers` | 0 | `id` | — | `name` (unique), `code`, `location`, `contact_email`, `contact_phone`, `status`, `is_authorized`. |
| `part_suppliers` | 0 | `id` | `part_id` $\rightarrow$ `parts`, `supplier_id` $\rightarrow$ `suppliers` | `supplier_part_number`, `is_approved`. |
| `lifecycle_info` | 19 | `id` | `part_id` (unique) $\rightarrow$ `parts` | Catalog-level lifecycle: `lifecycle_status`, `eol_date`, `years_to_eol`, `last_verified`, `source`, `provider` (default `'seed/demo'`), `source_url`, `raw_status`, `raw_response`, `verification_status` (default `'UNVERIFIED'`), `match_type`, `confidence_score`, `last_time_buy_date`, `last_ship_date`. |
| `compliance_info` | 19 | `id` | `part_id` (unique) $\rightarrow$ `parts` | `rohs_status`, `rohs_directive_ref`, `certificate_link`, `notes`. |
| `documents` | 0 | `id` | `part_id` $\rightarrow$ `parts` | `document_type`, `title`, `file_path`, `url`. |
| `pcns` | 0 | `id` | `part_id` $\rightarrow$ `parts` | `pcn_number`, `change_type`, `description`, `effective_date`, `status`, `document_link`. |
| `boms` | 2 | `id` | `uploaded_by` $\rightarrow$ `users` | `name`, `filename`, `file_path`, `status`, `total_items`, `matched_items`, `unmatched_items`, `review_items`, `uploaded_at`, `processed_at`. |
| `bom_items` | 84 | `id` | `bom_id` $\rightarrow$ `boms`, `matched_part_id` $\rightarrow$ `parts` | `serial_number`, `original_part_number`, `original_manufacturer`, `original_supplier`, `original_description`, `quantity`, `validation_status`, `confidence_score`, `suggested_part_number`, `suggested_supplier`, `action_taken`, `notes`. |
| `risk_assessments` | 84 | `id` | `part_id` $\rightarrow$ `parts`, `bom_item_id` (unique) $\rightarrow$ `bom_items` | `overall_risk_score`, `risk_level`, `lifecycle_risk`, `eol_risk`, `supplier_risk`, `compliance_risk`, `counterfeit_risk`, `match_confidence_risk`, `notes`, `assessed_at`. |
| `replacement_candidates` | 0 | `id` | `original_part_id`, `replacement_part_id` $\rightarrow$ `parts`, `reviewed_by` $\rightarrow$ `users` | `reason`, `confidence_score`, `action_taken`, `ai_score`, `ai_confidence`, `ai_summary`, `ai_reasoning`, `ai_warnings` (JSON), `ai_missing_data` (JSON), `ai_validation_required` (JSON), `ai_compatibility` (JSON), `analysis_model`, `review_comments`. |
| `part_number_mappings` | 27 | `id` | `manufacturer_id` $\rightarrow$ `manufacturers`, `verified_by` $\rightarrow$ `users` | `internal_part_number` (unique in ORM), `manufacturer_part_number`, `mapping_source`, `mapping_confidence`, `verification_status` (`26 VERIFIED`, `1 DRAFT`), `verified_at`, `notes`. |
| `part_identity_lifecycle` | 63 | `id` | `mapping_id` $\rightarrow$ `part_number_mappings` | `internal_part_number` (unique in ORM), `manufacturer`, `manufacturer_part_number`, `lookup_status`, `error_reason`, `provider`, `retrieved_at`, `lifecycle_status`, `product_status`, `is_obsolete`, `is_discontinued`, `end_of_life_date`, `availability_status`, `match_type`, `verification_status`. |
| `part_number_aliases` | 102 | `id` | — | `requested_manufacturer`, `requested_mpn`, `returned_manufacturer`, `returned_mpn`, `variant_type`, `verification_status` (`25 VERIFIED`, `65 DRAFT`, `12 REJECTED`), `evidence`, `verified_by`. |
| `alias_review_candidates` | 92 | `id` | `reviewer` $\rightarrow$ `users` | `requested_manufacturer`, `requested_mpn`, `returned_manufacturer`, `returned_mpn`, `proposed_variant_type`, `provider` (all 92 = `'nexar'`), `evidence`, `review_status` (`50 PENDING`, `28 CONVERTED_TO_DRAFT`, `14 REJECTED`). |
| `audit_logs` | 194 | `id` | — (`user_id` relaxed) | `user_id`, `action`, `entity_type`, `entity_id`, `old_values` (JSON), `new_values` (JSON), `ip_address`, `created_at`. |
| `alerts` | 0 | `id` | `part_id`, `bom_id`, `pcn_id` | `alert_type`, `severity`, `title`, `message`, `risk_score`, `status`, `is_read`, `dedup_key` (unique), `metadata_json`. |

### 5.3 How Component Data Is Stored & Nexar-Specific Dependencies
- **Dual Storage Model:**
  1. **Catalog Model (`parts` + `lifecycle_info` + `compliance_info`):** Holds global reference parts (19 rows). `lifecycle_info` has provenance columns (`provider`, `source`, `source_url`, `raw_status`, `raw_response`, `verification_status`, `match_type`, `confidence_score`), currently populated with seed/demo catalog statuses and ignored for production BOM risk by `risk_engine.py` (Step 49 integrity rule).
  2. **Identity-Scoped Lifecycle Cache (`part_identity_lifecycle`):** Holds real external lookup outcomes keyed by `internal_part_number` (63 rows: **21 `SUCCESS` with `provider='nexar'`**, `41 BLOCKED`, `1 FAILED`).
- **Nexar-Specific Data & Coupling in DB:**
  - `part_identity_lifecycle.provider`: 21 existing records store `"nexar"`.
  - `part_identity_lifecycle.product_status`: Stores Nexar-formatted strings such as `"Production (Last Updated: 4 days ago)"`.
  - `alias_review_candidates.provider`: All 92 rows store `"nexar"`.
  - `risk_assessments.notes`: Stored strings `"Risk evaluated using verified Nexar lifecycle data."`.
  - Note: `part_identity_lifecycle` does **not** have columns for `raw_response`, `source_url`, `ltb_date`, `last_ship_date`, `unit_price`, or `stock_quantity` (unlike `lifecycle_info`, which has `source_url`, `raw_response`, `last_time_buy_date`, `last_ship_date`).

---

## 6. Frontend

### 6.1 Pages & Components Inventory
**Pages (`frontend/src/pages/`):**
- `LoginPage.tsx` (`/login`): Username/password OAuth2 login form.
- `DashboardPage.tsx` (`/`): Portfolio KPIs, Recharts Pie/Bar charts, attention table, compliance bars, EOL timeline, recent BOMs, sourcing risk, replacement opportunities, recent alerts.
- `BOMUploadPage.tsx` (`/upload`): Drag-and-drop CSV/Excel upload + automatic `/process` trigger.
- `BOMResultsPage.tsx` (`/bom/:bomId`): BOM item table, status filters, and **Component Lifecycle Resolution** panel (`POST /api/v1/lifecycle/batch/{bomId}`).
- `IdentityResolutionPage.tsx` (`/identity-resolution`): Summary KPIs + `IdentityReviewTable` + `IdentityActionDialog`.
- `PartSearchPage.tsx` (`/search`): Local catalog keyword search (`/api/v1/parts/search`).
- `PartDetailPage.tsx` (`/parts/:partId`): Specs, manufacturers, EOL forecast, supplier channels.
- `LifecyclePage.tsx` (`/lifecycle`): Filters local catalog parts with EOL/NRND/Obsolete concerns.
- `CompliancePage.tsx` (`/compliance`): RoHS compliance KPIs and table.
- `ReplacementsPage.tsx` (`/replacements`): Deterministic pin-compatible candidate viewer.
- `AIReplacementsPage.tsx` (`/ai-replacements`): Gemini AI replacement analyzer, comparison modal, review modal, explanation chat.
- `AlertsPage.tsx` (`/alerts`): Intelligent alert inbox & trigger button.
- `ReportsPage.tsx` (`/reports`): Downloads `.xlsx` exports from `/api/v1/reports/bom/{id}/{type}`.
- `ManufacturersPage.tsx` (`/manufacturers`): Manufacturer list & creation form.
- `SuppliersPage.tsx` (`/suppliers`): Supplier list & creation form.
- `AdminPage.tsx` (`/admin`): Tabbed view for `Users` and `Alias Review` (pending candidates + registered aliases).
- `Pages.tsx`: Legacy unused placeholder components.

**Components (`frontend/src/components/`):**
- `LifecycleBadge.tsx`: Renders colored status pill + provenance sub-label.
- `RoHSBadge.tsx`: Renders RoHS compliance pill.
- `Lifecycle/LifecycleStatusCard.tsx`: Fetches `GET /api/v1/lifecycle/{ipn}` and displays `lookup_status`, `lifecycle_status`, `availability_status`, `is_obsolete`, `is_discontinued`, `source`, `retrieved_at`.
- `IdentityResolution/IdentityReviewTable.tsx`, `IdentityActionDialog.tsx`, `LifecycleLookupStatus.tsx`: Paginated identity review queue and modal for creating/verifying IPN $\rightarrow$ MPN mappings.
- `AIComparisonModal.tsx`, `AIExplanationChat.tsx`, `AIReviewModal.tsx`: AI replacement review modals.

### 6.2 Expected API Response Structures & Nexar Dependencies in Frontend
1. `frontend/src/api/identityClient.ts`:
   - `BatchLifecycleSummary` (`lines 122–130`) explicitly expects `actual_nexar_requests: number`.
   - `LifecycleProviderInfo` (`lines 148–153`) explicitly expects `is_nexar_active: boolean` and `nexar_configured: boolean`.
   - `LifecycleLookupResponse` (`lines 111–120`) expects `{ internal_part_number, manufacturer, manufacturer_part_number, lookup_status, lifecycle: { lifecycle_status, product_status, is_obsolete, is_discontinued, end_of_life_date, availability_status }, reason, source, retrieved_at }`.
2. `frontend/src/pages/BOMResultsPage.tsx`:
   - Line 220/225: Renders badge using `providerInfo.is_nexar_active` and `providerInfo.nexar_configured`.
   - Lines 304–309: Renders KPI card `"Nexar API Calls"` when `actual_nexar_requests > 0`.
   - Line 340: Highlights `d.execution_type === 'ACTUAL_NEXAR_REQUEST'`.
3. `frontend/src/components/LifecycleBadge.tsx:41`: Displays `'Real Nexar'` when `source === 'nexar'`.
4. `frontend/src/pages/DashboardPage.tsx:538`: Displays `'Nexar'` when `item.provenance === 'nexar'`.
5. **Pricing & Availability UI:** No pricing fields exist anywhere in the frontend. `LifecycleStatusCard.tsx:115-118` renders `availability_status` (currently `—` for all Nexar records because Nexar returns `None`), and `PartDetailPage.tsx` renders `suppliers` from local DB `PartSupplier` (currently empty).

---

## 7. Backend

### 7.1 Complete API Routes Inventory (Mounted under `/api/v1` unless noted)
| Prefix | Endpoints | Auth | Purpose |
|---|---|---|---|
| *(root)* | `GET /health`, `GET /api/v1/users/me` | Public / JWT | Health check (`SELECT 1`), current user profile |
| `/auth` | `POST /register`, `POST /login` | Public | User registration & OAuth2 JWT login |
| `/parts` | `GET ""`, `GET /search`, `GET /{part_id}`, `POST ""` | JWT | Local catalog CRUD & `ILIKE` search |
| `/part-mappings` | `GET /`, `GET /{id}`, `POST /`, `PUT /{id}`, `POST /{id}/verify`, `DELETE /{id}` | Mixed (GETs unauthenticated; writes JWT) | IPN $\rightarrow$ MPN mapping & verification |
| `/identity-resolution` | `GET /summary`, `GET /records` | **Unauthenticated** | Reads hardcoded Excel BOM & returns resolution status |
| `/lifecycle` | `GET /provider/info`, `GET /{internal_part_number}`, `POST /batch/{bom_id}` | JWT | Provider diagnostics, single-IPN DB lookup, batch BOM lifecycle run |
| `/aliases` | `GET /`, `POST /`, `PUT /{alias_id}`, `GET /candidates`, `POST /candidates/{candidate_id}/convert` | JWT | Controlled alias & candidate review workflow |
| `/manufacturers` | `GET ""`, `POST ""` | JWT | Manufacturer catalog |
| `/suppliers` | `GET ""`, `POST ""` | JWT | Supplier directory |
| `/bom` | `POST /upload`, `GET ""`, `GET /{bom_id}`, `GET /{bom_id}/items`, `PUT /{bom_id}/items/{item_id}`, `POST /{bom_id}/process` | JWT | BOM upload, listing, item updates, catalog matching + risk |
| `/risk` | `GET /bom-item/{item_id}`, `GET /replacements/{part_id}` | JWT | Risk breakdown & pin-compatible catalog replacements |
| `/reports` | `GET /bom/{bom_id}/{availability\|lifecycle\|rohs\|country-of-origin}` | JWT | Download styled `.xlsx` reports |
| `/pcn` | `POST /parts/{part_id}/documents`, `GET /parts/{part_id}/documents`, `POST /pcn`, `GET /pcn` | JWT | Document upload & PCN history |
| `/dashboard` | `GET /overview` | JWT | Aggregated portfolio analytics |
| `/replacements` | `POST /ai-analyze/{part_id}`, `POST /ai-explain`, `POST /ai-review/{candidate_id}` | JWT | Gemini AI replacement workflow |
| `/alerts` | `POST /run`, `GET /`, `GET /unread`, `POST /{id}/{read\|acknowledge\|resolve\|dismiss}` | JWT | Alert engine execution & inbox management |

### 7.2 Matching, Identity Resolution, and Async Execution
- **Catalog Matcher (`app/services/matcher.py`):** Runs against local `parts` table only:
  1. Exact `Part.part_number == part_number` $\rightarrow$ `100.0`, `"Matched"`.
  2. Normalized PN (`re.sub(r'[\s\-_\\/]', '', val)`) across all `Part` rows $\rightarrow$ `95.0`, `"Matched"`.
  3. Normalized manufacturer + `PartManufacturer.manufacturer_part_number` $\rightarrow$ `90.0`, `"Matched"`.
  4. `rapidfuzz.process.extractOne` (`token_sort_ratio`, cutoff `FUZZY_MATCH_THRESHOLD=75`) $\rightarrow$ `"Matched"` ($\ge 90$), `"Suggested Match"` ($\ge 70$), or `"Manual Review"` ($< 70$).
- **Identity Resolver (`app/services/identity/resolver.py`):**
  1. `PartClassifier`: `^\d{8,12}$` $\rightarrow$ `IPN`; `^[A-Z0-9][A-Z0-9\-\/\.]{4,}$` $\rightarrow$ `MPN`.
  2. `ManufacturerParser`: Splits comma-separated manufacturers outside parentheses.
  3. Checks `PartNumberMapping` (`VERIFIED` overrides raw BOM ambiguity).
  4. Rejects multi-manufacturer rows (`AMBIGUOUS`) and `POSSIBLE_ALIAS` manufacturers (`REQUIRES_MANUFACTURER_REVIEW`).
- **Background Tasks & Concurrency:** Although endpoints use `async def` with `AsyncSession` and `httpx.AsyncClient`, **there is no background task queue** (no Celery, Redis, or FastAPI `BackgroundTasks`). BOM matching, batch lifecycle API calls, alert evaluation, and Gemini AI requests all execute sequentially inside the HTTP request-response cycle.

---

## 8. Environment and Configuration

### 8.1 Environment Variables (`backend/.env`, `backend/.env.example`, `backend/app/config.py`)
| Variable Name | Default (`config.py`) | Current `.env` Status | Purpose |
|---|---|---|---|
| `APP_NAME` | `"BOM Verification cum Obsolescence Manager"` | Set | Application title |
| `APP_VERSION` | `"0.1.0"` | Set | API version |
| `DEBUG` | `True` | `true` | FastAPI debug & SQLAlchemy SQL echo |
| `DATABASE_URL` | `sqlite+aiosqlite:///./bom_manager.db` | Set (SQLite) | Async database connection string |
| `SECRET_KEY` | `"change-this-to-a-random-secret-key-in-production"` | Placeholder (`REDACTED`) | JWT HS256 signing key |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | `60` | JWT expiration minutes |
| `ALGORITHM` | `"HS256"` | `HS256` | JWT signing algorithm |
| `CORS_ORIGINS` | `'["http://localhost:5173","http://localhost:3000"]'` | Set | Allowed frontend origins |
| `UPLOAD_DIR` | `"./uploads"` | `./uploads` | Local BOM upload directory |
| `MAX_UPLOAD_SIZE_MB` | `50` | `50` | Configured limit (not enforced in `bom.py`) |
| `FUZZY_MATCH_THRESHOLD` | `75` | `75` | RapidFuzz cutoff |
| `HIGH_CONFIDENCE_THRESHOLD` | `90` | `90` | Auto-match threshold |
| `MEDIUM_CONFIDENCE_THRESHOLD` | `70` | `70` | Suggested match threshold |
| `LOW_CONFIDENCE_THRESHOLD` | `50` | `50` | Low confidence threshold |
| `EOL_ALERT_THRESHOLD_YEARS` | `2` | `2` | EOL risk window in years |
| `AI_PROVIDER` | `"gemini"` | `gemini` | AI provider selector |
| `AI_API_KEY` | `""` | `REDACTED` | Gemini API key |
| `AI_MODEL` | `"gemini-3.6-flash"` | `gemini-2.0-flash` | Gemini model ID |
| `AI_MAX_CANDIDATES` | `10` | `10` | Max candidates sent to LLM |
| `AI_TIMEOUT_SECONDS` | `30` | `30` | Defined in config (unused in `GeminiProvider`) |
| `LIFECYCLE_PROVIDER` | `"mock"` | `nexar` | Active lifecycle provider (`mock` or `nexar`) |
| `NEXAR_CLIENT_ID` | `""` | `REDACTED` | Nexar OAuth2 Client ID |
| `NEXAR_CLIENT_SECRET` | `""` | `REDACTED` | Nexar OAuth2 Client Secret |

### 8.2 Commands to Run Locally
- **Backend API:**
  ```powershell
  cd bom-manager\backend
  .\venv\Scripts\Activate.ps1
  python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
  ```
- **Frontend Dev Server:**
  ```powershell
  cd bom-manager\frontend
  npm install
  npm run dev
  ```
- **Backend Automated Tests (isolated temp DB, 0 external calls):**
  ```powershell
  cd bom-manager\backend
  .\venv\Scripts\python -m pytest
  ```
- **Frontend Production Build:**
  ```powershell
  cd bom-manager\frontend
  npm run build
  ```
- **Deployment Configuration:** None present (no `Dockerfile`, `docker-compose.yml`, `nginx.conf`, or CI/CD workflows exist in the repository). `frontend/dist/` contains prebuilt static assets.

---

## 9. DigiKey Migration Analysis

> [!NOTE]
> **Fact vs. Assumption Boundary:** All descriptions of the existing repository (file paths, schemas, logic, and behavior) are **verified facts** from source inspection. Details regarding the **DigiKey Product Information V4 API** (endpoints, headers, JSON fields, rate limits) are **assumptions/expected contract details** because no DigiKey API documentation or SDK exists in this workspace; they must be verified against the official DigiKey Developer Portal before implementation.

### 9.1 Files Requiring Modification to Replace Nexar with DigiKey V4
1. **New Provider Implementation (Create):**
   - `backend/app/services/lifecycle/digikey_client.py` (new): OAuth2 client (`https://api.digikey.com/v1/oauth2/token` — *assumed standard DigiKey V4 endpoint*), `X-DIGIKEY-Client-Id` header injection, token expiry tracking, REST calls to DigiKey Product Information V4 Search / ProductDetails endpoints, strict MPN/Manufacturer match classification (`EXACT_MATCH`, `VERIFIED_ALIAS`, `CLOSE_MATCH`, `NO_MATCH`), and status normalization.
   - `backend/app/services/lifecycle/digikey_provider.py` (new): `DigiKeyLifecycleProvider(LifecycleProvider)` with `source_name = "digikey"`, delegating to `DigiKeyClient` and enforcing exact/verified-alias safety.
2. **Backend Core Wiring (Modify):**
   - `backend/app/config.py`: Add `DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET`, optional `DIGIKEY_LOCALE_SITE`/`CURRENCY`/`LANGUAGE` (or sandbox toggle); deprecate/remove `NEXAR_*`; update `LIFECYCLE_PROVIDER` default/options (`"digikey"`).
   - `backend/.env` & `backend/.env.example`: Replace/update provider config to DigiKey credentials and `LIFECYCLE_PROVIDER=digikey`.
   - `backend/app/services/lifecycle/registry.py`: Register `"digikey"` lazy factory (`_create_digikey_provider`), checking DigiKey credentials (`ProviderNotConfiguredError`).
   - `backend/app/services/lifecycle/__init__.py`: Export `DigiKeyLifecycleProvider`.
   - `backend/app/services/lifecycle/service.py`:
     - Replace hardcoded `record.provider == "nexar"` (`line 65`) with a real-provider check (e.g., `record.provider not in (None, "", "mock", "MOCK", "seed/demo")` or `REAL_PROVIDERS = {"nexar", "digikey"}` to preserve existing 21 Nexar DB records!).
     - Replace `self.provider.source_name.lower() != "nexar"` (`line 95`), `== "nexar"` (`line 115, 263`), and `ACTUAL_NEXAR_REQUEST` (`line 115, 219`) with provider-agnostic naming (e.g., `ACTUAL_PROVIDER_REQUEST` or `ACTUAL_DIGIKEY_REQUEST` while keeping summary key compatibility).
     - Also propagate `match_type` (`EXACT_MATCH` vs `VERIFIED_ALIAS`) through `LifecycleData` so `service.py` does not hardcode `"EXACT_MATCH"` on line 265.
   - `backend/app/services/risk_engine.py`: Replace `pil_record.provider == "nexar"` (`line 65`) with a check allowing any verified real provider (`"digikey"`, `"nexar"`, etc.) and update hardcoded note (`line 178`).
   - `backend/app/api/v1/endpoints/lifecycle.py`: Generalize `/provider/info` (`is_provider_active`, `provider_configured` — optionally retain legacy fields temporarily or update frontend simultaneously) and `/lifecycle/{ipn}` fallback reason.
   - `backend/app/api/v1/endpoints/dashboard.py`: Generalize `p.provider == "nexar"` (`line 49`), `item_provenance = "nexar"` (`line 184`), and `provenance` dict (`lines 337–342`).
3. **Frontend Updates (Modify):**
   - `frontend/src/api/identityClient.ts`: Generalize `actual_nexar_requests`, `is_nexar_active`, `nexar_configured` (or support `actual_provider_requests` / `is_live_provider_active`).
   - `frontend/src/pages/BOMResultsPage.tsx`: Update provider status pill (`lines 220–225`), KPI label `"Nexar API Calls"` (`line 309`), and execution type badge `'ACTUAL_NEXAR_REQUEST'` (`line 340`).
   - `frontend/src/components/LifecycleBadge.tsx`: Add `source === 'digikey'` $\rightarrow$ `'DigiKey'` label alongside `'nexar'`.
   - `frontend/src/pages/DashboardPage.tsx`: Map `item.provenance === 'digikey'` cleanly (`line 538`).
4. **Tests & Docs (Modify/Add):**
   - Add `test_digikey_client.py` and `test_digikey_provider_activation.py`; update `test_multi_provider.py`, `test_step44_provenance_and_refresh.py`, `test_lifecycle_db_lookup.py` to test provider-agnostic behavior and DigiKey mock payloads.

### 9.2 Nexar-Specific Dependencies Eligible for Removal (Once Cut Over)
- `backend/app/services/lifecycle/nexar_client.py`
- `backend/app/services/lifecycle/nexar_provider.py`
- `NEXAR_CLIENT_ID` and `NEXAR_CLIENT_SECRET` in `config.py`, `.env`, `.env.example`
- `backend/tests/test_nexar_client.py` and `test_nexar_provider_activation.py` (after replacing with DigiKey equivalents)
- Legacy standalone Nexar scripts (`nexar_poc.py`, `test_nexar.py`, `run_single_live_nexar_test.py`, `step18_poc.py`, `step19_poc.py`, `step21_pipeline.py`, `step23_pipeline.py`, `step28_pipeline.py`, `step30_validate.py`, `step46_single_live_test.py`).

### 9.3 Data Structure Differences: Nexar (Verified) vs. DigiKey Product Information V4 (Expected/Assumed)
| Concept | Current Nexar Implementation (Verified) | Expected DigiKey Product Info V4 (Assumed — Verify via DigiKey Docs) | Migration Mapping Impact |
|---|---|---|---|
| **Protocol & Auth** | GraphQL (`POST /graphql`) + OAuth2 `client_credentials` (`Bearer` token) | REST JSON (`POST /products/v4/search/keyword` or `GET /products/v4/search/{part}/productdetails`) + OAuth2 `client_credentials` + required `X-DIGIKEY-Client-Id` header | Must implement REST client and send `X-DIGIKEY-Client-Id` on every request |
| **Part & Mfr Identifiers** | `part.id`, `part.mpn`, `part.manufacturer.name` | `ManufacturerProductNumber`, `Manufacturer.Name`, `ProductVariations[].DigiKeyProductNumber` | DigiKey separates manufacturer PN from packaging-specific DigiKey SKU (`CT`, `TR`, `DKR`) |
| **Lifecycle Status** | `specs` attribute `lifecyclestatus` (`"Production (Last Updated: ...)"`, `"NRND"`, `"Obsolete"`, `"EOL"`) | `ProductStatus.Status` (`Active`, `Obsolete`, `Discontinued at Digi-Key`, `Last Time Buy`, `Not For New Designs`), `EndOfLife`, `Discontinued` booleans | Must map `"Discontinued at Digi-Key"` carefully (could mean distributor discontinued vs OEM obsolete) |
| **EOL / LTB / Last Ship Dates** | `specs` attributes (`eoldate`, `lasttimebuy`, `lastshipdate`) | Typically not consistently exposed as structured EOL/LTB dates across all parts in V4 (may only have status/flags or PCN links) | `end_of_life_date` may remain `None` more often; preserve nullable date handling |
| **Stock & Pricing** | Not queried (`availability_status=None`, no price) | `QuantityAvailable`, `StandardPricing` / `ProductVariations[].StandardPricing` (`BreakQuantity`, `UnitPrice`) | **Net-new capability** if DB/UI are extended, or map `QuantityAvailable > 0` to `availability_status` |
| **Datasheets & Compliance** | Not queried (`source_url` fabricated as Octopart link) | `DatasheetUrl`, `ProductUrl`, `Classifications.RohsStatus`, `Parameters[]` | **Net-new capability** to populate real `ProductUrl` (`source_url`), datasheets, and RoHS |

### 9.4 Capabilities Lost / Altered (Multi-Distributor Aggregator vs. Single Distributor)
1. **Single-Distributor Bias:** Nexar (Octopart) aggregates manufacturer specs and distributor offers globally across dozens of authorized/unauthorized distributors. DigiKey V4 only reflects **DigiKey's catalog and inventory**.
2. **Non-Stocked / Legacy / MIL-Aero Parts:** This project's trial BOM (`July_Software_04B_trail`) contains MIL-STD/aerospace components (`LM124AWG/883`, `SN54ALS245AJ`, `JANTX1N5645A`, `D55342K07B100DR`). If DigiKey does not carry a MIL-PRF or specialty part, DigiKey V4 will return `NO_MATCH` even though the part is active at other distributors (Arrow, Avnet, Mouser) or directly from the OEM.
3. **"Discontinued at Digi-Key" Ambiguity:** A part discontinued by DigiKey is not necessarily OEM-Obsolete; lifecycle normalization must distinguish distributor stocking discontinuation from manufacturer obsolescence.
4. **Packaging Variants:** DigiKey returns multiple `ProductVariations` (Cut Tape, Tape & Reel, Digi-Reel, Tube) with distinct `DigiKeyProductNumber`s, and sometimes suffixed MPNs. Without parsing `ProductVariations` cleanly, DigiKey results could trigger unnecessary `CLOSE_MATCH` rejections.
5. **Multi-Sourcing Risk Metric:** `dashboard.py` (`supplier_risk`) and `risk_engine.py` (`supplier_risk`) evaluate multi-source vs. single-source coverage. Relying solely on DigiKey cannot measure multi-distributor availability.

### 9.5 Preserving Existing Functionality During Migration
- **Keep the `LifecycleProvider` abstraction (`provider.py`), `LifecycleService`, and `IdentityResolver` gatekeeper intact.** Only swap the registered concrete provider from `nexar` to `digikey`.
- **Preserve the 21 existing verified Nexar records** in `part_identity_lifecycle` by updating `LifecycleService.lookup_identity()`, `risk_engine.py`, and `dashboard.py` to accept any verified real provider (`provider in ("nexar", "digikey")` or `provider not in (None, "", "mock", "seed/demo")`), rather than wiping `bom_manager.db`.
- **Preserve backward compatibility on `PartIdentityLifecycle` and `LifecycleData`:** Do not drop existing columns; add optional fields (e.g., `unit_price`, `stock_quantity`, `datasheet_url`, `product_url`) only if/when pricing and datasheet UI features are added.

### 9.6 Migration Risks & Compatibility Issues
- **Hardcoded `"nexar"` Filters:** `service.py:65,95`, `risk_engine.py:65`, `dashboard.py:49` will silently ignore DigiKey records (`provider="digikey"`) and fall back to `"NOT_AVAILABLE"` or baseline risk `50.0` if not updated first.
- **Manufacturer Name Formatting Differences:** DigiKey's `Manufacturer.Name` (e.g., `"Texas Instruments"`, `"Vishay Dale"`, `"KEMET"`) may differ from BOM canonical names (`"Vishay"`, `"KYOCERA AVX"`), requiring adjustments to `_evaluate_match()` or `ManufacturerCanonicalizer` / `PartNumberAlias`.
- **API Quota & Rate Limits:** DigiKey V4 enforces strict per-minute and daily call limits (e.g., 120 req/min, 1,000 req/day on standard tiers — *verify in DigiKey portal*). Running `process_bom_lifecycle()` sequentially without rate limiting on a 1,000-line BOM could hit `429 Too Many Requests`.

---

## 10. Existing Problems

### 10.1 Verified Bugs & Incomplete Features
1. **Alert Engine Crash (`backend/app/services/alert_engine.py:111,121,131,257,267`):** References `settings.EOL_CRITICAL_DAYS`, `settings.EOL_HIGH_DAYS`, `settings.EOL_WARNING_DAYS`, `settings.RISK_CRITICAL_THRESHOLD`, and `settings.RISK_HIGH_THRESHOLD`, **none of which exist in `backend/app/config.py`**. Triggering `POST /api/v1/alerts/run` on parts with EOL dates or risk assessments will raise `AttributeError`.
2. **IPN Mapping Verification Deadlock in UI (`frontend/src/components/IdentityResolution/IdentityActionDialog.tsx:34-38` vs `backend/app/api/v1/endpoints/part_mappings.py:79-80`):** `IdentityActionDialog` creates a DRAFT mapping without sending `manufacturer_id`, yet `verify_mapping()` requires both `manufacturer_part_number` and `manufacturer_id` to be non-null, returning `HTTP 400`.
3. **AdminPage Missing JWT Token (`frontend/src/pages/AdminPage.tsx:69,71,91,112,133,144`):** Calls `apiRequest(...)` without `{ token }`, causing `401 Unauthorized` on protected `/api/v1/aliases/` and `/api/v1/aliases/candidates` routes. Also `AdminPage` displays only `[currentUser]` in the Users table because no `GET /users` endpoint exists.
4. **Empty Lifecycle/Compliance Data on Catalog Pages (`frontend/src/pages/LifecyclePage.tsx:27`, `CompliancePage.tsx:25`, `ReplacementsPage.tsx:41` vs `backend/app/api/v1/endpoints/parts.py:14-23`):** Those pages call `GET /api/v1/parts` expecting `lifecycle_info` and `compliance_info`, but `list_parts` neither eager-loads them nor returns `PartDetailOut` (it returns `List[PartOut]`, which omits both nested objects).
5. **Hardcoded BOM File in Identity Resolution (`backend/app/api/v1/endpoints/identity_resolution.py:26`):** Reads a static Excel file (`uploads/6004ce57-1c92-4b0e-b4b7-d782630adeb0.xlsx`) instead of querying `boms`/`bom_items` from the database.
6. **Non-Persistent Replacement Actions (`frontend/src/pages/ReplacementsPage.tsx:67-72`):** `handleAction` (`Accept`/`Reject`) only mutates local React state and never calls the backend.
7. **Alias Match-Type Overwrite (`backend/app/services/lifecycle/service.py:263-265`):** `process_bom_lifecycle()` unconditionally writes `record.match_type = "EXACT_MATCH"` when `data.source.lower() == "nexar"`, losing `VERIFIED_ALIAS` distinction because `LifecycleData` lacks a `match_type` field.
8. **Dashboard Lifecycle Chart Reads Seed Catalog (`backend/app/api/v1/endpoints/dashboard.py:61-70,148-169`):** `lifecycle_distribution` and `eol_timeline` aggregate `Part.lifecycle_info` (seed/demo catalog) instead of `PartIdentityLifecycle`.
9. **Batch Lifecycle Does Not Re-Score Risk:** Running `POST /api/v1/lifecycle/batch/{bom_id}` updates `part_identity_lifecycle` but does not re-invoke `calculate_bom_item_risk()`.
10. **Test Suite Side Effect (`backend/tests/test_alias_candidates.py:21`):** Mutates `app.dependency_overrides[get_current_user]` at module import time without fixture cleanup.

### 10.2 Security Vulnerabilities
1. **Default/Weak `SECRET_KEY` (`backend/.env:24`, `config.py:26`):** Still set to `"change-this-to-a-random-secret-key-in-production"`.
2. **Privilege Escalation on Registration (`backend/app/api/v1/endpoints/auth.py:15-39`):** `POST /api/v1/auth/register` accepts `user_in.role` (`UserCreate.role`) directly from an unauthenticated caller, allowing anyone to register an `"admin"` account.
3. **Unauthenticated Endpoints:** `GET /api/v1/identity-resolution/summary`, `GET /api/v1/identity-resolution/records`, `GET /api/v1/part-mappings/`, and `GET /api/v1/part-mappings/{id}` lack `Depends(get_current_user)`.
4. **Secrets in Git History:** `backend/.env` is currently tracked in Git (added in commit `e330911` and modified in working tree), meaning historical secrets exist in Git history even though `.gitignore` now lists `.env`.

### 10.3 Hardcoded Values
- `frontend/src/api/client.ts:1` and `ReportsPage.tsx:34`: `http://127.0.0.1:8000` hardcoded (no `import.meta.env.VITE_API_URL`).
- `backend/app/api/v1/endpoints/identity_resolution.py:26`: Hardcoded `.xlsx` upload path.
- `backend/app/services/identity/manufacturer_canonicalizer.py:16-45`: Only 4 hardcoded `KNOWN_ALIASES` in memory.
- `backend/app/services/lifecycle/service.py:65,95,115,263`, `risk_engine.py:65,178`, `dashboard.py:49,184,338,341`: Hardcoded `"nexar"` provider checks/labels.
- `frontend/src/pages/AdminPage.tsx:195`: Hardcoded `"SQLite (Development)"` label.

### 10.4 Performance & API Integration Issues
- **Synchronous Request Loops:** `POST /bom/{id}/process` and `POST /lifecycle/batch/{id}` process every item sequentially in the HTTP request without background workers or concurrency throttling.
- **N+1 Queries & Full-Table Scans:** `dashboard.py:306-315` runs a query per `BOMItem` for `RiskAssessment`; `matcher.py:47-48` loads all `Part` rows into memory on every unmatched item.
- **Pagination Caps:** `bom.py:65` limits `GET /{bom_id}/items` to `250` items by default, truncating larger BOMs (like the 1,026-item production BOM) in `BOMResultsPage.tsx`.
- **Missing HTTP Timeouts & Rate Limiting:** `NexarClient` uses `httpx.AsyncClient()` with default 5s timeout and no retry-backoff or token `expires_in` tracking. `MAX_UPLOAD_SIZE_MB` (`50`) is never enforced in `bom.py`.
- **Missing Dependency:** `google-generativeai` is required by `app/services/ai/providers.py` but omitted from `backend/requirements.txt`.

### 10.5 Technical Debt
- **Orphaned Bytecode:** `backend/app/services/ai/__pycache__/spec_extractor.cpython-313.pyc` exists with no corresponding `.py` source file.
- **Leftover Files:** 0-byte `app.db`, `bom.db`, `sqlite.db`, 6 `.db` backups, and ~33 one-off step/migration scripts clutter `backend/`.
- **Dead / Unused Code:** `frontend/src/pages/Pages.tsx` is unused; `risk_engine.py:179` checks `lifecycle_source == "seed/demo"` which is unreachable (`line 76` sets `"catalog_seed_unverified"`); `RiskAssessment.counterfeit_risk` is never computed.
- **Uncommitted Core Assets:** `backend/tests/`, `docs/`, and `Reports/` are untracked in Git.

---

## 11. Migration Readiness Summary

| File Path | Current Responsibility | Nexar Dependency | Required Future Modification | Migration Priority |
|---|---|---|---|---|
| `bom-manager/backend/app/services/lifecycle/nexar_client.py` | Nexar OAuth2 token acquisition, `supSearchMpn` GraphQL query, match classification, status normalization | **Direct (100% Nexar)** | Replace with new `digikey_client.py` implementing DigiKey V4 OAuth2 + `X-DIGIKEY-Client-Id` + REST Product Info V4 search/details + expiry tracking | **P0 — Critical** |
| `bom-manager/backend/app/services/lifecycle/nexar_provider.py` | `LifecycleProvider` adapter enforcing `EXACT_MATCH` / `VERIFIED_ALIAS` gate | **Direct (wraps `NexarClient`)** | Replace with new `digikey_provider.py` (`DigiKeyLifecycleProvider`, `source_name="digikey"`) mapping DigiKey statuses & variations | **P0 — Critical** |
| `bom-manager/backend/app/services/lifecycle/registry.py` | Lazy factory & provider lookup (`mock`, `nexar`, stubs) | **Direct (`_create_nexar_provider`)** | Register `"digikey"` factory reading `DIGIKEY_CLIENT_ID` / `DIGIKEY_CLIENT_SECRET`; remove or deprecate `"nexar"` | **P0 — Critical** |
| `bom-manager/backend/app/config.py` | Pydantic settings for app, DB, AI, and lifecycle provider | **Direct (`NEXAR_CLIENT_ID`, `NEXAR_CLIENT_SECRET`, `LIFECYCLE_PROVIDER`)** | Add DigiKey credentials/config vars; update `LIFECYCLE_PROVIDER` options to include `"digikey"` | **P0 — Critical** |
| `bom-manager/backend/.env` & `backend/.env.example` | Runtime environment configuration & template | **Direct (`NEXAR_*`, `LIFECYCLE_PROVIDER=nexar`)** | Update `.env.example` and `.env` (secrets `REDACTED`) with DigiKey keys and `LIFECYCLE_PROVIDER=digikey` | **P0 — Critical** |
| `bom-manager/backend/app/services/lifecycle/service.py` | Gatekeeper enforcement, DB-first cache, batch BOM lookup | **High (`provider == "nexar"`, `ACTUAL_NEXAR_REQUEST`, `actual_nexar_requests`)** | Generalize DB-first & persistence checks to any verified real provider (`"digikey"`, `"nexar"`); generalize execution_type & preserve `match_type` | **P0 — Critical** |
| `bom-manager/backend/app/services/risk_engine.py` | Weighted BOM item risk scoring (0–100) | **High (`pil_record.provider == "nexar"`, hardcoded note)** | Accept verified records from `"digikey"` (and legacy `"nexar"`); update note text to reflect dynamic `pil_record.provider` | **P0 — Critical** |
| `bom-manager/backend/app/services/lifecycle/__init__.py` | Package exports for lifecycle module | **Direct (exports `NexarLifecycleProvider`)** | Export `DigiKeyLifecycleProvider` | **P1 — High** |
| `bom-manager/backend/app/services/lifecycle/models.py` | Provider-agnostic `LifecycleData` Pydantic model | **Indirect (missing `match_type`, pricing, stock, datasheet)** | Add optional `match_type` (to preserve `VERIFIED_ALIAS` provenance) and optionally `unit_price`, `stock_quantity`, `datasheet_url`, `product_url` | **P1 — High** |
| `bom-manager/backend/app/api/v1/endpoints/lifecycle.py` | `/provider/info`, `/{ipn}`, `/batch/{bom_id}` endpoints | **High (`is_nexar_active`, `nexar_configured`, `"nexar"` fallback)** | Generalize `/provider/info` and fallback response strings to active provider (`digikey`), keeping legacy keys only if needed for transition | **P1 — High** |
| `bom-manager/backend/app/api/v1/endpoints/dashboard.py` | Portfolio aggregation (`/overview`) | **Moderate (`p.provider == "nexar"`, `verified_nexar_records`, `is_nexar_active`)** | Generalize `verified_nexar_pil` filter to all verified real providers; update provenance payload keys | **P1 — High** |
| `bom-manager/frontend/src/api/identityClient.ts` | TypeScript API interfaces & client functions | **Moderate (`actual_nexar_requests`, `is_nexar_active`, `nexar_configured`)** | Update/generalize `BatchLifecycleSummary` and `LifecycleProviderInfo` interfaces | **P1 — High** |
| `bom-manager/frontend/src/pages/BOMResultsPage.tsx` | BOM items table & lifecycle batch diagnostics UI | **Moderate (`Nexar API Calls`, `ACTUAL_NEXAR_REQUEST`, `is_nexar_active`)** | Update labels, status badges, and summary counters to provider-agnostic or DigiKey terminology | **P1 — High** |
| `bom-manager/frontend/src/components/LifecycleBadge.tsx` | Lifecycle status & provenance badge | **Low (`source === 'nexar' ? 'Real Nexar'`)** | Add `source === 'digikey' ? 'DigiKey'` label (retain `'nexar'` for legacy records) | **P2 — Medium** |
| `bom-manager/frontend/src/pages/DashboardPage.tsx` | Command center dashboard & attention table | **Low (`item.provenance === 'nexar' ? 'Nexar'`)** | Add `'digikey'` provenance display label; optionally display generic provider status | **P2 — Medium** |
| `bom-manager/backend/app/models/lifecycle.py` | `PartIdentityLifecycle` ORM table | **Low (data values `'nexar'`, no raw/url/price cols)** | Compatible as-is for lifecycle; add columns via migration only if storing DigiKey stock/price/datasheet/raw JSON | **P2 — Medium** |
| `bom-manager/backend/app/models/models.py` | Core ORM models (`Part`, `LifecycleInfo`, `AliasReviewCandidate`, etc.) | **Low (comment on line 124; `provider='nexar'` values in `alias_review_candidates`)** | No structural change required unless persisting DigiKey pricing/stock; update comments | **P3 — Low** |
| `bom-manager/backend/tests/test_*.py` | 13 Pytest files (offline mocked suite) | **Moderate (Nexar mocks & assertions in 8 test files)** | Add `test_digikey_client.py` & `test_digikey_provider_activation.py`; update multi-provider, service, and risk tests to cover DigiKey | **P1 — High** |
| `bom-manager/backend/nexar_poc.py`, `step*.py`, `test_nexar.py`, `run_single_live_nexar_test.py` | Standalone Nexar POC & batch scripts | **Direct (100% Nexar)** | Archive or remove once DigiKey verification scripts replace them | **P3 — Low** |
| `bom-manager/README.md`, `docs/ARCHITECTURE.md`, `docs/HANDOVER.md` | Project documentation | **Moderate (documents Nexar architecture & env vars)** | Update architecture diagrams, env variable docs, and provider notes after DigiKey cutover | **P3 — Low** |
