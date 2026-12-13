from dataclasses import dataclass
import re
from typing import Dict, Optional, Tuple


@dataclass
class ManufacturerMapping:
    raw_name: str
    canonical_name: str
    mapping_status: str  # CONFIRMED_ALIAS, POSSIBLE_ALIAS, DISTINCT, UNKNOWN
    confidence: float
    reason: str


# Trailing country / truncated country tags commonly appended in ERP BOM exports
_TRAILING_COUNTRY_RE = re.compile(
    r"\s*\("
    r"(?:"
    r"UNITED STATES|UNITED KINGDOM|FRANCE|INDIA|JAPAN|GERMANY|SWITZERLAND|"
    r"NETHERLANDS|ITALY|SWEDEN|TAIWAN,\s*REPUBLIC OF CHINA|CHINA|KOREA(?:\s*,\s*REPUBLIC OF)?|CANADA|"
    r"SINGAPORE|MALAYSIA|MEXICO|NORWAY|IRELAND|ISRAEL|FINLAND|PORTUGAL|NEW\s+ZEALAND|"
    r"BELGIUM|SPAIN|AUSTRIA|DENMARK|BRAZIL|HONG\s+KONG|UNITED(?:\s+STATES?)?|"
    r")?"
    r"\)?\s*$",
    re.IGNORECASE,
)

# Trailing comma geographic/country fragments attached during parsing (e.g. ", USA", ", UAS", ", FRANCE")
_TRAILING_COMMA_LOC_RE = re.compile(
    r",\s*(?:USA|U\.S\.A\.?|UAS|FRANCE|UK|U\.K\.|INDIA|GERMANY|JAPAN)\s*$",
    re.IGNORECASE,
)


def _m(raw: str, canonical: str, status: str, conf: float, reason: str) -> ManufacturerMapping:
    return ManufacturerMapping(raw, canonical, status, conf, reason)


class ManufacturerCanonicalizer:
    """
    Canonicalizes ERP/BOM manufacturer strings to clean OEM names, stripping
    trailing country annotations and mapping confirmed same-entity/division aliases
    while keeping corporate acquisitions separate for verified review.
    """

    KNOWN_ALIASES = {
        "on semiconductor (motorola)": _m(
            "ON Semiconductor (Motorola)",
            "ON Semiconductor / onsemi",
            "CONFIRMED_ALIAS",
            1.0,
            "Historical acquisition/rebranding",
        ),
        "on semiconductor": _m(
            "ON Semiconductor",
            "ON Semiconductor / onsemi",
            "CONFIRMED_ALIAS",
            1.0,
            "Canonical ON Semiconductor / onsemi",
        ),
        "onsemi": _m(
            "onsemi",
            "ON Semiconductor / onsemi",
            "CONFIRMED_ALIAS",
            1.0,
            "Canonical onsemi",
        ),
        "fairchild semiconductor corp-usa": _m(
            "FAIRCHILD SEMICONDUCTOR CORP-USA",
            "ON Semiconductor / onsemi",
            "CONFIRMED_ALIAS",
            0.95,
            "Fairchild Semiconductor acquired by ON Semiconductor",
        ),
        "motorola semiconductors": _m(
            "MOTOROLA SEMICONDUCTORS",
            "ON Semiconductor / onsemi",
            "CONFIRMED_ALIAS",
            0.95,
            "Motorola Semiconductor spun off as ON Semiconductor",
        ),
        "texas instruments (nsc)": _m(
            "TEXAS INSTRUMENTS (NSC)",
            "Texas Instruments",
            "CONFIRMED_ALIAS",
            1.0,
            "National Semiconductor acquired by TI",
        ),
        "national semiconductor (ti)": _m(
            "NATIONAL SEMICONDUCTOR (TI)",
            "Texas Instruments",
            "CONFIRMED_ALIAS",
            1.0,
            "National Semiconductor acquired by TI",
        ),
        "texas instruments": _m(
            "Texas Instruments",
            "Texas Instruments",
            "CONFIRMED_ALIAS",
            1.0,
            "Canonical Texas Instruments",
        ),
        "texas instruments incorporated": _m(
            "Texas Instruments Incorporated",
            "Texas Instruments",
            "CONFIRMED_ALIAS",
            1.0,
            "Canonical Texas Instruments",
        ),
        "ti": _m("TI", "Texas Instruments", "CONFIRMED_ALIAS", 1.0, "Standard abbreviation for Texas Instruments"),
        "ferrenti semicoductor(zetex)": _m(
            "FERRENTI SEMICODUCTOR(ZETEX)",
            "Zetex / Diodes Inc.",
            "POSSIBLE_ALIAS",
            0.7,
            "Complex acquisition chain, requires review",
        ),
        "draloric (vishay)": _m(
            "DRALORIC (VISHAY)",
            "Vishay",
            "CONFIRMED_ALIAS",
            1.0,
            "Subsidiary clearly identified",
        ),
        "dale -(vishay)": _m("DALE -(VISHAY)", "Vishay", "CONFIRMED_ALIAS", 1.0, "Vishay Dale division"),
        "dale ele.techno-vishay-ohmtek": _m(
            "DALE ELE.TECHNO-VISHAY-OHMTEK", "Vishay", "CONFIRMED_ALIAS", 0.95, "Vishay Dale / Ohmtek division"
        ),
        "vitramon (vishay)": _m("VITRAMON (VISHAY)", "Vishay", "CONFIRMED_ALIAS", 1.0, "Vishay Vitramon division"),
        "sprague (vishay)": _m("Sprague (VISHAY)", "Vishay", "CONFIRMED_ALIAS", 1.0, "Vishay Sprague division"),
        "sprague-vishay sprague": _m(
            "SPRAGUE-VISHAY SPRAGUE", "Vishay", "CONFIRMED_ALIAS", 1.0, "Vishay Sprague spelling variant"
        ),
        "vishay thin filam inc": _m(
            "VISHAY THIN FILAM INC", "Vishay", "CONFIRMED_ALIAS", 0.98, "Vishay Thin Film BOM spelling variant"
        ),
        "vishay semiconductors": _m("VISHAY SEMICONDUCTORS", "Vishay", "CONFIRMED_ALIAS", 1.0, "Vishay division"),
        "vishay electronic": _m("VISHAY ELECTRONIC", "Vishay", "CONFIRMED_ALIAS", 1.0, "Vishay division"),
        "vishay intertechnology": _m("Vishay Intertechnology", "Vishay", "CONFIRMED_ALIAS", 1.0, "Canonical Vishay"),
        "vishay": _m("Vishay", "Vishay", "CONFIRMED_ALIAS", 1.0, "Canonical Vishay"),
        "vishay precision group (vpg)": _m(
            "Vishay Precision Group (VPG)", "Vishay Precision Group", "CONFIRMED_ALIAS", 0.95, "VPG spin-off"
        ),
        "analog devices, usa": _m("ANALOG DEVICES, USA", "Analog Devices", "CONFIRMED_ALIAS", 1.0, "Regional suffix stripped"),
        "analog devices": _m("ANALOG DEVICES", "Analog Devices", "CONFIRMED_ALIAS", 1.0, "Canonical Analog Devices"),
        "analog devices inc.": _m("Analog Devices Inc.", "Analog Devices", "CONFIRMED_ALIAS", 1.0, "Canonical Analog Devices"),
        "maxim": _m("MAXIM", "Maxim Integrated", "CONFIRMED_ALIAS", 0.95, "Maxim Integrated"),
        "maxim integrated": _m("Maxim Integrated", "Maxim Integrated", "CONFIRMED_ALIAS", 1.0, "Canonical Maxim Integrated"),
        "maxim integrated products": _m(
            "Maxim Integrated Products", "Maxim Integrated", "CONFIRMED_ALIAS", 1.0, "Canonical Maxim Integrated"
        ),
        "analog devices inc./maxim integrated": _m(
            "Analog Devices Inc./Maxim Integrated",
            "Maxim Integrated",
            "CONFIRMED_ALIAS",
            0.98,
            "Co-branded DigiKey Maxim Integrated product line (distinct from ADI-only products)",
        ),
        "analog devices/maxim integrated": _m(
            "Analog Devices/Maxim Integrated",
            "Maxim Integrated",
            "CONFIRMED_ALIAS",
            0.98,
            "Co-branded Maxim Integrated product line",
        ),
        "renesas ( formally idt)": _m("Renesas ( Formally IDT)", "Renesas", "CONFIRMED_ALIAS", 1.0, "IDT acquired by Renesas"),
        "renesas": _m("Renesas", "Renesas", "CONFIRMED_ALIAS", 1.0, "Canonical Renesas Electronics"),
        "renesas electronics": _m("Renesas Electronics", "Renesas", "CONFIRMED_ALIAS", 1.0, "Canonical Renesas Electronics"),
        "renesas electronics corporation": _m(
            "Renesas Electronics Corporation", "Renesas", "CONFIRMED_ALIAS", 1.0, "Canonical Renesas Electronics"
        ),
        "idt ( integrated device technology)": _m(
            "IDT ( INTEGRATED DEVICE TECHNOLOGY)", "Renesas", "CONFIRMED_ALIAS", 1.0, "IDT acquired by Renesas"
        ),
        "kemet electronic cooperation": _m("KEMET Electronic Cooperation", "KEMET", "CONFIRMED_ALIAS", 1.0, "BOM spelling variant"),
        "avx corporation": _m("AVX CORPORATION", "KYOCERA AVX", "CONFIRMED_ALIAS", 1.0, "AVX rebranded KYOCERA AVX"),
        "kyocera avx": _m("KYOCERA AVX", "KYOCERA AVX", "CONFIRMED_ALIAS", 1.0, "Canonical KYOCERA AVX"),
        "gujrat poly avx": _m(
            "GUJRAT POLY AVX", "Gujarat Poly-Electronics", "CONFIRMED_ALIAS", 0.95, "Same Indian capacitor entity (Gujarat Poly-AVX)"
        ),
        "gujrat poly-electronics ltd": _m(
            "Gujrat Poly-Electronics Ltd", "Gujarat Poly-Electronics", "CONFIRMED_ALIAS", 0.95, "Same Indian capacitor entity"
        ),
        "murata manufacturing co ltd": _m(
            "MURATA Manufacturing Co Ltd", "Murata Electronics", "CONFIRMED_ALIAS", 1.0, "Canonical Murata name"
        ),
        "murata": _m("Murata", "Murata Electronics", "CONFIRMED_ALIAS", 1.0, "Canonical Murata Electronics"),
        "murata electronics": _m("Murata Electronics", "Murata Electronics", "CONFIRMED_ALIAS", 1.0, "Canonical Murata Electronics"),
        "nexperia": _m("Nexperia", "Nexperia", "CONFIRMED_ALIAS", 1.0, "Canonical Nexperia"),
        "nxp semiconductor": _m("NXP SEMICONDUCTOR", "NXP Semiconductors", "CONFIRMED_ALIAS", 1.0, "Canonical NXP"),
        "nxp semiconductors": _m("NXP Semiconductors", "NXP Semiconductors", "CONFIRMED_ALIAS", 1.0, "Canonical NXP"),
        "philiphs semiconductor": _m(
            "PHILIPHS SEMICONDUCTOR",
            "NXP Semiconductors",
            "POSSIBLE_ALIAS",
            0.75,
            "Legacy Philips Semiconductors (spun off to NXP); review recommended",
        ),
        "microchip technology": _m("MICROCHIP TECHNOLOGY", "Microchip Technology", "CONFIRMED_ALIAS", 1.0, "Canonical Microchip"),
        "microchip": _m("Microchip", "Microchip Technology", "CONFIRMED_ALIAS", 1.0, "Canonical Microchip Technology"),
        "st. micro electronics": _m("ST. MICRO ELECTRONICS", "STMicroelectronics", "CONFIRMED_ALIAS", 1.0, "BOM spelling variant"),
        "st. micro": _m("ST. MICRO", "STMicroelectronics", "CONFIRMED_ALIAS", 1.0, "BOM spelling variant"),
        "st micro": _m("ST MICRO", "STMicroelectronics", "CONFIRMED_ALIAS", 1.0, "BOM spelling variant"),
        "stmicroelectronics": _m("STMICROELECTRONICS", "STMicroelectronics", "CONFIRMED_ALIAS", 1.0, "Canonical STMicroelectronics"),
        "amp incorporated": _m("AMP INCORPORATED", "TE Connectivity", "CONFIRMED_ALIAS", 1.0, "AMP rebranded TE Connectivity"),
        "tyco electronics": _m("TYCO ELECTRONICS", "TE Connectivity", "CONFIRMED_ALIAS", 1.0, "Tyco Electronics -> TE Connectivity"),
        "tyco": _m("TYCO", "TE Connectivity", "CONFIRMED_ALIAS", 0.95, "Truncated Tyco Electronics -> TE Connectivity"),
        "te connectivity": _m("TE CONNECTIVITY", "TE Connectivity", "CONFIRMED_ALIAS", 1.0, "Canonical TE Connectivity"),
        "te connectivity passive product": _m(
            "TE Connectivity Passive Product", "TE Connectivity", "CONFIRMED_ALIAS", 1.0, "TE Connectivity Passive division"
        ),
        "te connectivity aerospace, defense and marine": _m(
            "TE Connectivity Aerospace, Defense and Marine",
            "TE Connectivity",
            "CONFIRMED_ALIAS",
            1.0,
            "TE Connectivity Aerospace division",
        ),
        "te connectivity raychem circuit protection": _m(
            "TE Connectivity Raychem Circuit Protection",
            "TE Connectivity",
            "CONFIRMED_ALIAS",
            1.0,
            "TE Connectivity Raychem division",
        ),
        "3m": _m("3M", "3M", "CONFIRMED_ALIAS", 1.0, "Canonical 3M"),
        "3m, usa": _m("3M, USA", "3M", "CONFIRMED_ALIAS", 1.0, "Canonical 3M"),
        "trois m": _m("TROIS M", "3M", "CONFIRMED_ALIAS", 0.95, "French division name for 3M"),
        "cypress": _m("CYPRESS", "Cypress Semiconductor", "CONFIRMED_ALIAS", 0.95, "Cypress Semiconductor"),
        "molex inc intl div": _m("MOLEX INC INTL DIV", "Molex", "CONFIRMED_ALIAS", 1.0, "Canonical Molex"),
        "cts corporation": _m("CTS Corporation", "CTS Corporation", "CONFIRMED_ALIAS", 1.0, "Canonical CTS Corporation"),
        "cts electronic components": _m(
            "CTS Electronic Components", "CTS Corporation", "CONFIRMED_ALIAS", 1.0, "CTS Corporation division"
        ),
        "cts corporation ( formarly tusonix)": _m(
            "CTS Corporation ( Formarly Tusonix)", "CTS Corporation", "CONFIRMED_ALIAS", 1.0, "Tusonix acquired by CTS"
        ),
        "cts corporation (formarly tusonix)": _m(
            "CTS Corporation (Formarly Tusonix)", "CTS Corporation", "CONFIRMED_ALIAS", 1.0, "Tusonix acquired by CTS"
        ),
        "cts corporation (formerly tusonix)": _m(
            "CTS Corporation (Formerly Tusonix)", "CTS Corporation", "CONFIRMED_ALIAS", 1.0, "Tusonix acquired by CTS"
        ),
        "tdk": _m("TDK", "TDK Corporation", "CONFIRMED_ALIAS", 1.0, "Canonical TDK Corporation"),
        "tdk corporation": _m("TDK Corporation", "TDK Corporation", "CONFIRMED_ALIAS", 1.0, "Canonical TDK Corporation"),
        "tdk corporation amerika": _m(
            "TDK CORPORATION AMERIKA", "TDK Corporation", "CONFIRMED_ALIAS", 1.0, "TDK Americas regional entity"
        ),
        "koa (supplied by speer electronics inc.)": _m(
            "KOA (SUPPLIED BY SPEER ELECTRONICS INC.)", "KOA Speer Electronics", "CONFIRMED_ALIAS", 1.0, "Canonical KOA Speer"
        ),
        "koa (supplied by speer electronics": _m(
            "KOA (SUPPLIED BY SPEER ELECTRONICS", "KOA Speer Electronics", "CONFIRMED_ALIAS", 1.0, "Truncated KOA Speer BOM entry"
        ),
        "koa speer electronics": _m(
            "KOA SPEER ELECTRONICS", "KOA Speer Electronics", "CONFIRMED_ALIAS", 1.0, "Canonical KOA Speer Electronics"
        ),
        "richco": _m("RICHCO", "RICHCO", "CONFIRMED_ALIAS", 1.0, "Canonical Richco across regional sites"),
        "continental convertor": _m(
            "CONTINENTAL CONVERTOR", "Continental Converters", "CONFIRMED_ALIAS", 0.95, "Spelling variant of Continental Converters"
        ),
        "continental converters corporation limited": _m(
            "CONTINENTAL CONVERTERS CORPORATION LIMITED",
            "Continental Converters",
            "CONFIRMED_ALIAS",
            0.95,
            "Full corporate name of Continental Converters",
        ),
        "ddc": _m("DDC", "DDC", "CONFIRMED_ALIAS", 1.0, "Data Device Corporation"),
        "ddc, uas": _m("DDC, UAS", "DDC", "CONFIRMED_ALIAS", 0.95, "DDC with normalized USA country typo"),
        "ddc, usa": _m("DDC, USA", "DDC", "CONFIRMED_ALIAS", 1.0, "Data Device Corporation"),
        "yageo corp": _m("YAGEO CORP", "YAGEO", "CONFIRMED_ALIAS", 1.0, "Canonical YAGEO"),
        "yageo": _m("YAGEO", "YAGEO", "CONFIRMED_ALIAS", 1.0, "Canonical YAGEO"),
        "rohm": _m("ROHM", "Rohm Semiconductor", "CONFIRMED_ALIAS", 1.0, "Canonical Rohm Semiconductor"),
        "rohm gmbh": _m("ROHM GMBH", "Rohm Semiconductor", "CONFIRMED_ALIAS", 0.95, "ROHM regional subsidiary"),
        "rohm semiconductor": _m("Rohm Semiconductor", "Rohm Semiconductor", "CONFIRMED_ALIAS", 1.0, "Canonical Rohm"),
        "harwin": _m("HARWIN", "Harwin", "CONFIRMED_ALIAS", 1.0, "Canonical Harwin"),
        "samtec": _m("SAMTEC", "Samtec", "CONFIRMED_ALIAS", 1.0, "Canonical Samtec"),
        "bourns": _m("BOURNS", "Bourns", "CONFIRMED_ALIAS", 1.0, "Canonical Bourns"),
        "infineon": _m("INFINEON", "Infineon Technologies", "CONFIRMED_ALIAS", 1.0, "Canonical Infineon"),
        "infineon technologies": _m(
            "Infineon Technologies", "Infineon Technologies", "CONFIRMED_ALIAS", 1.0, "Canonical Infineon"
        ),
    }

    # Explicit corporate acquisitions & historical brands that MUST NOT auto-match
    # without product-level evidence or verified PartNumberAlias approval.
    ACQUISITION_PARENT_MAP: Dict[str, Tuple[str, str]] = {
        "microsemi": ("Microchip Technology", "Microsemi acquired by Microchip Technology"),
        "microsemi corp": ("Microchip Technology", "Microsemi acquired by Microchip Technology"),
        "atmel": ("Microchip Technology", "Atmel acquired by Microchip Technology"),
        "atmel corporation. - u.s.a.": ("Microchip Technology", "Atmel acquired by Microchip Technology"),
        "micrel": ("Microchip Technology", "Micrel acquired by Microchip Technology"),
        "harris": ("Renesas", "Harris Semiconductor / Intersil legacy acquired by Renesas Electronics"),
        "harris (rca & ge semiconductor)": (
            "Renesas",
            "Harris (RCA & GE Semiconductor) / Intersil acquired by Renesas Electronics",
        ),
        "intersil": ("Renesas", "Intersil acquired by Renesas Electronics"),
        "maxim integrated": ("Analog Devices", "Maxim Integrated acquired by Analog Devices"),
        "linear technology corp.": ("Analog Devices", "Linear Technology acquired by Analog Devices"),
        "linear technology corp. (ltc)": ("Analog Devices", "Linear Technology acquired by Analog Devices"),
        "tusonix": ("CTS Corporation", "Tusonix acquired by CTS Corporation"),
        "epcos": ("TDK Corporation", "EPCOS acquired by TDK Corporation"),
        "burr-brown corp": ("Texas Instruments", "Burr-Brown acquired by Texas Instruments"),
        "international rectifer": ("Infineon Technologies", "International Rectifier acquired by Infineon"),
        "cypress semiconductor": ("Infineon Technologies", "Cypress Semiconductor acquired by Infineon"),
        "spansion": ("Infineon Technologies", "Spansion / Cypress acquired by Infineon"),
        "neohm": ("TE Connectivity", "Neohm acquired by Tyco / TE Connectivity"),
        "meggitt holsworthy (or tyco)": ("TE Connectivity", "Holsworthy acquired by TE Connectivity"),
        "deutsch- tyco (merger)": ("TE Connectivity", "Deutsch acquired by TE Connectivity"),
        "deutsch corp": ("TE Connectivity", "Deutsch acquired by TE Connectivity"),
        "raychem (tyco electronics)": ("TE Connectivity", "Raychem electronics division of TE Connectivity"),
        "philiphs semiconductor": ("NXP Semiconductors", "Legacy Philips Semiconductors spun off as NXP"),
        "roederstein (vishay)": ("Vishay", "Roederstein subsidiary of Vishay"),
        "siliconix (vishay)": ("Vishay", "Siliconix subsidiary of Vishay"),
        "sfernice": ("Vishay", "Sfernice subsidiary of Vishay"),
        "knowles (syfer)": ("Knowles Syfer", "Syfer Technology acquired by Knowles"),
        "syfer technology ltd": ("Knowles Syfer", "Syfer Technology acquired by Knowles"),
        "avago technologies": ("Broadcom", "Avago Technologies acquired Broadcom Corp. and renamed itself Broadcom Limited / Broadcom Inc."),
        "broadcom limited": ("Broadcom", "Broadcom Limited / Broadcom Inc. (formerly Avago Technologies)"),
        "broadcom inc.": ("Broadcom", "Broadcom Inc. / Broadcom Limited (formerly Avago Technologies)"),
        "broadcom inc": ("Broadcom", "Broadcom Inc. / Broadcom Limited (formerly Avago Technologies)"),
    }

    @classmethod
    def _clean_base_name(cls, parsed_name: str) -> str:
        collapsed = re.sub(r"\s+", " ", parsed_name).strip()
        # Strip stray malformed closing braces from legacy ERP exports (e.g. MOTOROLA SEMICONDUCTORS}(UNITED STATES))
        collapsed = collapsed.replace("}", "")
        cleaned = _TRAILING_COUNTRY_RE.sub("", collapsed).strip()
        if cleaned:
            loc_stripped = _TRAILING_COMMA_LOC_RE.sub("", cleaned).strip()
            if loc_stripped:
                cleaned = loc_stripped
        return cleaned.rstrip(", ").strip() if cleaned else collapsed

    @classmethod
    def canonicalize(cls, parsed_name: str) -> ManufacturerMapping:
        """Takes a single parsed manufacturer string and returns its canonical mapping info."""
        if not parsed_name or not str(parsed_name).strip():
            return ManufacturerMapping("", "", "UNKNOWN", 0.0, "Empty input")

        raw_clean = re.sub(r"\s+", " ", str(parsed_name)).strip()
        search_full = raw_clean.lower()
        if search_full in cls.KNOWN_ALIASES:
            m = cls.KNOWN_ALIASES[search_full]
            return ManufacturerMapping(raw_clean, m.canonical_name, m.mapping_status, m.confidence, m.reason)

        base_name = cls._clean_base_name(raw_clean)
        search_base = base_name.lower()
        if search_base in cls.KNOWN_ALIASES:
            m = cls.KNOWN_ALIASES[search_base]
            return ManufacturerMapping(raw_clean, m.canonical_name, m.mapping_status, m.confidence, m.reason)

        # Normalize country suffix cleanly for DISTINCT manufacturers too without guessing acquisitions
        return ManufacturerMapping(
            raw_name=raw_clean,
            canonical_name=base_name,
            mapping_status="DISTINCT",
            confidence=0.9,
            reason="Country suffix normalized" if base_name != raw_clean else "No known aliases, using raw string",
        )

    @classmethod
    def check_acquisition_relationship(cls, mfr_a: Optional[str], mfr_b: Optional[str]) -> Optional[str]:
        """
        Return a human-readable explanation if two distinct canonical manufacturers are connected
        by a historical acquisition/legacy chain (requiring verified alias/product evidence, NEVER auto-match).
        """
        if not mfr_a or not mfr_b:
            return None
        ca = cls.canonicalize(mfr_a).canonical_name.strip().lower()
        cb = cls.canonicalize(mfr_b).canonical_name.strip().lower()
        if not ca or not cb or ca == cb:
            return None

        ra = cls.canonicalize(mfr_a)
        rb = cls.canonicalize(mfr_b)
        info_a = cls.ACQUISITION_PARENT_MAP.get(ca) or cls.ACQUISITION_PARENT_MAP.get(cls._clean_base_name(mfr_a).lower())
        info_b = cls.ACQUISITION_PARENT_MAP.get(cb) or cls.ACQUISITION_PARENT_MAP.get(cls._clean_base_name(mfr_b).lower())

        parent_a = info_a[0].lower() if info_a else (ra.canonical_name.lower() if ra.mapping_status == "POSSIBLE_ALIAS" else ca)
        parent_b = info_b[0].lower() if info_b else (rb.canonical_name.lower() if rb.mapping_status == "POSSIBLE_ALIAS" else cb)

        if parent_a == cb or parent_b == ca or (info_a and info_b and parent_a == parent_b):
            reason = (info_a[1] if info_a else None) or (info_b[1] if info_b else None) or (
                f"Historical acquisition/legacy relationship between '{mfr_a}' and '{mfr_b}'"
            )
            return f"{reason}; requires verified alias or engineering review"
        return None
