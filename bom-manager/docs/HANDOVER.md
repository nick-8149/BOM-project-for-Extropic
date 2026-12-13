# System Handover & Operations Guide

This handover document provides system administrators, operations engineers, and incoming developers with the setup, operational procedures, security controls, verified capabilities, and maintenance guidelines for the BOM Verification & Obsolescence Management System.

---

## 1. Handover Setup Checklist

Before initiating operational tasks, verify each of the following checklist items:

- [ ] **Python Runtime:** Python 3.11, 3.12, or 3.13 installed (`python --version`).
- [ ] **Node.js Runtime:** Node.js v18.0.0 or higher (v20+ LTS recommended) and npm installed (`node -v`, `npm -v`).
- [ ] **Virtual Environment:** Python virtual environment initialized at `backend/venv`.
- [ ] **Dependencies Installed:**
  - Backend dependencies installed via `pip install -r backend/requirements.txt`.
  - Frontend dependencies installed via `npm install` inside `frontend/`.
- [ ] **Environment Configuration (`backend/.env`):**
  - Copied from `backend/.env.example`.
  - `SECRET_KEY` configured with a cryptographically secure random string.
  - `DATABASE_URL` configured to `sqlite+aiosqlite:///./bom_manager.db`.
  - Provider credentials (`DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET`) populated if external DigiKey V4 lookups are planned (`LIFECYCLE_PROVIDER=digikey`).
- [ ] **Database Integrity:**
  - Existing database `backend/bom_manager.db` is present.
  - Backup verified at `backend/bom_manager.db.backup_step37`.
  - Confirmation that NO reset or reseeding script has been run against production data.
- [ ] **Security Status:**
  - Repository verified to ensure `.env`, `.db`, and `.pyc` files are not staged for commit.
  - Recommended `.gitignore` implemented to prevent credential leaks.

---

## 2. Startup and Shutdown Instructions

### Starting the Backend Services

1. Open a PowerShell terminal and navigate to the backend folder:
   ```powershell
   cd backend
   ```
2. Activate the virtual environment:
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```
3. Start the FastAPI application with Uvicorn:
   ```powershell
   python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
   ```
4. Verify server health:
   - Browse to `http://localhost:8000/health` (should return `{"status": "healthy"}`).
   - Interactive Swagger API documentation: `http://localhost:8000/docs`.

### Starting the Frontend Services

1. Open a second PowerShell terminal and navigate to the frontend folder:
   ```powershell
   cd frontend
   ```
2. Start the Vite development server:
   ```powershell
   npm run dev
   ```
3. Access the Web Application:
   - Open browser at `http://localhost:5173/`.

### Graceful Shutdown Instructions

- **Backend:** Press `Ctrl + C` in the Uvicorn terminal. Wait for the server to finish closing active database connections before terminating the shell.
- **Frontend:** Press `Ctrl + C` in the Vite terminal to stop the development server.

---

## 3. Test and Build Commands

### Automated Test Suite Execution
The backend contains a comprehensive unit and integration test suite designed to run in deterministic, offline mode with zero network calls:

```powershell
cd backend
.\venv\Scripts\python -m pytest
```

- **Expected Output:** 118 passed in ~7 seconds.
- **Coverage:** Tests cover authentication, part classification, manufacturer parsing, identity resolution gatekeeping, database-first lookups, multi-provider fallback orchestration, alias reviews, and risk calculations.

### Production Frontend Build
To compile the static production assets:

```powershell
cd frontend
npm run build
```

- **Bundler:** Vite 8.2 (Rolldown engine) with TypeScript verification (`tsc -b && vite build`).
- **Output Directory:** `frontend/dist/`.

---

## 4. Data Backup and Preservation Guidance

The SQLite database at `backend/bom_manager.db` contains active user BOMs, verified IPN mappings, and verified real Nexar lifecycle records.

> [!CAUTION]
> **PRESERVE ALL PRODUCTION DATA. NEVER RESET OR RESEED.**
> - Do **NOT** run `init_db.py` with destructive drop statements.
> - Do **NOT** run `seed_data.py` on the active database; seeding is only for blank development environments and re-injects demo parts.
> - Do **NOT** delete records from `part_identity_lifecycle`, `part_number_mappings`, or `part_number_aliases`.

### Safe Database Backup Procedure

Always generate a timestamped cold backup prior to performing any system updates, migrations, or maintenance:

```powershell
# Ensure backend server is stopped or idle before running
Copy-Item backend/bom_manager.db backend/bom_manager.db.backup_$(Get-Date -Format 'yyyyMMdd_HHmmss')
```

### Safe Table Migrations
If new database models or columns are added in future revisions, execute non-destructive table creation:
```powershell
cd backend
.\venv\Scripts\python -c "import asyncio; from app.database import init_db; asyncio.run(init_db())"
```
SQLAlchemy's `create_all` will create missing tables without modifying or dropping existing tables.

---

## 5. Configuration and Security Invariants

### Safe Local Configuration Workflow
1. Never commit `.env` or secret keys to source control.
2. In a fresh deployment, duplicate `.env.example`:
   ```powershell
   Copy-Item backend/.env.example backend/.env
   ```
3. Populate values in `.env` using local, non-production credentials during development.

### Required Environment Variables

| Variable Name | Required | Description |
|---|---|---|
| `APP_NAME` | Yes | Application display title |
| `APP_VERSION` | Yes | Semantic version string |
| `DEBUG` | Yes | Set `False` in production, `True` in local dev |
| `DATABASE_URL` | Yes | Async SQLite connection string (`sqlite+aiosqlite:///./bom_manager.db`) |
| `SECRET_KEY` | Yes | Cryptographic secret for JWT HS256 signing (Replace placeholder in prod!) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Yes | JWT session validity duration in minutes |
| `CORS_ORIGINS` | Yes | JSON array of permitted frontend origins |
| `UPLOAD_DIR` | Yes | Storage directory for uploaded BOM files |
| `MAX_UPLOAD_SIZE_MB` | Yes | Maximum permissible upload size |
| `FUZZY_MATCH_THRESHOLD` | Yes | Cutoff score for approximate string matching (default: 75) |
| `HIGH_CONFIDENCE_THRESHOLD` | Yes | High confidence match cutoff score (default: 90) |
| `EOL_ALERT_THRESHOLD_YEARS` | Yes | Threshold in years to flag upcoming EOL alerts (default: 2) |
| `LIFECYCLE_PROVIDER` | Optional | Active lifecycle provider (`mock` or `digikey`) |
| `DIGIKEY_CLIENT_ID` | Optional | DigiKey Product Information V4 Client ID (required for live `digikey` lookups) |
| `DIGIKEY_CLIENT_SECRET` | Optional | DigiKey Product Information V4 Client Secret (required for live `digikey` lookups) |
| `DIGIKEY_LOCALE_SITE` | Optional | DigiKey locale site code (e.g. `IN`) |
| `DIGIKEY_LOCALE_CURRENCY` | Optional | DigiKey currency code (e.g. `INR`) |
| `DIGIKEY_LOCALE_LANGUAGE` | Optional | DigiKey response language (e.g. `en`) |
| `AI_PROVIDER` | Optional | LLM provider for replacement analysis (`gemini`, `openai`, `ollama`) |
| `AI_API_KEY` | Optional | API Key for LLM provider |
| `AI_MODEL` | Optional | Model identifier (e.g. `gemini-3.6-flash`) |

### Recommended `.gitignore` Specification
The repository root must maintain a `.gitignore` containing:
```gitignore
# Environments & Secrets
.env
.env.*
*.env
venv/
.venv/
env/

# Python Cache & Bytecode
__pycache__/
*.py[cod]
*$py.class
.pytest_cache/

# Databases & Backups
*.db
*.db.backup*
*.sqlite3

# Frontend Build & Dependencies
frontend/node_modules/
frontend/dist/
*.log

# Uploads & Temporary Artifacts
backend/uploads/*
!backend/uploads/.gitkeep
```

---

## 6. Verified Capabilities vs Known Limitations

### Verified Capabilities (Supported by Code & Test Evidence)
- [x] **Multi-format BOM Ingestion:** Successfully ingests Excel (`.xlsx`, `.xls`) and CSV BOMs; handles variable column naming, whitespace, and formatting anomalies.
- [x] **Safety Gatekeeper:** Deterministically rejects unverified, ambiguous, or multi-manufacturer parts from querying external providers.
- [x] **Database-First Caching:** Returns persisted real provider lifecycle records from `part_identity_lifecycle` with zero network overhead.
- [x] **Provider Registry & Fallback:** Registry supports pluggable providers. Orchestration dispatches secondary lookups only upon genuine `NO_MATCH` and halts on provider errors.
- [x] **Alias Review Workflow:** Generates candidate suggestions, forces human conversion to `DRAFT` status with mandatory evidence, and strictly blocks `QUALIFICATION_VARIANT` verification.
- [x] **Multi-Factor Risk Scoring:** Scores components (0–100) across lifecycle status, EOL proximity, supplier authorization, RoHS compliance, and match confidence.
- [x] **Automated Test Coverage:** 118 automated tests passing continuously.

### Known Limitations & External Provider Blockers
1. **DigiKey API Quota Precautions:**
   - DigiKey Product Information V4 accounts typically enforce daily/burst allocations (1,000 requests/day, 120 requests/minute tracked process-locally).
   - **Precaution:** Always verify that the database-first lookup and gatekeeper are active. Avoid triggering bulk batch lookups on large BOMs unless the quota has been budgeted.
2. **Secondary Providers (Z2Data & SiliconExpert):**
   - The multi-provider architecture and fallback mechanics are implemented and verified in code.
   - However, Z2Data and SiliconExpert integrations are currently unconfigured in `LifecycleProviderRegistry` (`ProviderNotConfiguredError`) because official API documentation, contracts, and credentials have not yet been provisioned.
3. **Database Concurrency:**
   - The current database engine is SQLite with `aiosqlite`. While highly efficient for local and low-concurrency deployments, high-concurrency multi-user production deployments should transition `DATABASE_URL` to PostgreSQL.

---

## 7. Future Maintenance Recommendations

1. **PostgreSQL Migration:**
   - Migrate from SQLite to PostgreSQL by updating `DATABASE_URL` in `.env` to `postgresql+asyncpg://...` and using Alembic for schema migrations.
2. **Secondary Provider Implementation:**
   - When official API credentials and documentation for Z2Data or SiliconExpert are received, implement concrete `LifecycleProvider` subclasses following the `DigiKeyLifecycleProvider` pattern and register them in `LifecycleProviderRegistry`.
3. **Production Reverse Proxy:**
   - In production, deploy FastAPI behind Nginx or an enterprise API gateway with SSL termination, HTTP/2, and rate-limiting.
4. **Regular Database Backups:**
   - Implement an automated cron job or scheduled task to back up `bom_manager.db` daily with offsite snapshot retention.
