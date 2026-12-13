# Controlled Live DigiKey Identity Resolution Feasibility Report

**Date:** 2026-12-09  
**Study Mode:** Read-Only Controlled Live Feasibility Test (`0` application source edits, `0` database writes, `0` Gemini/Nexar/PCN calls)  
**Primary Subject:** 46-component representative sample from [July_Software_04B.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/industry_test_data/July_Software_04B.xlsx) (`1,003` valid components; earlier 100-component test upload excluded)  
**Input References:**
- [INDUSTRY_IDENTITY_FEASIBILITY_REPORT.md](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/INDUSTRY_IDENTITY_FEASIBILITY_REPORT.md)
- [INDUSTRY_COMPONENT_RESOLUTION_AUDIT.xlsx](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/INDUSTRY_COMPONENT_RESOLUTION_AUDIT.xlsx)
- [INDUSTRY_46_COMPONENT_TEST_PLAN.csv](file:///c:/Users/nikhi/.gemini/antigravity-ide/scratch/bom-manager/docs/INDUSTRY_46_COMPONENT_TEST_PLAN.csv)

---

## 1. Executive Summary

- A controlled live DigiKey Product Information V4 `KeywordSearch` (`Limit=10`) feasibility test was executed strictly read-only in memory across the **`31` eligible queries** of the **`46`-component sample** (`15` internal/custom items excluded offline prior to transmission), using **`1` OAuth request** (`max 2`) and **`31` product requests** (`max 35`), with **`0` errors, `0` retries, and `0` rate-limit hits**.
- **Measured Live Identity Confirmation Rate (`2 / 31` queried = `6.45%`; `2 / 46` full sample = `4.35%`):**
  - Only **`1`** existing verified mapping (`BLM18AG102SN1D`) and **`1`** single-OEM direct MPN (`ADSP-21060CZ-133`) achieved automated canonical MPN + manufacturer confirmation (`15.5` product API calls per confirmed identity overall; `5.0` within Group A).
- **Measured Candidate Discovery Rate (`13 / 31` queried = `41.94%`; `13 / 46` full sample = `28.26%`):**
  - **`4`** components (`MAX 232MJE`, `CRG0805F10K`, `JAN 1N4148UR-1`, `4101-002`) yielded an exact MPN + related OEM candidate requiring alias/distributor/multi-OEM confirmation (**promising unverified candidates** — NEVER auto-approved).
  - **`9`** components (`1` multi-OEM MIL MPN, `4` description clues, `4` spec searches) narrowed DigiKey results to **`2–10` plausible candidates** requiring engineering review.
- **Empirical Verdict on Unresolved Categories:**
  - **Numeric 9-digit IDs (`Group B`):** **`0 / 3` (`0.0%`)** hit rate — confirms `185xxxxxx`/`186xxxxxx`/`296xxxxxx` numbers are internal company ERP identifiers, making automated numeric DigiKey discovery **unjustified**.
  - **Multi-OEM & Alias Cleanup (`Group A` / `C`):** Stripping distributors, deduplicating same-OEM names, and fixing DigiKey divisional/acquisition manufacturer aliases (`Maxim -> Analog Devices`, `TYCO -> TE Connectivity Passive`, `CTS/Tusonix`, `TDK AMERIKA -> TDK`, `Microsemi -> Microchip`) has **high deterministic value**.
  - **90% Coverage Target (`>= 903 / 1,003`):** Even with all software/DigiKey candidate improvements (`~280–369` components = `27.9%–36.8%`), **`>= 90%` coverage is impossible without company-supplied IPN-to-MPN / ERP / AML / PO cross-references**.

---

## 2. Pre-Test Safety & Configuration Verification

All mandatory safety checks passed before any outbound request was permitted:

| Check Item | Verified Pre-Test Value |
|---|---|
| Production DB SHA-256 (`backend/bom_manager.db`) | `27C0890D4DB7882DF63490A8D3EA93AA5D8BA0C224FE719B9403235D5F1A5D62` |
| Original Excel SHA-256 (`July_Software_04B.xlsx`) | `1158196AA134D5753F5ABA20558E26E0DCD85856DB8924FF377911C0AE8D13FA` |
| Isolated DB SHA-256 (`industry_100_reverify.db`) | `DB821DE52AE8B2E110480DF71BB345272FE33B47AC09308F4EC278FFE3ED7399` |
| Isolated DB SQLite Check (`?mode=ro`) | `PRAGMA integrity_check = ok`; `PRAGMA foreign_key_check = []` |
| Sample Uniqueness | `46` total rows, `46` unique `original_part_number` values |
| Query Plan Split | `31` eligible queries (`31` unique query strings), `15` excluded offline |
| DigiKey Credentials Available | Confirmed present in `.env` (`True`; never printed or exposed) |
| Configured Locale | `Site = IN`, `Currency = INR`, `Language = en` |
| Retention & Subscription Gates | `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED = False`; `DIGIKEY_PCN_ENDPOINT_CONFIRMED = False` |
| Gemini & Nexar Protection | Isolated probe disabled `AI_API_KEY` in-process and never invoked Gemini or Nexar |

---

## 3. Sample Composition (`46` Unique Components)

| Sample Group | Total Sample | Eligible for Live Query | Excluded Offline | Reason for Offline Exclusion |
|---|---:|---:|---:|---|
| **A. Direct MPN Candidates** | 10 | 10 | 0 | All 10 represent commercial/MIL MPN formats |
| **B. Numeric Identifiers** | 10 | 3 | 7 | `2` custom mechanical/PCB artifacts + `5` generic IPNs without specs |
| **C. Hyphenated Internal & Drawing IDs** | 10 | 3 | 7 | `5` custom PCBs/HAL/Supraero/mold drawings + `2` generic `4-4-2` connectors |
| **D. Description-Based MPN Clues** | 6 | 6 | 0 | `185489328`, `185586226`, `186440693`, `1380-0664-01`, `1380-0845-00`, `1380-7228-01` |
| **E. Specification-Based Searches** | 10 | 9 | 1 | `sl=53` (`185333068`, Coilcraft 1206 inductor) excluded due to missing inductance value |
| **Total** | **46** | **31** | **15** | — |

---

## 4. Actual Request Counts & Outbound Telemetry

All requests remained strictly within the authorized budget (`max OAuth = 2`, `max Product = 35`):

| Telemetry Counter | Budget Limit | Actual Executed | Status |
|---|---:|---:|---|
| DigiKey OAuth Requests | `2` | **`1`** | Within budget |
| DigiKey Product Requests (`KeywordSearch`, `Limit=10`) | `35` (`31` planned) | **`31`** | Within budget |
| DigiKey `ProductDetails` Requests | `0` | **`0`** | Compliant |
| DigiKey PCN Requests | `0` | **`0`** | Compliant |
| Total Attempted / Transmitted DigiKey HTTP Calls | `37` | **`32`** (`1` auth + `31` search) | `0` blocked, `0` retries, `0` failures |
| Rate-Limit Hits (`429`) / Auth Failures (`401`/`403`) | `0` | **`0`** / **`0`** | Clean (`daily_limit=1000`, `daily_remaining=969`) |
| Gemini API Requests | `0` | **`0`** | Zero calls |
| Nexar API Requests | `0` | **`0`** | Zero calls |
| Database Writes (Production & Isolated) | `0` | **`0`** | Read-only preserved |

---

## 5. Group-Wise Feasibility Results

> **Compliance Note on Outcome Accounting:** Raw diagnostic evaluation ran purely in memory without saving DigiKey product payloads. During in-memory classification, `sl=493` (`MAX 232MJE`) matched `1` exact MPN under the Maxim -> Analog Devices acquisition family (`exact_mpn_acq_oem=1`) plus `1` variant match, and was initially labeled `PARTIAL_MPN_MATCH_ONLY` by an `existing_status == 'AMBIGUOUS'` branch guard; its true classification under the Section 7 taxonomy is `PROMISING_UNVERIFIED_CANDIDATE` (acquisition alias confirmation required). Both the reconciled engineering count and the raw branch note are documented transparently below.

### Summary by Investigation Group

| Group | Sample | Queried | API Calls | `EXISTING_VERIFIED_MAPPING_CONFIRMED` | `EXACT_IDENTITY_CONFIRMED` | `PROMISING_UNVERIFIED_CANDIDATE` | `MULTIPLE_PLAUSIBLE_CANDIDATES` | `PARTIAL_MPN_MATCH_ONLY` | `MANUFACTURER_MISMATCH` | `NO_RELEVANT_RESULT` | `INSUFFICIENT_SOURCE_INFO` | `CUSTOM_DOC_REQUIRED` | Errors / Not Queried |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **A. Direct MPN** | 10 | 10 | 10 | 1 | 1 | 3 *(2+sl493)* | 1 | 0 *(1 raw)* | 0 | 4 | 0 | 0 | 0 |
| **B. Numeric ID** | 10 | 3 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 5 | 2 | 0 |
| **C. Hyphenated ID** | 10 | 3 | 3 | 0 | 0 | 1 | 0 | 0 | 0 | 2 | 2 | 5 | 0 |
| **D. Desc Clues** | 6 | 6 | 6 | 0 | 0 | 0 | 4 | 0 | 0 | 2 | 0 | 0 | 0 |
| **E. Spec Search** | 10 | 9 | 9 | 0 | 0 | 0 | 4 | 0 | 1 | 4 | 1 | 0 | 0 |
| **Total Sample** | **46** | **31** | **31** | **1** | **1** | **4** | **9** | **0** | **1** | **15** | **8** | **7** | **0** |

*(`15` excluded items were intentionally not queried offline and assigned `8` `INSUFFICIENT_SOURCE_INFORMATION` + `7` `CUSTOM_DOCUMENTATION_REQUIRED`; `0` eligible queries were aborted or unqueried.)*

---

## 6. Exact Identity Confirmation Statistics

- **Confirmed Identities (`EXISTING_VERIFIED_MAPPING_CONFIRMED` + `EXACT_IDENTITY_CONFIRMED`):**
  - Across **queried components (`n = 31`)**: **`2 / 31` (`6.45%`)**
    - `sl=541` (`BLM18AG102SN1D`, `Murata Electronics`) — `EXISTING_VERIFIED_MAPPING_CONFIRMED` (`1` candidate matched exact MPN + canonical OEM).
    - `sl=436` (`ADSP-21060CZ-133`, `Analog Devices`) — `EXACT_IDENTITY_CONFIRMED` (`1` candidate matched exact MPN + canonical OEM).
  - Across **Direct MPN group (`n = 10`)**: **`2 / 10` (`20.00%`)** strict automatic confirmation without alias/OEM UI review (`5 / 10` = `50.00%` if counting `PROMISING_UNVERIFIED_CANDIDATE` multi-OEM/acquisition exact MPN hits).
  - Across **full sample (`n = 46`)**: **`2 / 46` (`4.35%`)**.
- **Product Requests per Confirmed Identity:** `31 / 2` = **`15.5` API requests per confirmed identity** overall (`10 / 2` = **`5.0`** within Group A).
- **Overall Unresolved Rate (All items not strictly confirmed):** **`29 / 31` (`93.55%`)** of queried items; **`44 / 46` (`95.65%`)** of the entire sample.

---

## 7. Candidate Discovery Statistics (Unverified — Human Review Required)

Counting `PROMISING_UNVERIFIED_CANDIDATE` (`4`) + `MULTIPLE_PLAUSIBLE_CANDIDATES` (`9`) **separately** from confirmed identities:

- **Queried Candidate Discovery Rate (`n = 31`):** **`13 / 31` (`41.94%`)** returned plausible unverified candidate(s) (`4` promising exact/alias/multi-OEM candidates + `9` multi-variant/parametric candidate lists).
- **Full-Sample Candidate Discovery Rate (`n = 46`):** **`13 / 46` (`28.26%`)**.
- **Combined Signal Rate (Confirmed `2` + Candidates `13`):** **`15 / 31` (`48.39%`)** of queried rows produced actionable DigiKey hits (`2` auto-confirmed, `13` requiring engineer/parser resolution).
- **Rule Enforcement:** Zero promising or multi-candidate results were auto-approved or written to any mapping, lifecycle, pricing, compliance, or risk record.

---

## 8. Failed, Mismatched, and Excluded Search Analysis

### Live Queries Returning `NO_RELEVANT_RESULT` (`15 / 31` = `48.39%`) or `MANUFACTURER_MISMATCH` (`1 / 31`)
1. **Group A Military / Defense / Custom-Suffix MPNs (`4`):**
   - `BU61688P3-110` (DDC MIL-STD-1553B transceiver), `D38999/20WE35PB-CA2` (Amphenol special finish/keying MIL connector), `08051C104KA300J` (special lot/packaging ceramic cap code), and `M20-9993605` (Harwin / FCI OEN India strip header) returned `0` hits in DigiKey India V4 keyword search. **Crucial finding:** zero DigiKey results reflects commercial catalog scope / export / specialty variants, **not obsolescence**.
2. **Group B Numeric Internal ERP Codes (`3 / 3` = `100%` `NO_RELEVANT_RESULT`):**
   - `185274925` (`Nvent schroff` / `CALMARK`), `186438309` (`RADIALL`), and `296201940` (`ACIME TECHNOLOGY GROUPE AMW`) returned HTTP `200` with `0` hits — proving these 9-digit codes are internal company ERP identifiers.
3. **Group C Hyphenated Specialty / Internal `4-4-2` Codes (`2 / 3` `NO_RELEVANT_RESULT`):**
   - `14099084-9` (`MILTON ROSS CO.` specialty mounting pad) and `1370-4562-91` (`MILCOR CORP.` internal `4-4-2` diode code) returned `0` hits.
4. **Group D Description Clues (`2 / 6` `NO_RELEVANT_RESULT`):**
   - `186440693` (`HCPL0211 Avago Broadcom` query): adding free-text dual OEM keywords `"Avago Broadcom"` alongside unhyphenated `HCPL0211` overly constrained DigiKey keyword matching -> `0` hits.
   - `1380-7228-01` (`AD7228U` query): legacy ceramic/grade variant unavailable on DigiKey IN catalog -> `0` hits.
5. **Group E Spec Searches (`4` `NO_RELEVANT_RESULT` + `1` `MANUFACTURER_MISMATCH`):**
   - Local Indian vendor (`MF2510E+1PER 100PPM` / `MFR ELECTRONIC COMPONENTS(INDIA)`), legacy Harris/Intersil DIP-16 (`1381-4902-00`), overly narrow free-text combinations (`BI Technologies 220uH SMD inductor`, `Murata 3300pF T filter SMD 2A`) returned `0` hits; `189475445` (`TDK CORPORATION AMERIKA`) returned `4` catalog items rejected by `_manufacturers_match` because `ManufacturerCanonicalizer` does not normalize `"TDK CORPORATION AMERIKA"` to `"TDK Corporation"`.

### Excluded Offline Components (`15 / 46` = `32.61%`)
- **`7` Custom Documentation Required:** `120214406` (Safran Seal Ring), `236418874` (Tooled Filter PCB), `260947968-B` (Supraero Seal Cover), `262172829-00` (Boue Moules wheel base mold), `5148A-10` (HAL Nasik clamp), `723944-B` (HAL Hyderabad terminal), `SML-1084-12-001/1.00` (Micropack FR4 PCB). Note `5148A-10`, `723944-B`, and `SML-1084-12-001/1.00` (`8` total in the `1,003` BOM) are currently misclassified `MPN` -> `RESOLVED` by regex and must be reclassified to custom documentation.
- **`8` Insufficient Source Information:** Generic nouns lacking key values/MPNs (`140394451`, `185006562`, `185301826`, `186212622`, `140892121`, `1440-0763-03`, `1480-0011-73`, `185333068`).

---

## 9. Multiple-Manufacturer & Canonicalizer Findings

Offline verification against `ManufacturerCanonicalizer` and live responses revealed two concrete software bottlenecks that block valid exact matches without requiring guesswork:

1. **Multi-OEM Mixing & Parser Defects in Sample:**
   - **Distributors Mixed with OEMs:** `CRG0805F10K` (`3` distributors: `RS COMPONENTS`, `Smart electronics Delhi`, `SMART MODULATOR TECHNOLOGY`) and `JAN 1N4148UR-1` (`1` distributor: `Smart electronics Delhi`) were blocked as `AMBIGUOUS`, yet live DigiKey returned `1` exact OEM + MPN hit matching the underlying real OEM (`TE/Neohm` and `Microsemi/Microchip`).
   - **Legacy/Acquisition OEM Pairs (`4101-002`, `M39003/01-2792`):** `4101-002` (`CTS Corporation (Formarly Tusonix), TUSONIX`) returned `1` exact MPN match; `M39003/01-2792` (`5` listed OEMs) returned `2` exact MIL MPN hits across distinct OEMs in the BOM list, proving multi-OEM rows need per-OEM candidate selection rather than flat rejection or auto-picking the first OEM.
   - **Trailing Typo Defect (`BU61688P3-110`):** `,DDC, UAS(UNITED STATES)` still splits `'UAS'` as a bogus second OEM.
2. **Production `_manufacturers_match` Rejecting Valid DigiKey Divisional/Post-Acquisition Names:**
   Direct execution of `_manufacturers_match(bom_mfr, dk_mfr)` confirmed `False` on real pairs:
   - `MAXIM(UNITED STATES)` vs `Analog Devices Inc./Maxim Integrated` -> `False` (`'maxim integrated'` vs `'analog devices maxim integrated'`)
   - `TYCO ELECTRONICS(SWITZERLAND)` vs `TE Connectivity Passive Product` -> `False`
   - `CTS Corporation ( Formarly Tusonix)` vs `CTS Electronic Components` -> `False`
   - `TDK CORPORATION AMERIKA` vs `TDK Corporation` -> `False` (`'tdk amerika'` vs `'tdk'`)
   - `MICROSEMI CORP` vs `Microchip Technology` -> `False`
   - `HARRIS (RCA & GE SEMICONDUCTOR)` vs `Renesas Electronics Corporation` -> `False`
   *(Controlled acquisition relationships like Maxim -> Analog Devices or Microsemi -> Microchip still require explicit alias/engineer confirmation rules rather than blind equivalence.)*

---

## 10. Description Extraction Findings (`Group D`: `6 / 6` Queried)

- **`4 / 6` (`66.7%`) returned relevant variant shortlists within BOM OEM scope:**
  - `185489328` (`320C31` DSP): **`7` plausible candidates** matching clue + TI.
  - `185586226` (`LM2901`): **`10` plausible candidates** across BOM OEMs (`TI`, `ST`, `onsemi`).
  - `1380-0664-01` (`664TD-UNI`): **`3` plausible candidates** matching Analog Devices `664TD` family.
  - `1380-0845-00` (`845SQ`): **`2` plausible candidates** matching Analog Devices `845SQ` family.
- **`0 / 6` auto-confirmed:** Multiple packages (`SO8`/`DIP`/`TSSOP`/`PGA`), temperature grades, and speed suffixes exist for every base clue, proving **description clues must NEVER auto-approve mappings** — they belong strictly in an engineer candidate-selection UI.
- **Query Formatting Lesson:** Combining unhyphenated base text with dual vendor names (`HCPL0211 Avago Broadcom`) produced `0` hits; searching clean base clues (`HCPL-0211` / `HCPL0211`) without multi-vendor keyword clutter is essential.

---

## 11. Numeric & Specification Search Findings (`Group B` & `E`)

- **Numeric Identifier Search (`Group B`):** `0 / 3` live hits (`185274925`, `186438309`, `296201940`). `9`-digit BOM numeric IDs are company ERP codes, not DigiKey OEM catalog numbers.
- **Specification-Based Search (`Group E`):**
  - `4 / 9` (`44.4%`) returned **`2–10` BOM-OEM-matched candidates** (`1308-5354-92` `549 Ohm`, `1308-6130-13` `3.01k`, `1380-0120-04` `-12V TO-39`, `1382-7512-98` `64Kx8 200ns EPROM`).
  - `0 / 9` uniquely identified an exact component because wattage, tolerance, package dimensions, or OTP vs UV-window grade are absent from the BOM description.
  - Conclusion: Spec search is useful ONLY as a **secondary manual engineering lookup assistant**, never an automated resolution engine.

---

## 12. Recommended Implementation Priorities (Study Verdict — Not Implemented Yet)

| Change / Improvement | BOM Scope | Live Feasibility Evidence | Reliability | Est. API Cost | Human Verification | Company Docs Needed | Priority |
|---|---:|---|---|---|---|---|---|
| **Company IPN-to-MPN / ERP / AML Import** | `589+` (`513` H + `76` F + multi-OEMs) | `0 / 3` numeric + `0` internal `4-4-2` hits prove ERP IDs cannot be guessed from DigiKey | Very High | `0` API calls | Admin review | ERP Material Master / AML / AVL / PO history | **P1 (Critical)** |
| **Custom PCB / HAL Classification Fix** | `8` misclassified MPNs (`14` custom total) | Prevents false COTS resolution (`SML-*`, `5148A-10`, `723944-B`) | High | Saves `8` calls | None | PCB Gerber / HAL drawings | **P1 (Safety)** |
| **Parser `'UAS'` Fix, Same-OEM Dedup & Distributor Strip** | `93` (`60` dup + `28` dist + `5` `'UAS'`) | `CRG0805F10K` & `JAN 1N4148UR-1` matched exact MPNs once distributors ignored | High (`>95%`) | `<=1` per unique MPN | Low (canonical dedup only) | None | **P2 (High)** |
| **DigiKey Divisional & Acquisition OEM Aliases + Multi-OEM Candidate UI** | `53–74` multi-OEM MPNs + alias fixes (`MAX 232MJE`, `TDK AMERIKA`) | `_manufacturers_match` rejected `ADI/Maxim`, `TE Passive`, `CTS Elec`, `TDK` | High (with review) | `1` per selected OEM | Engineer confirms OEM/alias | Multi-OEM AVL if `>1` valid OEM | **P2 / P3 (High)** |
| **Description Clue Multi-Candidate Discovery UI** | `6` description clues (`4` missed by current regex) | `4 / 6` returned `2–10` valid family/package options | Medium-High | `~6` calls (`Limit=10`) | Mandatory suffix selection | Optional confirmation | **P4 (Medium)** |
| **Specification-Based Candidate Discovery UI** | `22` spec-rich IPNs | `4 / 9` returned `2–10` plausible candidates; `0` unique IDs | Low-Medium | `~22` calls | Mandatory engineering approval | Missing electrical specs | **P5 (Low)** |
| **Bulk Controlled Numeric ID Search** | `21` numeric IDs | **`0 / 3` (`0.0%`)** hit rate | Very Low | Wasted quota | Mandatory proof | ERP IPN mapping instead | **Not Justified (Defer)** |

---

## 13. Revised 90% Coverage Feasibility (`1,003` Components; Target `>= 903`)

Recognizing the baseline adjustment (`210` nominal resolved minus `8` misclassified custom PCBs/HAL items = **`202` valid baseline resolved identities**, `20.14%`), and strictly **avoiding statistical extrapolation from the non-random 46-component sample**:

| Scenario (1,003 Components) | Scope / Assumptions | Estimated Recoverable Identities | % of 1,003 | Achieves `90%` (`903`)? |
|---|---|---:|---:|---|
| **Baseline (Measured Today)** | `26` DB mappings + `176` clean single-OEM MPNs (`8` PCBs excluded) | **`202`** (`210` nominal) | `20.1%` | **No** |
| **Conservative (Software Only, No Company ERP)** | Baseline `202` + `~60` same-OEM/typo cleanup + `~18` exact distributor-strip hits; `0` spec/numeric auto-resolve | **`~280`** | `27.9%` | **No** (`-623` short) |
| **Moderate (Software + Alias Fixes + Engineer Review on G/D/E, No Company ERP)** | Baseline `202` + `~93` parser/dup/dist + `~35` multi-OEM engineer selections + `4` description clues + `~8` spec approvals | **`~342`** | `34.1%` | **No** (`-561` short) |
| **Optimistic (Full Software + Full Multi-OEM/Clue/Spec Engineer Sign-Off, No Company ERP)** | Baseline `202` + `93` + `53` multi-OEMs + `6` desc clues + `~15` spec approvals | **`~369`** | `36.8%` | **No** (`-534` short) |
| **With Company ERP / AML / AVL Cross-Reference (`P1`)** | Above software gains (`~342`) + company-supplied IPN-to-MPN / AML bulk ingestion (`~565–610` of `589+` internal codes) | **`~907 – 952`** | **`90.4% – 94.9%`** | **Feasible** *(subject to non-COTS/MIL sources & portal terms)* |

**Company Information Mandatory for `>= 90%`:**
- ERP Material Master / IPN-to-MPN cross-reference table (`589+` internal codes in Methods `H` and `F`).
- Approved Manufacturer / Vendor List (AML/AVL) & historical PO records (`74` multi-OEM choices + `350` legacy OEM disambiguations).
- Custom PCB Gerbers, HAL/Supraero/Safran mechanical prints (`14` custom items), and supplementary military/defense catalogs (`D38999/*`, `M39003/*`, `BU61688P3-110`, India-local OEMs).

---

## 14. Remaining Blockers & Data Retention Compliance

- **Data Retention Compliance Verified:**
  - `DIGIKEY_PERSISTENT_STORAGE_CONFIRMED = False` and `DIGIKEY_PCN_ENDPOINT_CONFIRMED = False` remained enforced throughout.
  - All DigiKey V4 responses were processed strictly in Python RAM during execution and discarded on exit.
  - **Zero** DigiKey-returned MPN candidates, product descriptions, lifecycle statuses, EOL flags, stock quantities, pricing tiers, RoHS values, URLs, or parametric specifications were written to SQLite, CSV, Excel, JSON, logs, or this report.
- **Remaining Operational Blockers:**
  1. Missing company ERP/AML/PO cross-reference data (`~60%–69%` of BOM).
  2. DigiKey Developer Portal persistent-storage confirmation still `False` (preventing permanent local DigiKey caching beyond transient sessions).
  3. Defense/MIL-STD (`D38999/*`, `DDC`, `HAL`, `Safran`) and local Indian vendor coverage outside DigiKey India V4 commercial scope.
  4. `_manufacturers_match` divisional/acquisition alias gaps (`ADI/Maxim`, `TE Passive`, `CTS Electronic Components`, `TDK Corporation`, `Microsemi/Microchip`).

---

## 15. Final Integrity Verification

After completing the controlled live probe:

- **Production DB (`backend/bom_manager.db`) SHA-256:** `27C0890D4DB7882DF63490A8D3EA93AA5D8BA0C224FE719B9403235D5F1A5D62` *(identical to pre-test hash — `0` writes)*
- **Original Excel (`industry_test_data/July_Software_04B.xlsx`) SHA-256:** `1158196AA134D5753F5ABA20558E26E0DCD85856DB8924FF377911C0AE8D13FA` *(identical to pre-test hash — `0` edits)*
- **Isolated DB (`industry_100_reverify.db`) SHA-256 & Integrity:** `DB821DE52AE8B2E110480DF71BB345272FE33B47AC09308F4EC278FFE3ED7399` *(identical to pre-test hash — `0` writes; `PRAGMA integrity_check = [('ok',)]`, `PRAGMA foreign_key_check = []`)*
- **Application Source Code:** **`0`** modifications made to `backend/app/`, `frontend/src/`, risk engine, AI engine, reports module, or `digikey_client.py`. (Standalone probe script existed solely in the external scratch directory.)
- **External API Requests Consumed:** DigiKey OAuth `1`, DigiKey Product KeywordSearch `31`, Gemini `0`, Nexar `0`, DigiKey PCN `0`.
