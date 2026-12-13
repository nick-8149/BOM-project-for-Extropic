from dataclasses import dataclass, field
import re
from typing import List, Optional, Tuple


@dataclass
class DescriptionClueResult:
    """Structured result of deterministic description MPN clue extraction (always unverified)."""

    raw_clue: Optional[str] = None
    normalized_clue: Optional[str] = None
    clue_classification: str = "NO_RELIABLE_CLUE"  # FULL_MPN_CANDIDATE | PARTIAL_MPN_CLUE | PRODUCT_FAMILY_CLUE | AMBIGUOUS_CLUE | NO_RELIABLE_CLUE
    extraction_reason: Optional[str] = None
    requires_suffix_or_grade_verification: bool = False
    rejected_tokens: List[str] = field(default_factory=list)


class PartClassifier:
    """Conservatively classifies BOM part numbers into MPN, IPN, CUSTOM, AMBIGUOUS, or MISSING."""

    # Purely internal numeric ERP codes (8-12 digits, e.g. 120214406, 20014341)
    IPN_PATTERN = re.compile(r"^\d{8,12}$")

    # Company 4-4-2 internal component catalog numbers (e.g. 0324-0475-02, 1440-0025-09, 1480-0011-73)
    IPN_DASHED_442_PATTERN = re.compile(r"^\d{4}-\d{4}-\d{2}$")

    # 9-12 digit internal numbers with drawing/issue revision suffix (e.g. 260947968-B, 262172829-00, 185289070 I)
    IPN_REV_SUFFIX_PATTERN = re.compile(r"^\d{9,12}(?:-[A-Z0-9]{1,2}|\s+[A-Z0-9])$", re.IGNORECASE)

    # 12NC internal codes with spaces (e.g. 4530 119 101 66)
    IPN_12NC_PATTERN = re.compile(r"^\d{4}\s+\d{3}\s+\d{3}\s+\d{2}$")

    # Customer SML PCB drawing number pattern (e.g. SML-1083-12-006/1.00, SML-1084-12-001/1.00)
    _CUSTOM_SML_PCB_RE = re.compile(r"^SML-\d{4}-\d{2}-\d{3}/\d+\.\d{2}$", re.IGNORECASE)

    # Standard alphanumeric / dashed / slashed MPN pattern (allows legitimate TE/Molex dashed MPNs like 14099084-9, 87831-1411, 3-487952-0)
    MPN_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9\-\/\.]{4,}$", re.IGNORECASE)

    # Recognized MPN variants with benign ERP formatting whitespace/characters:
    # - MIL-PRF prefixes: "JAN 1N4148UR-1", "JANTX 1N5811"
    # - Prefix space before digit: "MAX 232MJE" -> "MAX232MJE"
    # - Stray space before hyphen: "CY37064P44 -154JI" -> "CY37064P44-154JI"
    # - Oscillator MPNs with _ / + frequency codes: "M572T33_14.7456-1/-40+85"
    _MIL_SPACE_MPN_RE = re.compile(r"^(?:JAN|JANTX|JANTXV|JANS)\s+[0-9A-Z][A-Z0-9\-\/\.]{3,}$", re.IGNORECASE)
    _PREFIX_SPACE_MPN_RE = re.compile(r"^[A-Z]{2,5}\s+\d[A-Z0-9\-\/\.]{2,}$", re.IGNORECASE)
    _HYPHEN_SPACE_MPN_RE = re.compile(r"^[A-Z0-9]{3,}\s+-[A-Z0-9\-]{2,}$", re.IGNORECASE)
    _OSC_MPN_RE = re.compile(r"^[A-Z0-9][A-Z0-9\._\-\/\+]{7,}$", re.IGNORECASE)

    # Combined-evidence indicators for custom bare PCBs & aircraft/mechanical drawings
    # Note: strictly excludes "PCB MOUNT", "PCB PIN", "PCB HEADER", "SOCKET STRIP ... PCB".
    _BARE_PCB_DESC_RE = re.compile(
        r"\b(?:"
        r"FR4\s*PCB(?:\s+BLANK)?|"
        r"MULTILAYER\s+FR4|"
        r"FLEXI\s+RIGID\s+GLASS\s+EPOXY|"
        r"GLASS\s+EPOXY\s+MULTILAYER|"
        r"BOARD\s+PRINTED\s+TOOLED|"
        r"MOTHER\s+BOARD\s+PCB|"
        r"PRINTED\s+CIRCUIT\s+BOARD"
        r")\b",
        re.IGNORECASE,
    )
    _CUSTOM_PCB_VENDOR_RE = re.compile(
        r"\b(?:MICROPACK|ELTEK\s+LEDING\s+PCB|TECHCI\s+RHONES\s+ALPES|ELVIA\s+PRINTED\s+CIRCUIT\s+BOARDS)\b",
        re.IGNORECASE,
    )
    # Word-bounded customer facility identifiers (never matches HALO ELECTRONICS)
    _AIRCRAFT_FACILITY_RE = re.compile(
        r"\b(?:HALHYDERABAD|HAL\s+HYDERABAD|AIRCRAFT\s+DIVISION\s*,?\s*NASIK)\b",
        re.IGNORECASE,
    )
    _CUSTOM_MECH_VENDOR_RE = re.compile(
        r"\b(?:SUPRAERO|BOUE\s+MOULES\s+ET\s+PLASTURGIE|JOINT-FR|SAFRAN\s+ELECTRONICS|ALTO\s+FLEX)\b",
        re.IGNORECASE,
    )
    _CUSTOM_MECH_DESC_RE = re.compile(
        r"\b(?:SEAL\s+(?:RING|COVER|HYPERFREQUENCE)|P-CLAMP|LOOM\s+CLAMP|TERMINAL\s+PIN|BASEMENT\s+FOR\s+WHEEL|MAST\s+HOLDER\s+CABLE)\b",
        re.IGNORECASE,
    )

    # Non-MPN prose words that disqualify descriptive strings from MPN classification
    _PROSE_WORDS = ("MOTHER", "BOARD", "CABLE", "BLOCK", "PER ", "PPM", "TO ")

    # Unverified MPN clue extractor patterns & false-positive filters (Phase 5B)
    _OCR_PREFIX_MPN_RE = re.compile(
        r"\b("
        r"(?:LM|SN|SNJ|CD|AD|ADG|ADS|ADSP|TL|DS|MAX|LT|LTC|OPA|INA|TPS|LMZ|LP|XC|AT|STM|PIC|CY|IDT|HCPL|TMS|DM|MC)"
        r"\s+\d[A-Z0-9\-\/\.]{1,}"
        r"|(?:JAN|JANTX|JANTXV|JANS)\s+[12]N\d[A-Z0-9\-\/\.]{1,}"
        r")\b",
        re.IGNORECASE,
    )
    _SEMI_MPN_CLUE_RE = re.compile(
        r"\b("
        r"(?:JAN|JANTX|JANTXV|JANS)\s*(?:1N|2N)[0-9][A-Z0-9\-\/\.]{1,}"
        r"|(?:LM|SN|SNJ|CD|AD|ADG|ADS|ADSP|TL|DS|MAX|LT|LTC|OPA|INA|TPS|LMZ|LP|XC|AT|STM|PIC|CY|IDT|HCPL|TMS|DM|MC)"
        r"[0-9][A-Z0-9\-\/\.]{2,}"
        r"|(?:1N|2N|BAV|BAT|BAS|MMBT|2SD|2SC)[0-9][A-Z0-9\-\/\.]{1,}"
        r")\b",
        re.IGNORECASE,
    )
    _SEMI_FAMILY_WITHOUT_PREFIX_RE = re.compile(r"\b(320C\d{2,3}[A-Z0-9\-]*)\b", re.IGNORECASE)
    _PAREN_TOKEN_RE = re.compile(r"\(([^()]{2,40})\)")
    _PAREN_PARTIAL_DIGIT_PREFIX_RE = re.compile(r"^\d{3,5}[A-Z]{2,4}(?:-[A-Z0-9]{1,5})?$", re.IGNORECASE)
    _CONNECTOR_SERIES_CLUE_RE = re.compile(r"\b(HE\d{2})\b", re.IGNORECASE)

    # Strict technical specification, package, dimension, MIL header & drawing false-positive filters
    _ELECTRICAL_UNIT_RE = re.compile(
        r"^(?:"
        r"\d+(?:[.,]\d+)?(?:OHM|OHMS|KOHM|MOHM|UH|MH|NH|PF|NF|UF|MF|V|KV|MV|A|MA|UA|KA|W|MW|KW|HZ|KHZ|MHZ|GHZ|NS|US|MS|PPM|PER|PCT|PERCENT|KSPS|MSPS|KBPS|MBPS|DB|VA)"
        r"|\d+[RKME]\d{1,3}"
        r"|\d{1,4}[RE]"
        r")$",
        re.IGNORECASE,
    )
    _PACKAGE_OR_PIN_RE = re.compile(
        r"^(?:"
        r"(?:DIP|PDIP|CDIP|SO|SOIC|SOP|SSOP|TSSOP|MSOP|QSOP|VSOP|SOJ|PLCC|QFP|LQFP|TQFP|PQFP|QFN|DFN|BGA|FBGA|LFBGA|SOT|SOD|TO|DO|SMA|SMB|SMC|SOD|SMD)-?\d{1,4}[A-Z]?"
        r"|R(?:0402|0603|0805|1206|1210|2512)|C(?:0402|0603|0805|1206|1210)"
        r"|\d+(?:-?BIT|BIT|BITS|LEAD|LEADS|PIN|PINS|CONT|CH|CHANNEL|LAYER|SLOPE|SLOPES)"
        r")$",
        re.IGNORECASE,
    )
    _DIMENSION_OR_MEMORY_RE = re.compile(
        r"^(?:\d+(?:K|M|G)?X\d+|\d+(?:[.,]\d+)?X\d+(?:[.,]\d+)?(?:X\d+(?:[.,]\d+)?)?|\d+(?:[.,]\d+)?V-\d+.*|[-+±]\d+[-+/]\d+.*)$",
        re.IGNORECASE,
    )
    _STOPWORD_TECH_TOKENS = frozenset({
        "1553B", "QUAD1553B", "429", "ARINC429", "RS232", "RS422", "RS485", "SO8", "SO14", "SO16",
        "SOIC8", "DIP16", "TO39", "TO220", "TO-5", "1206", "0805", "0603", "1210", "0402", "SOD68",
        "SOT23", "QFP100", "BGA256", "PLCC44", "64KX8", "200NS", "220UH", "3300PF", "3K01", "12V",
        "BS-A3", "20A8", "95N/50HAC", "8-LAYER", "REV-A", "REV-B", "DWG", "PCB", "BSI",
    })
    _MECH_OR_DRAWING_DESC_RE = re.compile(
        r"\b(?:PRINTED\s+BOARD|BOARD\s+PRINTED|DWG|DRAWING|REV\s*[A-Z0-9]|STAINLESS\s+STEEL|INSULATOR|WASHER|LABEL\s+VYNIL|RING\s+BS)\b",
        re.IGNORECASE,
    )

    @classmethod
    def assess_custom_component(
        cls,
        raw_pn: Optional[str],
        description: Optional[str] = None,
        manufacturer: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Identify custom PCB fabrication items and customer-specific aircraft/mechanical
        drawings using COMBINED PN + description + manufacturer evidence.
        Never uses broad single-keyword or broad prefix/suffix rules that would block
        MIL/industrial COTS MPNs or PCB-mount connectors.
        """
        pn = re.sub(r"\s+", " ", str(raw_pn or "")).strip()
        desc = re.sub(r"\s+", " ", str(description or "")).strip()
        mfr = re.sub(r"\s+", " ", str(manufacturer or "")).strip()
        if not pn:
            return False, None

        # 1. Combined SML custom bare PCB drawing identifier + PCB/substrate/fabricator context
        if cls._CUSTOM_SML_PCB_RE.match(pn) and (
            cls._BARE_PCB_DESC_RE.search(desc)
            or cls._CUSTOM_PCB_VENDOR_RE.search(mfr)
            or ("GLASS EPOXY" in desc.upper())
            or not desc
        ):
            return True, "Custom multi-layer/flexi-rigid PCB drawing identifier requires Gerber/fab documentation"

        # 2. Numeric/text bare-board PCB coupled with bare PCB description or PCB fab manufacturer
        if cls._BARE_PCB_DESC_RE.search(desc) and (
            cls._CUSTOM_PCB_VENDOR_RE.search(mfr)
            or cls.IPN_PATTERN.match(pn)
            or "TOOLED" in desc.upper()
            or "MOTHER BOARD" in desc.upper()
        ):
            return True, "Custom bare/tooled PCB requires internal PCB artwork/documentation"

        # 3. Customer aircraft/defense division mechanical/hardware drawings (HAL Hyderabad / Nasik)
        if cls._AIRCRAFT_FACILITY_RE.search(mfr) and (
            cls._CUSTOM_MECH_DESC_RE.search(desc)
            or cls.IPN_PATTERN.match(pn)
            or cls.IPN_REV_SUFFIX_PATTERN.match(pn)
            or bool(re.match(r"^[0-9]{4,}[A-Z]?-[A-Z0-9]{1,2}$", pn, re.IGNORECASE))
        ):
            return True, "Customer aircraft/defense division drawing number requires engineering documentation"

        # 4. Internal numeric/revision ERP IDs paired with custom mechanical/mold/seal vendors & descriptions
        if (
            cls.IPN_PATTERN.match(pn)
            or cls.IPN_REV_SUFFIX_PATTERN.match(pn)
        ) and cls._CUSTOM_MECH_VENDOR_RE.search(mfr) and cls._CUSTOM_MECH_DESC_RE.search(desc):
            return True, "Custom mechanical/seal/mold drawing requires vendor print or company cross-reference"

        return False, None

    @classmethod
    def normalize_mpn_token(cls, raw_pn: Optional[str]) -> str:
        """Clean benign spacing artifacts inside recognized formatted MPNs without inventing characters."""
        if not raw_pn:
            return ""
        pn = re.sub(r"\s+", " ", str(raw_pn)).strip()
        if cls._HYPHEN_SPACE_MPN_RE.match(pn):
            return re.sub(r"\s+-", "-", pn)
        if cls._PREFIX_SPACE_MPN_RE.match(pn):
            return re.sub(r"\s+", "", pn)
        if cls._MIL_SPACE_MPN_RE.match(pn):
            return re.sub(r"\s+", "", pn)
        return pn

    @classmethod
    def _is_false_positive_clue_token(cls, token: str) -> bool:
        t = (token or "").strip().upper()
        if not t or len(t) < 4:
            return True
        if not (any(c.isalpha() for c in t) and any(c.isdigit() for c in t)):
            return True
        if t in cls._STOPWORD_TECH_TOKENS:
            return True
        if cls._ELECTRICAL_UNIT_RE.match(t):
            return True
        if cls._PACKAGE_OR_PIN_RE.match(t):
            return True
        if cls._DIMENSION_OR_MEMORY_RE.match(t):
            return True
        if re.match(r"^(?:MIL-(?:STD|PRF|DTL|SPEC)-\d+|REV[-_]?[A-Z0-9]+|VER[-_]?[A-Z0-9]+|DC\d{4}|DWG[-_A-Z0-9]*)$", t, re.IGNORECASE):
            return True
        return False

    @classmethod
    def _classify_semi_clue(cls, norm_token: str) -> Tuple[str, str, bool]:
        """Classify a semiconductor clue conservatively without ever treating clues as verified."""
        t = norm_token.upper()
        # Explicit full-looking suffix / MIL grade / hyphenated ordering codes
        if "-" in t or "/" in t:
            return (
                "FULL_MPN_CANDIDATE",
                f"Embedded semiconductor identifier '{norm_token}' includes grade/package or MIL qualification suffix (unverified; requires OEM/IPN confirmation).",
                False,
            )
        if re.match(r"^(?:JAN|JANTX|JANTXV|JANS)?(?:1N|2N)\d+[A-Z]{1,4}$", t) or re.match(
            r"^(?:AD|ADG|ADS|ADSP|OPA|INA|TPS|LTC|MAX|CY|LM|TL)\d{3,5}[A-Z]{1,4}$", t
        ):
            # e.g. AD7228U has grade letter 'U' after digits — looks complete/near-complete but needs package/grade verification
            return (
                "FULL_MPN_CANDIDATE",
                f"Embedded semiconductor candidate '{norm_token}' includes grade/device suffix (unverified; verify exact package & ordering code against company documentation).",
                True,
            )
        if t.startswith("HCPL"):
            return (
                "PARTIAL_MPN_CLUE",
                f"Embedded optocoupler root identifier '{norm_token}' (ordering hyphen/packaging suffix and acquisition alias check required).",
                True,
            )
        # Bare prefix + digits without suffix (e.g. LM2901) -> product family clue
        return (
            "PRODUCT_FAMILY_CLUE",
            f"Embedded base device family '{norm_token}' omits package, temperature grade, and ordering suffix.",
            True,
        )

    @classmethod
    def extract_mpn_clue_details(
        cls,
        description: Optional[str],
        *,
        manufacturer: Optional[str] = None,
        part_number: Optional[str] = None,
    ) -> DescriptionClueResult:
        """
        Deterministically extract conservative MPN clues from BOM descriptions while rejecting
        electrical specs, packages, dimensions, MIL standard headers, and custom drawing IDs.
        Extracted clues are ALWAYS unverified and never alter resolution_status automatically.
        """
        if not description or not str(description).strip():
            return DescriptionClueResult(clue_classification="NO_RELIABLE_CLUE")

        desc_str = re.sub(r"\s+", " ", str(description)).strip()
        is_custom, _ = cls.assess_custom_component(part_number, description=desc_str, manufacturer=manufacturer)

        # Collect rejected technical / spec / package / drawing tokens (exclude plain English words)
        rejected: List[str] = []
        for tok in re.findall(r"[A-Z0-9][A-Z0-9\-\/\.\+\,]{2,}", desc_str.upper()):
            if (any(c.isdigit() for c in tok) or tok in cls._STOPWORD_TECH_TOKENS) and cls._is_false_positive_clue_token(tok):
                if tok not in rejected:
                    rejected.append(tok)

        if is_custom or cls._MECH_OR_DRAWING_DESC_RE.search(desc_str):
            return DescriptionClueResult(
                clue_classification="NO_RELIABLE_CLUE",
                extraction_reason="Description represents custom PCB/mechanical/drawing specification rather than a commercial COTS MPN.",
                rejected_tokens=rejected,
            )

        # 1. Exact/suffixed/family recognized semiconductor prefixes (normal match before OCR-spaced fallback)
        semi_m = cls._SEMI_MPN_CLUE_RE.search(desc_str)
        if semi_m:
            raw_tok = semi_m.group(1).strip()
            norm_tok = re.sub(r"\s+", "", raw_tok).upper()
            if not cls._is_false_positive_clue_token(norm_tok):
                c_cls, reason, needs_suf = cls._classify_semi_clue(norm_tok)
                return DescriptionClueResult(
                    raw_clue=raw_tok,
                    normalized_clue=norm_tok,
                    clue_classification=c_cls,
                    extraction_reason=reason,
                    requires_suffix_or_grade_verification=needs_suf,
                    rejected_tokens=rejected,
                )

        # 2. OCR-whitespace separated recognized semiconductor prefixes (e.g. "LM 2901", "HCPL 0211", "JAN 1N4148UR-1")
        ocr_m = cls._OCR_PREFIX_MPN_RE.search(desc_str)
        if ocr_m:
            raw_tok = ocr_m.group(1).strip()
            norm_tok = re.sub(r"\s+", "", raw_tok).upper()
            if not cls._is_false_positive_clue_token(norm_tok):
                c_cls, reason, needs_suf = cls._classify_semi_clue(norm_tok)
                return DescriptionClueResult(
                    raw_clue=raw_tok,
                    normalized_clue=norm_tok,
                    clue_classification=c_cls,
                    extraction_reason=f"OCR whitespace normalized '{raw_tok}' -> '{norm_tok}'. {reason}",
                    requires_suffix_or_grade_verification=needs_suf,
                    rejected_tokens=rejected,
                )

        # 3. Embedded DSP / prefixless semiconductor family root (e.g. "320C31" -> TMS320C31 family)
        fam_m = cls._SEMI_FAMILY_WITHOUT_PREFIX_RE.search(desc_str)
        if fam_m:
            raw_tok = fam_m.group(1).strip()
            norm_tok = raw_tok.upper()
            return DescriptionClueResult(
                raw_clue=raw_tok,
                normalized_clue=norm_tok,
                clue_classification="PRODUCT_FAMILY_CLUE",
                extraction_reason="Embedded DSP family root (e.g. TMS320Cxx without OEM prefix or package suffix; never auto-expanded).",
                requires_suffix_or_grade_verification=True,
                rejected_tokens=rejected,
            )

        # 4. Parenthesized partial manufacturer codes (e.g. "(664TD-UNI)", "(845SQ)")
        for pm in cls._PAREN_TOKEN_RE.finditer(desc_str):
            inner = pm.group(1).strip()
            if not cls._is_false_positive_clue_token(inner) and cls._PAREN_PARTIAL_DIGIT_PREFIX_RE.match(inner):
                norm_tok = inner.upper()
                return DescriptionClueResult(
                    raw_clue=inner,
                    normalized_clue=norm_tok,
                    clue_classification="PARTIAL_MPN_CLUE",
                    extraction_reason="Parenthesized partial manufacturer device/grade identifier (omits OEM prefix; requires company documentation or OEM lookup).",
                    requires_suffix_or_grade_verification=True,
                    rejected_tokens=rejected,
                )

        # 5. Ambiguous connector series / standard clues (e.g. "HE10" on 3M connector lock/clip)
        conn_m = cls._CONNECTOR_SERIES_CLUE_RE.search(desc_str)
        if conn_m:
            raw_tok = conn_m.group(1).strip()
            norm_tok = raw_tok.upper()
            return DescriptionClueResult(
                raw_clue=raw_tok,
                normalized_clue=norm_tok,
                clue_classification="AMBIGUOUS_CLUE",
                extraction_reason="Connector series/standard code only (e.g. HE10); insufficient without contact count, locking style, and OEM drawing.",
                requires_suffix_or_grade_verification=True,
                rejected_tokens=rejected,
            )

        return DescriptionClueResult(clue_classification="NO_RELIABLE_CLUE", rejected_tokens=rejected)

    @classmethod
    def extract_mpn_clue(
        cls,
        description: Optional[str],
        *,
        manufacturer: Optional[str] = None,
        part_number: Optional[str] = None,
    ) -> Optional[str]:
        """Extract an unverified normalized MPN clue from description text for human review only (never auto-approved)."""
        res = cls.extract_mpn_clue_details(description, manufacturer=manufacturer, part_number=part_number)
        return res.normalized_clue

    @classmethod
    def classify(
        cls,
        raw_pn: Optional[str],
        description: Optional[str] = None,
        manufacturer: Optional[str] = None,
    ) -> str:
        """Classifies a part number string into MPN, IPN, CUSTOM, AMBIGUOUS, or MISSING."""
        if not raw_pn or not str(raw_pn).strip():
            return "MISSING"

        pn = re.sub(r"\s+", " ", str(raw_pn)).strip()

        if (
            cls.IPN_PATTERN.match(pn)
            or cls.IPN_DASHED_442_PATTERN.match(pn)
            or cls.IPN_REV_SUFFIX_PATTERN.match(pn)
            or cls.IPN_12NC_PATTERN.match(pn)
        ):
            return "IPN"

        is_custom, _ = cls.assess_custom_component(pn, description=description, manufacturer=manufacturer)
        if is_custom:
            # Keep genuine non-MPN prose descriptions ("G3INS MOTHER BOARD") as AMBIGUOUS while reclassifying
            # regex-matched custom drawings/PCBs ("SML-1084-*", "5148A-10", "723944-B") from MPN -> CUSTOM.
            if cls.MPN_PATTERN.match(pn):
                return "CUSTOM"

        if cls.MPN_PATTERN.match(pn):
            return "MPN"

        if cls._MIL_SPACE_MPN_RE.match(pn) or cls._PREFIX_SPACE_MPN_RE.match(pn) or cls._HYPHEN_SPACE_MPN_RE.match(pn):
            return "MPN"

        up = pn.upper()
        if not any(w in up for w in cls._PROSE_WORDS) and cls._OSC_MPN_RE.match(pn) and ("_" in pn or "+" in pn):
            return "MPN"

        return "AMBIGUOUS"
