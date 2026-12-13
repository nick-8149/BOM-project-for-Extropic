# System Architecture & Technical Specifications

This document outlines the core architecture, data pipelines, provider integration patterns, safety controls, and API contracts for the BOM Verification & Obsolescence Management System.

---

## 1. End-to-End Processing Pipeline

The platform enforces a deterministic, safety-gated processing pipeline from raw BOM file ingestion to real-time risk intelligence.

```mermaid
flowchart TD
    A[BOM Ingestion: .xlsx, .xls, .csv] --> B[BOM Processor & Normalizer]
    B --> C[Identity Resolution Service]
    C --> D{Safety Gatekeeper<br/>can_lookup_lifecycle?}
    
    D -- "BLOCKED / REQUIRES_REVIEW" --> E[Store Resolution Status<br/>No External Queries Allowed]
    D -- "RESOLVED" --> F{Database-First Lookup<br/>PartIdentityLifecycle}
    
    F -- "Hit: Verified Real Provider Data" --> G[Return Persisted Lifecycle Record]
    F -- "Miss: Not in DB" --> H[Lifecycle Provider Registry]
    
    H --> I[Primary Provider: DigiKey Client]
    I -- "Match Found" --> J[Normalize & Persist Record]
    I -- "System Error (429, 401, Timeout)" --> K[Record FAILED (No Fallback)]
    I -- "Genuine NO_MATCH" --> L{Secondary Provider Available?}
    
    L -- "Yes" --> M[Secondary Provider Lookup]
    L -- "No" --> N[Record NOT_AVAILABLE]
    
    J --> O[Risk Engine Evaluation]
    G --> O
    O --> P[Interactive Dashboard & Reports]
```

### Detailed Pipeline Stages

1. **BOM Ingestion & Parsing (`app/services/bom_processor.py`):**
   - Uploaded files (`.xlsx`, `.xls`, `.csv`) are parsed into tabular rows.
   - Headers are dynamically detected and normalized across common engineering variations (`Part Number`, `P/N`, `IPN`, `MPN`, `Manufacturer`, `Mfr`, `Supplier`, `Qty`, `Description`).
   - Normalization removes trailing packaging codes, tape-and-reel suffixes, and whitespace.

2. **Identity Resolution (`app/services/identity/resolver.py`):**
   - **Part Classifier (`PartClassifier.classify`):** Categorizes parts into `MPN` (Manufacturer Part Number) vs `IPN` (Internal Part Number).
   - **Manufacturer Parser & Canonicalizer (`ManufacturerParser`, `ManufacturerCanonicalizer`):** Maps ambiguous or shorthand vendor strings (e.g. `TI`, `Diodes Inc`) to authoritative canonical names (`Texas Instruments`, `Diodes Incorporated`).
   - **Internal Mapping Verification:** Checks `part_number_mappings` for an existing `VERIFIED` human mapping. If missing for an IPN, resolution status is flagged as `REQUIRES_MPN_MAPPING`.

3. **Safety Gatekeeper (`IdentityResolver.can_lookup_lifecycle`):**
   - **Rule:** A part CANNOT query an external provider or consume API quota unless:
     1. `resolution_status == "RESOLVED"`
     2. `manufacturer_part_number` is populated and valid
     3. `manufacturer_canonical` is determined
   - Any part with `MISSING_DATA`, `AMBIGUOUS`, `REQUIRES_MPN_MAPPING`, or `REQUIRES_MANUFACTURER_REVIEW` is immediately rejected with `lookup_status = "BLOCKED"`.

4. **Database-First Lifecycle Lookup (`LifecycleService.lookup_identity`):**
   - Before executing any network call, the database (`part_identity_lifecycle`) is queried for an existing verified record matching the internal or manufacturer part number.
   - If a real record is found with `lookup_status == "SUCCESS"` and `verification_status == "VERIFIED"`, it is returned immediately with zero network overhead.

5. **Provider Execution & Registry (`LifecycleProviderRegistry`):**
   - Queries configured providers in priority order.
   - Normalizes provider-specific responses into a unified `LifecycleData` model.
   - Persists results into `part_identity_lifecycle`.

6. **Risk Calculation (`app/services/risk_engine.py`):**
   - Evaluates multi-factor risk scores (0–100) combining lifecycle obsolescence, EOL proximity, supplier authorization, RoHS compliance, and match confidence.

7. **Dashboard & Reporting:**
   - Aggregates component statuses, obsolescence distributions, and pending review queues for presentation in the React UI.

---

## 2. Alias Review & Controlled Variant Workflow

The system prevents inadvertent cross-part matching while allowing valid packaging variations to be recognized safely.

```mermaid
stateDiagram-v2
    [*] --> AliasReviewCandidate: Generated from Close Match
    AliasReviewCandidate --> DRAFT: Human Converts Candidate (Requires Evidence)
    AliasReviewCandidate --> REJECTED: Human Rejects Candidate
    
    [*] --> DRAFT: Manual Creation (Requires Evidence)
    
    DRAFT --> VERIFIED: Authorized User Verification
    DRAFT --> REJECTED: Verification Rejected
    
    state "Blocked Path" as Blocked {
        QUALIFICATION_VARIANT: Blocked from Standard Verification
    }
```

### Safety Rules for Part Aliases:
- **No Direct Verified Creation:** Newly created aliases or converted candidates are strictly forced into `DRAFT` status (`PartNumberAlias.verification_status = "DRAFT"`).
- **Mandatory Evidence:** All alias creation or conversion requests must include explicit engineering rationale/evidence ($\ge 5$ characters).
- **Strict Qualification Variant Blocking:** Variants labeled `QUALIFICATION_VARIANT` (e.g. military/automotive qualification screening such as `LM124AWG` $\rightarrow$ `LM124AWGRQMLV`) are explicitly blocked by API validation (`HTTP 400 Bad Request`). They cannot be verified through standard workflows and require separate engineering sign-off.
- **Audit Logging:** Every status change and candidate conversion writes a non-destructive audit record to `audit_logs` tracking `user_id`, `action`, `old_values`, and `new_values`.

---

## 3. Multi-Provider Registry & Fallback Architecture

Component lifecycle intelligence is decoupled from specific vendor implementations through the `LifecycleProvider` abstract base class and `LifecycleProviderRegistry`.

```mermaid
classDiagram
    class LifecycleProvider {
        <<abstract>>
        +source_name: str
        +lookup(manufacturer, manufacturer_part_number)* LifecycleData
    }
    class DigiKeyLifecycleProvider {
        +source_name: "digikey"
        +client: DigiKeyClient
        +lookup(manufacturer, manufacturer_part_number) LifecycleData
    }
    class MockLifecycleProvider {
        +source_name: "mock"
        +lookup(manufacturer, manufacturer_part_number) LifecycleData
    }
    class LifecycleProviderRegistry {
        -_providers: Dict
        -_factories: Dict
        +register_provider(name, provider)
        +register_factory(name, factory)
        +get_provider(name) LifecycleProvider
        +list_known_providers() List
    }
    LifecycleProvider <|-- DigiKeyLifecycleProvider
    LifecycleProvider <|-- MockLifecycleProvider
    LifecycleProviderRegistry o-- LifecycleProvider
```

### Fallback Orchestration Rules

The `LifecycleService` orchestrates fallback across providers adhering to strict failure semantics:

1. **Genuine `NO_MATCH` vs Provider Errors:**
   - **Genuine `NO_MATCH`:** The provider returned HTTP 200 with an empty or non-matching result set. If a secondary provider is configured, the system advances to query the secondary provider.
   - **Provider Error:** The provider failed due to authentication (`401`), rate limits (`429`), timeouts, or network disconnects. **Fallback is NEVER triggered on provider errors.** Instead, the operation terminates immediately with `lookup_status = "FAILED"` to prevent cascading failures or masked outages.
2. **Unconfigured Providers:**
   - Registry lookups for unconfigured providers (such as `z2data` or `siliconexpert`) raise `ProviderNotConfiguredError` rather than silently degrading or falling back to mock implementations.
3. **Mock Isolation:**
   - The `MockLifecycleProvider` is strictly for local automated testing and must never be used to synthesize data in production environments.

---

## 4. Risk Engine & Replacement Provenance

### Risk Scoring Formulation

The Risk Engine (`app/services/risk_engine.py`) calculates an overall risk score from 0.0 to 100.0 based on five weighted dimensions:

$$\text{Overall Score} = (L \times 0.25) + (E \times 0.20) + (S \times 0.15) + (C \times 0.20) + (M \times 0.20)$$

| Dimension | Weight | Scoring Rules |
|---|---|---|
| **Lifecycle Risk ($L$)** | 25% | `OBSOLETE`: 100, `EOL` / `DEPRECATED`: 80, `NRND`: 60, `ACTIVE`: 0, `UNKNOWN`: 50 |
| **EOL Proximity ($E$)** | 20% | Past EOL: 100; If $\le 2.0\text{ years}$: $50 + 50 \times (1 - \frac{\text{years}}{2.0})$; $> 2.0\text{ years}$: 0 |
| **Supplier Risk ($S$)** | 15% | All unauthorized: 90; Mixed authorization: 50; All authorized: 0; No sources: 100 |
| **Compliance Risk ($C$)** | 20% | Non-RoHS compliant: 100; Compliant: 0; Unknown: 50 |
| **Match Confidence ($M$)** | 20% | Calculated as: $\max(0.0, 100.0 - \text{item.confidence\_score})$ |

**Risk Level Categorization:**
- **Critical / High:** Score $\ge 70.0$
- **Medium:** $40.0 \le \text{Score} < 70.0$
- **Low:** Score $< 40.0$

### Replacement Candidates Provenance (`app/services/replacement_engine.py`)

1. **Deterministic Pin-Compatible Matching:**
   - Filters candidate parts in the database by matching `category` and `package_type`.
   - Requires active lifecycle status (excludes `OBSOLETE`, `NRND`, `DEPRECATED`).
   - Requires confirmed `COMPLIANT` RoHS status.
   - Ranks candidates using token sort fuzzy similarity (`rapidfuzz.fuzz.token_sort_ratio`) on component descriptions.
2. **Verified AI Replacement & Deterministic Compatibility Engine (`app/services/ai/verified_replacement_service.py`, `app/services/compatibility/`):**
   - Sanitizes customer-authored catalog inputs (`sanitize_prompt_input()`) and sends only local catalog descriptors to Gemini (`digikey_data_sent_to_gemini=False`).
   - Enforces strict `IdentityResolver` + DigiKey `EXACT_MATCH` / `VERIFIED_ALIAS` confirmation on every candidate before evaluation.
   - Runs `Decimal` SI-normalized category rules across Resistor, Capacitor, Inductor, Diode, MOSFET, and IC components (explicitly blocking IC drop-in equivalence from package/pin-count alone).
   - Separates `technical_compatibility_score`, `evidence_completeness_pct`, lifecycle/LTB status, stock availability, Decimal pricing, and AI narrative, and enforces explicit human limitation-acknowledged sign-off (`AuditLog`, zero automatic BOM replacement, zero restricted DigiKey persistence while unconfirmed).

---

## 5. Verified REST API Specifications

All endpoints are prefixed with `/api/v1` and verified against the actual backend implementation.

### Lifecycle Router (`/api/v1/lifecycle`)

#### `GET /api/v1/lifecycle/{internal_part_number}`
Retrieve lifecycle record and lookup status for a given part number.
- **Security:** Bearer Token (JWT)
- **Response Schema (`200 OK`):**
  ```json
  {
    "internal_part_number": "IPN-00123",
    "manufacturer": "Texas Instruments",
    "manufacturer_part_number": "LM358DR",
    "lookup_status": "SUCCESS",
    "lifecycle": {
      "lifecycle_status": "ACTIVE",
      "product_status": "Production",
      "is_obsolete": false,
      "is_discontinued": false,
      "end_of_life_date": null,
      "availability_status": "Available"
    },
    "reason": null,
    "source": "nexar",
    "retrieved_at": "2026-08-28T12:00:00Z",
    "match_type": "EXACT_MATCH",
    "verification_status": "VERIFIED"
  }
  ```
- **Error Responses:**
  - `404 Not Found`: Part not found and no verified mapping exists.

#### `POST /api/v1/lifecycle/batch/{bom_id}`
Triggers batch lifecycle processing for all distinct items in an uploaded BOM.
- **Security:** Bearer Token (JWT)
- **Response Schema (`200 OK`):**
  ```json
  {
    "status": "success",
    "message": "Batch lifecycle processing completed"
  }
  ```

---

### Aliases Router (`/api/v1/aliases`)

#### `GET /api/v1/aliases`
List all part number aliases.
- **Response (`200 OK`):** Array of `AliasResponse` objects.

#### `POST /api/v1/aliases`
Create a new alias relationship (forced to `DRAFT`).
- **Request Body:**
  ```json
  {
    "requested_manufacturer": "Texas Instruments",
    "requested_mpn": "LM358",
    "returned_manufacturer": "Texas Instruments",
    "returned_mpn": "LM358DR",
    "variant_type": "PACKAGING_VARIANT",
    "evidence": "Suffix DR specifies Tape and Reel packaging with identical silicon die."
  }
  ```
- **Error Responses:**
  - `400 Bad Request`: If `variant_type == "QUALIFICATION_VARIANT"` or `evidence` is insufficient.
  - `409 Conflict`: If alias relationship already exists.

#### `PUT /api/v1/aliases/{alias_id}`
Update alias verification status (`DRAFT`, `VERIFIED`, `REJECTED`).
- **Query Parameter:** `verification_status: str`
- **Error Responses:**
  - `400 Bad Request`: If attempting to verify a `QUALIFICATION_VARIANT`.

#### `GET /api/v1/aliases/candidates`
Retrieve all pending alias review candidates (`review_status == "PENDING"`).

#### `POST /api/v1/aliases/candidates/{candidate_id}/convert`
Convert or reject an alias candidate.
- **Request Body:**
  ```json
  {
    "action": "CONVERT"
  }
  ```
- **Behavior:** On `CONVERT`, creates a new `PartNumberAlias` in `DRAFT` status and sets candidate to `CONVERTED_TO_DRAFT`.

---

### BOM Management Router (`/api/v1/bom`)

#### `POST /api/v1/bom/upload`
Upload a new BOM spreadsheet.
- **Form Data:** `file: UploadFile` (.xlsx, .xls, .csv)
- **Response (`201 Created`):** `BOMOut` header object.

#### `GET /api/v1/bom`
List uploaded BOMs for current user.

#### `GET /api/v1/bom/{bom_id}`
Get details for a specific BOM.

#### `GET /api/v1/bom/{bom_id}/items`
Get paginated items for a BOM.
- **Query Parameters:** `skip: int = 0`, `limit: int = 250`

#### `POST /api/v1/bom/{bom_id}/process`
Trigger matching engine across all line items in a BOM.

---

### Part Mappings Router (`/api/v1/part-mappings`)

#### `GET /api/v1/part-mappings`
List all internal part number mappings.

#### `POST /api/v1/part-mappings`
Create an IPN $\rightarrow$ MPN mapping (forced to `DRAFT` status).

#### `POST /api/v1/part-mappings/{id}/verify`
Authorize an IPN $\rightarrow$ MPN mapping as `VERIFIED` or `REJECTED`.
- **Request Body:**
  ```json
  {
    "verification_status": "VERIFIED"
  }
  ```

---

### Dashboard Router (`/api/v1/dashboard`)

#### `GET /api/v1/dashboard/overview`
Retrieve aggregate intelligence across user BOMs and component catalog.
- **Response Sections:**
  - `summary`: Component counts, matched counts, obsolete counts, compliance issues.
  - `lifecycle_distribution`: Distribution of Active, NRND, Obsolete, Deprecated, and Unknown parts.
  - `risk_distribution`: Distribution of Low, Medium, High, and Critical risk components.
  - `eol_timeline`: Upcoming end-of-life dates sorted by years remaining.
  - `components_requiring_attention`: Top 10 high-risk or obsolete parts requiring immediate action.
  - `supplier_risk`: Single-source vs multi-source supplier breakdowns.
  - `recent_boms`: Recent upload history with dynamically computed match rates and risk scores.
