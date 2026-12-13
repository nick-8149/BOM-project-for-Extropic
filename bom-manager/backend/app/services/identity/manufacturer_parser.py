import re
from typing import List, Tuple


# Tokens that frequently follow a comma inside a single manufacturer's name/location
# rather than separating distinct manufacturers (e.g. "ANALOG DEVICES, USA(UNITED STATES)",
# "S.S.D. POLYMERS, MACHILIPATNAM (A.P.)(INDIA)", "DDC, UAS(UNITED STATES)",
# "MICROPAC INDUSTRIES, INC. (OPTOELECTRONIC PRODUCTS)(UNITED STATES)").
_CONTINUATION_SEGMENT_RE = re.compile(
    r"^(?:"
    r"USA|U\.S\.A\.?|INDIA|FRANCE|UK|U\.K\.|GERMANY|JAPAN|SWITZERLAND|NETHERLANDS|ITALY|SWEDEN|"
    r"MEXICO|NORWAY|IRELAND|ISRAEL|FINLAND|PORTUGAL|NEW\s+ZEALAND|"
    r"INC\.?|INCORPORATED|CORP\.?|CORPORATION|LTD\.?|LIMITED|LLC|LP|GMBH|CO\.?|S\.A\.?|"
    r"NY\s*,?\s*USA|BANGALORE|MACHILIPATNAM(?:\s*\(A\.P\.\))?|HYD|DELHI|NASIK|KANPUR"
    r")(?:\s*\([^)]*\)?){0,2}$"
    r"|^UAS\s*\(\s*UNITED\s+STATES\s*\)?$",
    re.IGNORECASE,
)

# Strictly confirmed third-party/regional electronics distributors observed or documented
# with independent verification (never include unverified/ambiguous vendor names).
_CONFIRMED_DISTRIBUTOR_PATTERNS = (
    re.compile(r"^rs\s+components\b", re.IGNORECASE),
    re.compile(r"^farnell(?:\s+electronics|\s*\(|\s*$)", re.IGNORECASE),
    re.compile(r"^arrow(?:\s+electronics)?(?:\s*\(|\s*$)", re.IGNORECASE),
    re.compile(r"^ebv\s+elektronik\b", re.IGNORECASE),
    re.compile(r"^ecomal(?:\s+france)?(?:\s*\(|\s*$)", re.IGNORECASE),
    re.compile(r"^smart\s+electronics\s+delhi\b", re.IGNORECASE),
    re.compile(r"^digi-?key(?:\s+electronics)?(?:\s*\(|\s*$)", re.IGNORECASE),
    re.compile(r"^mouser(?:\s+electronics)?(?:\s*\(|\s*$)", re.IGNORECASE),
    re.compile(r"^avnet(?:\s+electronics)?(?:\s*\(|\s*$)", re.IGNORECASE),
    re.compile(r"^future\s+electronics(?:\s*\(|\s*$)", re.IGNORECASE),
    re.compile(r"^rutronik(?:\s*\(|\s*$)", re.IGNORECASE),
    re.compile(r"^newark(?:\s+electronics)?(?:\s*\(|\s*$)", re.IGNORECASE),
)


class ManufacturerParser:
    """Safely parses complex, potentially concatenated manufacturer strings."""

    @staticmethod
    def is_distributor(token: str) -> bool:
        """Return True ONLY for confirmed electronics distributors (never guesses unverified OEMs)."""
        cleaned = re.sub(r"\s+", " ", str(token or "")).strip()
        if not cleaned:
            return False
        # Strip trailing parenthetical tag cleanly when checking name boundaries
        base = re.sub(r"\s*\([^)]*\)?\s*$", "", cleaned).strip()
        return any(pat.match(cleaned) or pat.match(base) for pat in _CONFIRMED_DISTRIBUTOR_PATTERNS)

    @classmethod
    def separate_distributors(cls, parsed_segments: List[str]) -> Tuple[List[str], List[str]]:
        """Split parsed segments into (oems, confirmed_distributors) preserving original text."""
        oems: List[str] = []
        distributors: List[str] = []
        for seg in parsed_segments:
            if cls.is_distributor(seg):
                distributors.append(seg)
            else:
                oems.append(seg)
        return oems, distributors

    @classmethod
    def parse_with_distributors(cls, raw_string: str) -> Tuple[List[str], List[str]]:
        """Parse raw manufacturer cell into (oem_candidates, confirmed_distributors)."""
        parsed = cls.parse(raw_string)
        return cls.separate_distributors(parsed)

    @staticmethod
    def parse(raw_string: str) -> List[str]:
        if not raw_string or not str(raw_string).strip():
            return []

        # Collapse embedded newlines/tabs/multiple spaces from Excel cells
        raw = re.sub(r"\s+", " ", str(raw_string)).strip()

        # Remove leading/trailing stray commas first to prevent empty string matches
        raw = raw.strip(", ").strip()
        if not raw:
            return []

        # Split by comma only at parenthesis depth 0 so commas inside "(TAIWAN, REPUBLIC OF CHINA)" stay intact
        raw_segments: List[str] = []
        current_mfr: List[str] = []
        depth = 0

        for char in raw:
            if char == "(":
                depth += 1
                current_mfr.append(char)
            elif char == ")":
                depth = max(0, depth - 1)
                current_mfr.append(char)
            elif char == "," and depth == 0:
                mfr = "".join(current_mfr).strip()
                if mfr:
                    raw_segments.append(mfr)
                current_mfr = []
            else:
                current_mfr.append(char)

        mfr = "".join(current_mfr).strip()
        if mfr:
            raw_segments.append(mfr)

        # Merge comma-separated geographic, country-typo, or corporate suffix fragments back onto their parent manufacturer
        merged: List[str] = []
        for seg in raw_segments:
            if merged and _CONTINUATION_SEGMENT_RE.match(seg):
                merged[-1] = f"{merged[-1]}, {seg}"
            else:
                merged.append(seg)

        return merged
