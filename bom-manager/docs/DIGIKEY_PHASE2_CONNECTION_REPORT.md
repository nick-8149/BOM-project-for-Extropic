# Phase 2 — DigiKey Authentication & Controlled API Connection Report

**Date:** 2026-12-01  
**Organization / Application:** `VITP` / `ComponentFinder` (Production, Product Information V4 Enabled)  
**Test Script:** `backend/scripts/check_digikey_connection.py`  
**Total Live Requests Executed:** `2` (`1` OAuth2 token POST + `1` Keyword Search POST, `0` retries)  
**Security Notice:** All Client IDs, Client Secrets, and OAuth Access Tokens were kept in memory only and never printed, logged, or persisted.

---

## 1. Authentication Test Results

- **Endpoint:** `POST https://api.digikey.com/v1/oauth2/token`
- **Grant Type:** `client_credentials` (`application/x-www-form-urlencoded`)
- **HTTP Status:** `200 OK`
- **Authentication Result:** **SUCCESS**
- **Token Type:** `Bearer`
- **Token Expiration Duration (`expires_in`):** `599` seconds (~10 minutes)
- **Error:** `None`

---

## 2. Product Lookup Test Results

- **Endpoint:** `POST https://api.digikey.com/products/v4/search/keyword`
- **Request Payload:** `{"Keywords": "LM358P", "Limit": 5, "Offset": 0}`
- **Request Headers:** `Authorization: Bearer REDACTED`, `X-DIGIKEY-Client-Id: REDACTED`, `X-DIGIKEY-Locale-Site: IN`, `X-DIGIKEY-Locale-Currency: INR`, `X-DIGIKEY-Locale-Language: en`, `Content-Type: application/json`, `Accept: application/json`
- **HTTP Status:** `200 OK`
- **Locale Confirmed (`SearchLocaleUsed`):** `{"Site": "IN", "Language": "en", "Currency": "INR"}`
- **Results Returned:**
  - `ExactMatches` array length: `1`
  - `Products` page count: `5` (`ProductsCount` total: `16`)
- **Exact Match Verification (`LM358P` from `Texas Instruments`):** **PASSED** via `ExactMatches[0]` (`ManufacturerProductNumber="LM358P"`, `Manufacturer.Name="Texas Instruments"`).
- **Candidate Summary (Strict Exact Matching Applied):**

| Index | Source List | Manufacturer | MPN | `ProductStatus.Status` | Exact Match? |
|---|---|---|---|---|---|
| 0 | `ExactMatches` | `Texas Instruments` | `LM358P` | `Active` | **YES (`EXACT_MATCH`)** |
| 1 | `Products` | `STMicroelectronics` | `LM358PT` | `Active` | NO |
| 2 | `Products` | `Texas Instruments` | `LM358PE3` | `Obsolete` | NO |
| 3 | `Products` | `Texas Instruments` | `LM358PWRG3` | `Obsolete` | NO |
| 4 | `Products` | `Texas Instruments` | `LM358PSR` | `Active` | NO |
| 5 | `Products` | `Texas Instruments` | `LM358PWRG4-JF` | `Obsolete` | NO |

---

## 3. Sanitized Response Structure

Root keys returned by `POST /products/v4/search/keyword`:
- `ExactMatches` (`list` — length `1`)
- `Products` (`list` — length `5`)
- `ProductsCount` (`int` — `16`)
- `SearchLocaleUsed` (`dict`: `Site`, `Language`, `Currency`)
- `FilterOptions` (`dict`)
- `AppliedParametricFiltersDto` (`list`/`null`)

Top-level keys inside the exact-matched `Product` object (`ExactMatches[0]`):
`BackOrderNotAllowed`, `BaseProductNumber`, `Category`, `Classifications`, `DatasheetUrl`, `Description`, `Discontinued`, `EndOfLife`, `Manufacturer`, `ManufacturerLeadWeeks`, `ManufacturerProductNumber`, `ManufacturerPublicQuantity`, `Ncnr`, `NormallyStocking`, `OtherNames`, `Parameters`, `PhotoUrl`, `PrimaryVideoUrl`, `ProductStatus`, `ProductUrl`, `ProductVariations`, `Series`, `UnitPrice`.

---

## 4. Actual API Response Field Names & Data Types (`ExactMatches[0]`)

| Requested Item | Presence | Actual JSON Path | Python Type | Sanitized Observed Value / Summary |
|---|---|---|---|---|
| **Manufacturer name** | Present (valid) | `ExactMatches[0].Manufacturer.Name` | `str` | `"Texas Instruments"` |
| **Manufacturer ID** | Present (valid) | `ExactMatches[0].Manufacturer.Id` | `int` | `296` |
| **Manufacturer product number** | Present (valid) | `ExactMatches[0].ManufacturerProductNumber` | `str` | `"LM358P"` |
| **DigiKey product number** | Present (valid) | `ExactMatches[0].ProductVariations[0].DigiKeyProductNumber` | `str` | `"296-1395-5-ND"` |
| **Product description** | Present (valid) | `ExactMatches[0].Description.ProductDescription` / `.DetailedDescription` | `str` / `str` | `"IC OP AMP 2CH 8-PDIP"` / `"Standard (General Purpose) Amplifier 2 Circuit 8-PDIP"` |
| **ProductStatus.Id** | Present (valid) | `ExactMatches[0].ProductStatus.Id` | `int` | `0` |
| **ProductStatus.Status** | Present (valid) | `ExactMatches[0].ProductStatus.Status` | `str` | `"Active"` |
| **EndOfLife** | Present (valid) | `ExactMatches[0].EndOfLife` | `bool` | `false` |
| **Discontinued** | Present (valid) | `ExactMatches[0].Discontinued` | `bool` | `false` |
| **QuantityAvailable** *(top-level)* | **Not returned** | `ExactMatches[0].QuantityAvailable` | `None` | Top-level `QuantityAvailable` absent in `ExactMatches[0]`; see `ProductVariations[0].QuantityAvailableforPackageType` (`int`: `0`) and `ManufacturerPublicQuantity` |
| **Packaging variants** | Present (valid) | `ExactMatches[0].ProductVariations` | `list` (len `1`) | Variation 0: `DigiKeyProductNumber="296-1395-5-ND"`, `PackageType={"Id": 6, "Name": "Tube"}`, `QuantityAvailableforPackageType=0`, `StandardPricing` (8 tiers) |
| **StandardPricing** | Present (valid) | `ExactMatches[0].ProductVariations[0].StandardPricing` | `list` (len `8`) | Tier 1: `BreakQuantity=1, UnitPrice=31.39, TotalPrice=31.39`; Tier 2: `10 -> 21.97`; Tier 3: `50 -> 18.0518` |
| **Currency** | Present (valid) | `SearchLocaleUsed.Currency` | `str` | `"INR"` |
| **DatasheetUrl** | Present (valid) | `ExactMatches[0].DatasheetUrl` | `str` | `"https://www.ti.com/general/docs/suppproductinfo.tsp?distId=10&gotoUrl=https%3A%2F%2Fwww.ti.com%2Flit%2Fgpn%2Flm358"` |
| **ProductUrl** | Present (valid) | `ExactMatches[0].ProductUrl` | `str` | `"https://www.digikey.in/en/products/detail/texas-instruments/LM358P/277042"` |
| **RoHS information** | Present (valid) | `ExactMatches[0].Classifications.RohsStatus` | `str` | `"ROHS3 Compliant"` |
| **Technical parameters** | Present (valid) | `ExactMatches[0].Parameters` | `list` (len `15`) | E.g., `Amplifier Type="Standard (General Purpose)"`, `Number of Circuits="2"`, `Slew Rate="0.3V/µs"`, `Gain Bandwidth Product="700 kHz"` |
| **EOL date** | **Not returned** | — | `None` | Not returned by KeywordSearch V4 |
| **Last-time-buy date** | **Not returned** | — | `None` | Not returned by KeywordSearch V4 |
| **Last-ship date** | **Not returned** | — | `None` | Not returned by KeywordSearch V4 |

---

## 5. Lifecycle Information Availability

- **Available:** `ProductStatus.Id` (`0`), `ProductStatus.Status` (`"Active"`), `EndOfLife` (`false`), and `Discontinued` (`false`). Note that `Products` results also returned `"Obsolete"` for `LM358PE3`, `LM358PWRG3`, and `LM358PWRG4-JF`, proving DigiKey V4 exposes distinct OEM lifecycle statuses across variants.
- **Not Available:** Structured dates (`eol_date`, `last_time_buy_date`, `last_ship_date`) are **not** returned in the KeywordSearch V4 response.
- **Safety Rule Validation:** `LM358P` returned `ProductStatus.Status = "Active"`, `EndOfLife = false`, `Discontinued = false`, while `QuantityAvailableforPackageType = 0`. This live test directly demonstrates why `0` stock **must never** be conflated with obsolescence.

---

## 6. Stock and Pricing Availability

- **Stock:** Returned inside `ProductVariations[].QuantityAvailableforPackageType` (`int`: `0` for `296-1395-5-ND`), **not** as top-level `Product.QuantityAvailable`. (`ManufacturerPublicQuantity` and `NormallyStocking` are also present on the `Product` object.)
- **Pricing:** Returned in `INR` (matching `X-DIGIKEY-Locale-Currency: INR`) via `ProductVariations[].StandardPricing[]` (`8` volume break tiers with `BreakQuantity`, `UnitPrice`, `TotalPrice`) and top-level `UnitPrice`.

---

## 7. Datasheet and Technical Specification Availability

- **Datasheet:** `DatasheetUrl` is present (`str`, TI datasheet redirect URL).
- **Product URL:** `ProductUrl` is present (`str`, localized `https://www.digikey.in/...`).
- **Compliance:** `Classifications.RohsStatus` is present (`"ROHS3 Compliant"`).
- **Technical Specs:** `Parameters` array returned `15` structured electrical/package parameter entries (`ParameterId`, `ParameterText`, `ParameterType`, `ValueId`, `ValueText`).

---

## 8. Rate-Limit Findings

- **Observed Response Headers:**
  - `x-ratelimit-limit`: `"1000"` (daily quota)
  - `x-ratelimit-remaining`: `"999"` (remaining daily requests after this single search call)
- **Not Returned in This `200 OK` Response:** Per-minute rate-limit headers (`X-RateLimit-Burst*`) and `Retry-After` (expected only on `429`).

---

## 9. Nexar vs. DigiKey Field Comparison (Verified)

| Capability | Nexar (`NexarClient` Verified) | DigiKey Product Info V4 (Live Verified) |
|---|---|---|
| **Auth Token Lifetime** | `expires_in` ignored; 401 reactive retry | `expires_in: 599`s (10 min); requires proactive refresh + 401 retry |
| **Search Protocol** | GraphQL `supSearchMpn(q: $mpn, limit: 5)` | REST `POST /products/v4/search/keyword` returning `ExactMatches[]` + `Products[]` |
| **Lifecycle Status** | `specs` `lifecyclestatus` string (`"Production (Last Updated: ...)"`) | `ProductStatus.Status` (`"Active"`, `"Obsolete"`, etc.) + `EndOfLife` + `Discontinued` bools |
| **EOL / LTB / Ship Dates** | `specs` (`eoldate`, `lasttimebuy`, `lastshipdate`) when present | **Not returned** (`None`) |
| **Stock Availability** | Not requested (`None`) | `ProductVariations[].QuantityAvailableforPackageType` |
| **Pricing** | Not requested | `ProductVariations[].StandardPricing[]` (INR supported) + `UnitPrice` |
| **Datasheet & URL** | `source_url` fabricated (`octopart.com/search?q=...`) | Real `DatasheetUrl` & localized `ProductUrl` (`digikey.in`) |
| **RoHS & Tech Specs** | Only 4 lifecycle specs extracted | `Classifications.RohsStatus` + `Parameters[]` (15 attributes for `LM358P`) |

---

## 10. Compatibility with Existing `LifecycleData`

The existing `LifecycleData` Pydantic model (`app/services/lifecycle/models.py`) maps cleanly for core lifecycle fields:
- `manufacturer` $\leftarrow$ `Manufacturer.Name`
- `manufacturer_part_number` $\leftarrow$ `ManufacturerProductNumber`
- `lifecycle_status` $\leftarrow$ normalized from `ProductStatus.Status` + `EndOfLife` + `Discontinued` (with `"Discontinued at Digi-Key"` safety guard!)
- `product_status` $\leftarrow$ `ProductStatus.Status`
- `is_obsolete` / `is_discontinued` $\leftarrow$ mapped conservatively from normalized status / OEM flags
- `end_of_life_date` $\leftarrow$ `None` (no EOL date returned by V4 KeywordSearch)
- `availability_status` $\leftarrow$ optional string derived from `sum(QuantityAvailableforPackageType)` (e.g., `"IN_STOCK"` / `"OUT_OF_STOCK"` — never used as an obsolescence indicator)
- `source` $\leftarrow$ `"digikey"`
- `retrieved_at` $\leftarrow$ UTC timestamp

*(Recommended optional extension in Phase 3/4: add `match_type` to `LifecycleData` so `VERIFIED_ALIAS` vs `EXACT_MATCH` is preserved into `PartIdentityLifecycle`.)*

---

## 11. Missing Data & API Limitations

1. **No EOL / LTB / Last-Ship Dates:** `EndOfLifeDate`, `LastTimeBuyDate`, and `LastShipDate` were not returned. `risk_engine.py` handles `end_of_life_date=None` safely (`eol_risk = 0.0` for `ACTIVE`, `50.0` for non-active without date).
2. **No Top-Level `QuantityAvailable` on `ExactMatches[0]`:** Stock is nested under `ProductVariations[].QuantityAvailableforPackageType`.
3. **Single-Distributor Catalog & Daily Quota (`1,000/day`):** DigiKey V4 reflects DigiKey's catalog only and enforces a `1,000/day` limit (per `x-ratelimit-limit: 1000`), requiring strict gatekeeping and DB-first caching.

---

## 12. Recommended Architecture for Phase 3

1. Create `backend/app/services/lifecycle/digikey_client.py`:
   - Manage OAuth2 token in memory with `expires_at = monotonic() + expires_in - 60` proactive refresh plus single `401` retry.
   - Send `X-DIGIKEY-Client-Id` and `X-DIGIKEY-Locale-*` headers (`IN`, `INR`, `en`).
   - Query `POST /products/v4/search/keyword` (`Limit=5`), inspecting `ExactMatches` **first**, then `Products`.
   - Enforce strict MPN + Manufacturer normalization (`_evaluate_match`) accepting only `EXACT_MATCH` or `VERIFIED_ALIAS`.
   - Normalize `ProductStatus.Status` + `EndOfLife` + `Discontinued` conservatively:
     - `"Obsolete"` or `EndOfLife=True` $\rightarrow$ `OBSOLETE` (only if OEM status confirms; note `"Discontinued at Digi-Key"` with `EndOfLife=False` must **not** auto-classify as `OBSOLETE`, map to `UNKNOWN` or review).
     - `"Not Recommended for New Designs"` / `"NRND"` $\rightarrow$ `NRND`.
     - `"Active"` $\rightarrow$ `ACTIVE`.
     - Anything ambiguous/missing $\rightarrow$ `UNKNOWN`.
   - Track `x-ratelimit-remaining` and raise `DigiKeyClientError` on `400`, `401`, `403`, `429`, `5xx`, or network timeouts (never triggering secondary fallback).
2. Create `backend/app/services/lifecycle/digikey_provider.py` implementing `LifecycleProvider` (`source_name = "digikey"`).
3. Register `"digikey"` lazy factory in `LifecycleProviderRegistry` (keeping `LIFECYCLE_PROVIDER=nexar` active until Phase 6).

---

## 13. Database Integrity Verification (Post-Test)

Verified via read-only SQLite inspection after `check_digikey_connection.py` completed:
- **`bom_manager.db` SHA-256 (Before == After):** `27c0890d4db7882df63490a8d3ea93aa5d8ba0c224fe719b9403235d5f1a5d62` (**unchanged**)
- **`PRAGMA integrity_check;`:** `ok`
- **Historical Verified Nexar Records:** `21` (`part_identity_lifecycle`, `provider='nexar'`, `verification_status='VERIFIED'`, `lookup_status='SUCCESS'`) — **100% intact**.
- **All 20 Table Counts:** Identical to Phase 1 baseline (`boms=2`, `bom_items=84`, `risk_assessments=84`, `part_number_mappings=27`, `part_number_aliases=102`, `alias_review_candidates=92`, `audit_logs=194`).
- **`.env` SHA-256 (Before == After):** `dde4eba8039d5bb7522bfbc31bc44b3c46b4e3a30711b6007f6efcc39d5c24a2` (**unchanged**).
- **`LIFECYCLE_PROVIDER`:** Remains `nexar`.

---

## 14. Remaining Blockers

- **None for Phase 3.** Authentication, Product Information V4 authorization, India/INR localization, exact MPN matching (`LM358P` / `Texas Instruments`), and rate-limit headers are all live-verified.
