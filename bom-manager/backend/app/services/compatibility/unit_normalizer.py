"""
Deterministic SI unit & physical quantity normalizer using exact Decimal arithmetic.

Rejects silent cross-dimension comparisons (e.g. Ohms vs Farads) and never assumes
that higher nominal values are universally better substitutes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Optional, Tuple


class QuantityDimension(str, Enum):
    RESISTANCE = "RESISTANCE"
    CAPACITANCE = "CAPACITANCE"
    INDUCTANCE = "INDUCTANCE"
    VOLTAGE = "VOLTAGE"
    CURRENT = "CURRENT"
    POWER = "POWER"
    FREQUENCY = "FREQUENCY"
    PERCENTAGE = "PERCENTAGE"
    TEMPERATURE = "TEMPERATURE"


@dataclass(frozen=True)
class NormalizedQuantity:
    dimension: QuantityDimension
    base_value: Decimal
    base_unit: str
    raw_text: str


@dataclass(frozen=True)
class ParsedTempRange:
    min_c: Decimal
    max_c: Decimal
    raw_text: str

    def covers(self, other: "ParsedTempRange") -> bool:
        """Return True when this range completely spans `other` (wider or equal bounds)."""
        return self.min_c <= other.min_c and self.max_c >= other.max_c


# Mapping (lowercase unit string) -> (dimension, multiplier to SI base, base_unit)
_UNIT_TABLE: dict[str, Tuple[QuantityDimension, Decimal, str]] = {
    # Resistance -> Ohm
    "mohm": (QuantityDimension.RESISTANCE, Decimal("0.001"), "Ohm"),
    "milliohm": (QuantityDimension.RESISTANCE, Decimal("0.001"), "Ohm"),
    "ohm": (QuantityDimension.RESISTANCE, Decimal("1"), "Ohm"),
    "ohms": (QuantityDimension.RESISTANCE, Decimal("1"), "Ohm"),
    "ω": (QuantityDimension.RESISTANCE, Decimal("1"), "Ohm"),
    "k": (QuantityDimension.RESISTANCE, Decimal("1000"), "Ohm"),
    "kohm": (QuantityDimension.RESISTANCE, Decimal("1000"), "Ohm"),
    "kohms": (QuantityDimension.RESISTANCE, Decimal("1000"), "Ohm"),
    "kω": (QuantityDimension.RESISTANCE, Decimal("1000"), "Ohm"),
    "meg": (QuantityDimension.RESISTANCE, Decimal("1000000"), "Ohm"),
    "mohms": (QuantityDimension.RESISTANCE, Decimal("1000000"), "Ohm"),
    "megaohm": (QuantityDimension.RESISTANCE, Decimal("1000000"), "Ohm"),
    "megohm": (QuantityDimension.RESISTANCE, Decimal("1000000"), "Ohm"),
    "mω": (QuantityDimension.RESISTANCE, Decimal("1000000"), "Ohm"),
    # Capacitance -> Farad
    "pf": (QuantityDimension.CAPACITANCE, Decimal("1e-12"), "F"),
    "nf": (QuantityDimension.CAPACITANCE, Decimal("1e-9"), "F"),
    "uf": (QuantityDimension.CAPACITANCE, Decimal("1e-6"), "F"),
    "µf": (QuantityDimension.CAPACITANCE, Decimal("1e-6"), "F"),
    "μf": (QuantityDimension.CAPACITANCE, Decimal("1e-6"), "F"),
    "mf": (QuantityDimension.CAPACITANCE, Decimal("1e-3"), "F"),
    "f": (QuantityDimension.CAPACITANCE, Decimal("1"), "F"),
    # Inductance -> Henry
    "nh": (QuantityDimension.INDUCTANCE, Decimal("1e-9"), "H"),
    "uh": (QuantityDimension.INDUCTANCE, Decimal("1e-6"), "H"),
    "µh": (QuantityDimension.INDUCTANCE, Decimal("1e-6"), "H"),
    "μh": (QuantityDimension.INDUCTANCE, Decimal("1e-6"), "H"),
    "mh": (QuantityDimension.INDUCTANCE, Decimal("1e-3"), "H"),
    "h": (QuantityDimension.INDUCTANCE, Decimal("1"), "H"),
    # Voltage -> Volt
    "uv": (QuantityDimension.VOLTAGE, Decimal("1e-6"), "V"),
    "µv": (QuantityDimension.VOLTAGE, Decimal("1e-6"), "V"),
    "mv": (QuantityDimension.VOLTAGE, Decimal("0.001"), "V"),
    "v": (QuantityDimension.VOLTAGE, Decimal("1"), "V"),
    "vdc": (QuantityDimension.VOLTAGE, Decimal("1"), "V"),
    "vac": (QuantityDimension.VOLTAGE, Decimal("1"), "V"),
    "kv": (QuantityDimension.VOLTAGE, Decimal("1000"), "V"),
    # Current -> Ampere
    "ua": (QuantityDimension.CURRENT, Decimal("1e-6"), "A"),
    "µa": (QuantityDimension.CURRENT, Decimal("1e-6"), "A"),
    "ma": (QuantityDimension.CURRENT, Decimal("0.001"), "A"),
    "a": (QuantityDimension.CURRENT, Decimal("1"), "A"),
    # Power -> Watt
    "mw": (QuantityDimension.POWER, Decimal("0.001"), "W"),
    "w": (QuantityDimension.POWER, Decimal("1"), "W"),
    "kw": (QuantityDimension.POWER, Decimal("1000"), "W"),
    # Frequency -> Hertz
    "hz": (QuantityDimension.FREQUENCY, Decimal("1"), "Hz"),
    "khz": (QuantityDimension.FREQUENCY, Decimal("1000"), "Hz"),
    "mhz": (QuantityDimension.FREQUENCY, Decimal("1000000"), "Hz"),
    "ghz": (QuantityDimension.FREQUENCY, Decimal("1000000000"), "Hz"),
    # Percentage
    "%": (QuantityDimension.PERCENTAGE, Decimal("1"), "%"),
}

_QTY_RE = re.compile(
    r"(?:±|\+/-|\+|-)?\s*(\d+(?:\.\d+)?)\s*(kω|mω|ω|mohms|megaohm|megohm|milliohm|mohm|kohms|kohm|ohms|ohm|pf|nf|uf|µf|μf|mf|nh|uh|µh|μh|mh|uv|µv|mv|vdc|vac|kv|ua|µa|ma|mw|kw|ghz|mhz|khz|hz|%|[fhvawk])(?:\b|(?=\s|$|[^a-z0-9]))",
    re.IGNORECASE,
)

_FRACTION_WATT_RE = re.compile(r"\b(\d+)\s*/\s*(\d+)\s*W\b", re.IGNORECASE)
_TEMP_RANGE_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*°?\s*C?\s*(?:to|~|-|\.\.)\s*(-?\d+(?:\.\d+)?)\s*°?\s*C",
    re.IGNORECASE,
)


def parse_physical_quantity(
    raw: Optional[str],
    expected_dimension: Optional[QuantityDimension] = None,
) -> Optional[NormalizedQuantity]:
    """
    Parse an electrical/physical parameter string into a Decimal SI base quantity.
    Handles fractional wattages like '1/4W' or '1/8 W', case-sensitive mOhm vs MOhm,
    and rejects unrecognized/ambiguous text without guessing.
    """
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None

    # Special fractional power strings like 1/4W, 1/8W
    frac_m = _FRACTION_WATT_RE.search(text)
    if frac_m and expected_dimension in (None, QuantityDimension.POWER):
        num = Decimal(frac_m.group(1))
        den = Decimal(frac_m.group(2))
        if den > 0:
            return NormalizedQuantity(
                dimension=QuantityDimension.POWER,
                base_value=num / den,
                base_unit="W",
                raw_text=text,
            )

    for match in _QTY_RE.finditer(text):
        num_str, unit_raw = match.group(1), match.group(2)
        unit_key = unit_raw.strip()
        # Preserve case sensitivity between milli (mOhm/mW) and mega (MOhm/MΩ)
        if unit_key in ("MOhm", "MΩ", "M", "Mohm"):
            lookup = ("mohms", Decimal("1000000"), QuantityDimension.RESISTANCE, "Ohm")
            entry = (lookup[2], lookup[1], lookup[3])
        elif unit_key == "m":
            continue
        elif unit_key in ("mOhm", "mΩ", "mohm"):
            entry = (QuantityDimension.RESISTANCE, Decimal("0.001"), "Ohm")
        else:
            entry = _UNIT_TABLE.get(unit_key.lower())

        if entry is None:
            continue

        dim, mult, base_unit = entry
        if expected_dimension is not None and dim != expected_dimension:
            # Keep scanning in case multi-attribute strings contain the expected dimension
            continue

        try:
            val = Decimal(num_str) * mult
        except InvalidOperation:
            continue

        return NormalizedQuantity(
            dimension=dim,
            base_value=val,
            base_unit=base_unit,
            raw_text=text,
        )

    return None


def parse_temperature_range(raw: Optional[str]) -> Optional[ParsedTempRange]:
    """Parse operating temperature strings like '-40°C ~ 125°C' or '-55 to 150 C'."""
    if not raw or not isinstance(raw, str):
        return None
    m = _TEMP_RANGE_RE.search(raw.strip())
    if not m:
        return None
    try:
        t1 = Decimal(m.group(1))
        t2 = Decimal(m.group(2))
        return ParsedTempRange(min_c=min(t1, t2), max_c=max(t1, t2), raw_text=raw.strip())
    except InvalidOperation:
        return None


def parse_voltage_span(raw: Optional[str]) -> Optional[Tuple[Decimal, Decimal]]:
    """Parse supply voltage spans such as '3V ~ 32V' or single nominal '5V'."""
    if not raw or not isinstance(raw, str):
        return None
    matches = []
    for m in _QTY_RE.finditer(raw):
        qty = parse_physical_quantity(m.group(0), expected_dimension=QuantityDimension.VOLTAGE)
        if qty is not None:
            matches.append(qty.base_value)
    if len(matches) >= 2:
        return min(matches[0], matches[1]), max(matches[0], matches[1])
    if len(matches) == 1:
        return matches[0], matches[0]
    return None


def compare_quantities(
    orig_raw: Optional[str],
    cand_raw: Optional[str],
    *,
    expected_dimension: QuantityDimension,
    mode: str = "exact",
    exact_rel_tol: Decimal = Decimal("0.01"),
) -> Tuple[str, str]:
    """
    Deterministically compare two parameter strings after SI unit normalization.

    Returns (status, explanation) where status is MATCH | PARTIAL | INCOMPATIBLE | UNKNOWN.
    `mode`:
      - 'exact': nominal value must match within exact_rel_tol (e.g. R, C, L).
      - 'min_rating': candidate >= original (e.g. Voltage rating, Power rating, Current rating).
      - 'max_limit': candidate <= original (e.g. ESR, DCR, Tolerance %, Forward voltage Vf, Rds(on)).
    """
    if not orig_raw and not cand_raw:
        return "UNKNOWN", "Neither original nor candidate specifies this parameter."
    if not orig_raw:
        return "UNKNOWN", "Original component specification missing; cannot verify."
    if not cand_raw:
        return "UNKNOWN", "Candidate component specification missing; cannot verify."

    orig_any = parse_physical_quantity(orig_raw)
    cand_any = parse_physical_quantity(cand_raw)
    if orig_any is not None and cand_any is not None and orig_any.dimension != cand_any.dimension:
        return (
            "INCOMPATIBLE",
            f"Incompatible unit dimensions ({orig_any.dimension.value} vs {cand_any.dimension.value}).",
        )

    orig_q = parse_physical_quantity(orig_raw, expected_dimension=expected_dimension)
    cand_q = parse_physical_quantity(cand_raw, expected_dimension=expected_dimension)
    if orig_q is None or cand_q is None:
        return "UNKNOWN", f"Unable to parse normalized {expected_dimension.value} values reliably."

    if mode == "exact":
        if orig_q.base_value == Decimal("0"):
            if cand_q.base_value == Decimal("0"):
                return "MATCH", f"Exact 0 {orig_q.base_unit} match."
            return "INCOMPATIBLE", f"Nominal mismatch: {orig_raw} vs {cand_raw}."
        rel_diff = abs(cand_q.base_value - orig_q.base_value) / abs(orig_q.base_value)
        if rel_diff <= exact_rel_tol:
            return "MATCH", f"Nominal {expected_dimension.value.lower()} matches ({orig_raw} vs {cand_raw})."
        return (
            "INCOMPATIBLE",
            f"Nominal {expected_dimension.value.lower()} mismatch: {orig_raw} ({orig_q.base_value} {orig_q.base_unit}) vs {cand_raw} ({cand_q.base_value} {cand_q.base_unit}).",
        )

    if mode == "min_rating":
        if cand_q.base_value == orig_q.base_value:
            return "MATCH", f"Rated {expected_dimension.value.lower()} matches ({cand_raw})."
        if cand_q.base_value > orig_q.base_value:
            return (
                "MATCH",
                f"Candidate rating ({cand_raw}) meets or exceeds original ({orig_raw}); confirm application derating.",
            )
        return (
            "INCOMPATIBLE",
            f"Insufficient {expected_dimension.value.lower()} rating: candidate {cand_raw} < original {orig_raw}.",
        )

    if mode == "max_limit":
        if cand_q.base_value <= orig_q.base_value:
            return (
                "MATCH",
                f"Candidate {expected_dimension.value.lower()} ({cand_raw}) is equal to or tighter than original ({orig_raw}).",
            )
        return (
            "INCOMPATIBLE",
            f"Candidate {expected_dimension.value.lower()} ({cand_raw}) is looser/higher than original ({orig_raw}).",
        )

    return "UNKNOWN", "Unsupported comparison rule mode."
