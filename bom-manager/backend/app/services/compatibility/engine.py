"""
Deterministic, category-aware Component Compatibility Engine (Phase 9).

Separates technical compatibility and evidence completeness strictly from lifecycle,
stock availability, procurement cost, and LLM-generated narrative explanations.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from .unit_normalizer import (
    QuantityDimension,
    compare_quantities,
    parse_temperature_range,
    parse_voltage_span,
)


class ComponentCategory(str, Enum):
    RESISTOR = "RESISTOR"
    CAPACITOR = "CAPACITOR"
    INDUCTOR = "INDUCTOR"
    DIODE = "DIODE"
    TRANSISTOR_MOSFET = "TRANSISTOR_MOSFET"
    INTEGRATED_CIRCUIT = "INTEGRATED_CIRCUIT"
    UNSUPPORTED = "UNSUPPORTED"


class CompatibilityClassification(str, Enum):
    VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS = "VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS"
    POTENTIALLY_COMPATIBLE = "POTENTIALLY_COMPATIBLE"
    INCOMPATIBLE = "INCOMPATIBLE"
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"
    UNVERIFIED_CANDIDATE = "UNVERIFIED_CANDIDATE"


class ParameterStatus(str, Enum):
    MATCH = "MATCH"
    PARTIAL = "PARTIAL"
    INCOMPATIBLE = "INCOMPATIBLE"
    UNKNOWN = "UNKNOWN"


class ParameterComparison(BaseModel):
    parameter: str
    label: str
    critical: bool
    original_value: Optional[str] = None
    candidate_value: Optional[str] = None
    status: ParameterStatus = ParameterStatus.UNKNOWN
    reason: str = "Insufficient specification data."


class CompatibilityScoreBreakdown(BaseModel):
    technical_compatibility_score: float
    evidence_completeness_pct: float
    critical_checks_total: int
    critical_checks_passed: int
    critical_checks_failed: int
    critical_checks_unknown: int
    secondary_checks_passed: int
    secondary_checks_failed: int
    secondary_checks_unknown: int
    scoring_weights_used: Dict[str, Any] = Field(
        default_factory=lambda: {
            "critical_weight": 0.75,
            "secondary_weight": 0.25,
            "critical_mismatch_cap": 20.0,
            "missing_critical_ceiling": 75.0,
            "rule_note": "Category-specific deterministic rule score; NOT a drop-in probability.",
        }
    )
    scoring_explanation: str = ""


class CompatibilityEvaluationResult(BaseModel):
    category: ComponentCategory
    classification: CompatibilityClassification
    score_breakdown: CompatibilityScoreBreakdown
    checks: List[ParameterComparison] = Field(default_factory=list)
    critical_mismatches: List[str] = Field(default_factory=list)
    missing_critical_specs: List[str] = Field(default_factory=list)
    missing_secondary_specs: List[str] = Field(default_factory=list)
    advantages: List[str] = Field(default_factory=list)
    disadvantages: List[str] = Field(default_factory=list)
    engineering_review_required: bool = True
    drop_in_claimed: bool = False


_CAT_KEYWORDS: List[Tuple[ComponentCategory, Tuple[str, ...]]] = [
    (ComponentCategory.RESISTOR, ("resistor", "res ", "thick film", "thin film", "ohms", "ohmic")),
    (ComponentCategory.CAPACITOR, ("capacitor", "cap ", "mlcc", "ceramic", "tantalum", "electrolytic")),
    (ComponentCategory.INDUCTOR, ("inductor", "choke", "ferrite", "coil")),
    (ComponentCategory.DIODE, ("diode", "schottky", "zener", "rectifier", "tvs")),
    (ComponentCategory.TRANSISTOR_MOSFET, ("mosfet", "transistor", "bjt", "igbt", "fet", "jfet")),
    (ComponentCategory.INTEGRATED_CIRCUIT, ("ic", "opamp", "op amp", "amplifier", "regulator", "ldo", "mcu", "logic", "transceiver", "driver", "adc", "dac", "comparator", "timer", "microcontroller")),
]


def detect_component_category(
    category_text: Optional[str],
    description_text: Optional[str] = None,
) -> ComponentCategory:
    combined = f"{category_text or ''} {description_text or ''}".strip().lower()
    if not combined:
        return ComponentCategory.UNSUPPORTED
    for cat, needles in _CAT_KEYWORDS:
        if any(n in combined for n in needles):
            return cat
    return ComponentCategory.UNSUPPORTED


def _norm_token(val: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (val or "").strip().lower())


def _norm_package(val: Optional[str]) -> str:
    if not val:
        return ""
    cleaned = val.split("(")[0].strip().lower()
    return re.sub(r"[^a-z0-9]", "", cleaned)


def extract_specs_from_part_data(
    *,
    category: Optional[str] = None,
    description: Optional[str] = None,
    package_type: Optional[str] = None,
    rohs_status: Optional[str] = None,
    parameters: Optional[List[Dict[str, Any]]] = None,
    explicit_specs: Optional[Dict[str, Optional[str]]] = None,
) -> Dict[str, Optional[str]]:
    """
    Build normalized category parameter dict from catalog fields and optional parametric rows.
    Only reads explicit non-empty values; missing parameters remain None.
    """
    specs: Dict[str, Optional[str]] = {
        "category": category,
        "description": description,
        "package": package_type,
        "rohs": rohs_status,
    }
    param_map: Dict[str, str] = {}
    for row in parameters or []:
        if isinstance(row, dict):
            k = (row.get("parameter_text") or "").strip().lower()
            v = (row.get("value_text") or "").strip()
        else:
            k = (getattr(row, "parameter_text", None) or "").strip().lower()
            v = (getattr(row, "value_text", None) or "").strip()
        if k and v:
            param_map[k] = v

    # Map DigiKey-style parametric keys without assuming values when absent
    alias_lookup = {
        "resistance": ("resistance",),
        "capacitance": ("capacitance",),
        "inductance": ("inductance",),
        "tolerance": ("tolerance",),
        "power_rating": ("power (watts)", "power", "power dissipation", "pd"),
        "voltage_rating": ("voltage - rated", "voltage rating", "voltage - breakdown", "voltage - max"),
        "reverse_voltage": ("voltage - dc reverse (vr) (max)", "reverse voltage", "vrrm"),
        "forward_current": ("current - average rectified (io)", "current - forward", "if"),
        "forward_voltage": ("voltage - forward (vf) (max)", "forward voltage", "vf"),
        "recovery_time": ("reverse recovery time (trr)", "speed", "recovery time"),
        "diode_type": ("diode type", "technology", "diode configuration"),
        "current_rating": ("current rating (amps)", "current - continuous drain (id)", "current - collector (ic) (max)", "current - output"),
        "saturation_current": ("current - saturation (isat)", "saturation current"),
        "dc_resistance": ("dc resistance (dcr)", "dcr"),
        "dielectric": ("temperature coefficient", "dielectric"),
        "polarity": ("fet type", "transistor type", "polarity", "channel type"),
        "device_type": ("fet feature", "transistor type", "fet type", "type"),
        "gate_threshold": ("vgs(th) (max) @ id", "gate threshold", "vgs(th)"),
        "rds_on_or_thermal": ("rds on (max) @ id, vgs", "thermal resistance", "rds(on)"),
        "switching_characteristics": ("input capacitance (ciss)", "gate charge (qg)", "switching frequency"),
        "supply_voltage": ("voltage - supply", "voltage - supply span (min)", "supply voltage", "vcc"),
        "logic_family": ("logic type", "logic family", "series", "amplifier type"),
        "pin_count": ("number of pins", "pin count", "number of circuits"),
        "pin_configuration": ("pinout", "pin configuration"),
        "functional_type": ("function", "type", "amplifier type", "protocol"),
        "timing": ("gain bandwidth product", "slew rate", "propagation delay", "frequency", "clock frequency"),
        "operating_temperature": ("operating temperature",),
        "mounting_type": ("mounting type",),
        "esr": ("esr (equivalent series resistance)", "esr"),
    }
    for target_key, keys in alias_lookup.items():
        for pkey, pval in param_map.items():
            if any(k == pkey or k in pkey for k in keys):
                specs[target_key] = pval
                break

    if "package" not in specs or not specs["package"]:
        for pkey in ("package / case", "supplier device package", "case"):
            if pkey in param_map:
                specs["package"] = param_map[pkey]
                break

    # Extract supply span if min/max split in DigiKey params
    if not specs.get("supply_voltage"):
        vmin = param_map.get("voltage - supply span (min)")
        vmax = param_map.get("voltage - supply span (max)")
        if vmin and vmax:
            specs["supply_voltage"] = f"{vmin} ~ {vmax}"

    # Derive explicit polarity for capacitors if Polar appears in description/params
    if not specs.get("polarity") and description:
        d_low = description.lower()
        if "non-polar" in d_low or "bipolar" in d_low or "mlcc" in d_low or "ceramic" in d_low:
            specs["polarity"] = "Non-Polar"
        elif "electrolytic" in d_low or "tantalum" in d_low or "polarized" in d_low:
            specs["polarity"] = "Polarized"

    # Extract mounting_type if SMD/Through Hole in package or param_map
    if not specs.get("mounting_type") and specs.get("package"):
        p_low = str(specs["package"]).lower()
        if "dip" in p_low or "through hole" in p_low or "axial" in p_low or "radial" in p_low:
            specs["mounting_type"] = "Through Hole"
        elif any(tag in p_low for tag in ("soic", "sop", "qfn", "sot", "0603", "0805", "0402", "1206", "smd")):
            specs["mounting_type"] = "Surface Mount"

    if explicit_specs:
        for k, v in explicit_specs.items():
            if v is not None and str(v).strip():
                specs[k] = str(v).strip()

    return specs


def _cmp_exact_text(orig: Optional[str], cand: Optional[str], label: str) -> Tuple[ParameterStatus, str]:
    if not orig or not cand:
        return ParameterStatus.UNKNOWN, f"{label} specification unavailable on one or both parts."
    if _norm_token(orig) == _norm_token(cand):
        return ParameterStatus.MATCH, f"{label} matches ({cand})."
    return ParameterStatus.INCOMPATIBLE, f"{label} mismatch: '{orig}' vs '{cand}'."


def _cmp_package(orig: Optional[str], cand: Optional[str]) -> Tuple[ParameterStatus, str]:
    if not orig or not cand:
        return ParameterStatus.UNKNOWN, "Package / case information incomplete."
    if _norm_package(orig) == _norm_package(cand):
        return ParameterStatus.MATCH, f"Package/case matches ({cand})."
    return ParameterStatus.INCOMPATIBLE, f"Package/footprint mismatch: '{orig}' vs '{cand}'."


def _cmp_rohs(orig: Optional[str], cand: Optional[str]) -> Tuple[ParameterStatus, str]:
    if not orig or not cand:
        return ParameterStatus.UNKNOWN, "RoHS compliance status unavailable on one or both parts."
    o = orig.upper()
    c = cand.upper()
    o_non = "NON-COMPLIANT" in o or "NON COMPLIANT" in o
    c_non = "NON-COMPLIANT" in c or "NON COMPLIANT" in c
    if not o_non and "COMPLIANT" in o and c_non:
        return ParameterStatus.INCOMPATIBLE, f"RoHS regression: original is {orig}, candidate is {cand}."
    if not c_non and "COMPLIANT" in c:
        return ParameterStatus.MATCH, f"Candidate meets RoHS compliance ({cand})."
    if o_non and c_non:
        return ParameterStatus.PARTIAL, "Both parts reported as non-RoHS compliant."
    return ParameterStatus.UNKNOWN, f"RoHS status comparison inconclusive ('{orig}' vs '{cand}')."


def _cmp_temp_range(orig: Optional[str], cand: Optional[str]) -> Tuple[ParameterStatus, str]:
    if not orig or not cand:
        return ParameterStatus.UNKNOWN, "Operating temperature range incomplete."
    o_r = parse_temperature_range(orig)
    c_r = parse_temperature_range(cand)
    if not o_r or not c_r:
        return ParameterStatus.UNKNOWN, "Unable to parse temperature range bounds."
    if c_r.min_c <= o_r.min_c and c_r.max_c >= o_r.max_c:
        return ParameterStatus.MATCH, f"Candidate temperature span ({cand}) covers original ({orig})."
    if c_r.min_c > o_r.max_c or c_r.max_c < o_r.min_c:
        return ParameterStatus.INCOMPATIBLE, f"Operating temperature ranges do not overlap ({orig} vs {cand})."
    return ParameterStatus.PARTIAL, f"Candidate temperature span ({cand}) is narrower than original ({orig})."


_DIELECTRIC_RANK = {
    "y5v": 1,
    "z5u": 1,
    "x5r": 2,
    "x6s": 3,
    "x7r": 4,
    "x7s": 4,
    "x8r": 5,
    "c0g": 6,
    "np0": 6,
    "npo": 6,
}


def _cmp_dielectric(orig: Optional[str], cand: Optional[str]) -> Tuple[ParameterStatus, str]:
    if not orig or not cand:
        return ParameterStatus.UNKNOWN, "Dielectric / temperature coefficient unavailable on one or both parts."
    o_norm = _norm_token(orig)
    c_norm = _norm_token(cand)
    if o_norm == c_norm:
        return ParameterStatus.MATCH, f"Dielectric matches ({cand})."
    o_rank = _DIELECTRIC_RANK.get(o_norm)
    c_rank = _DIELECTRIC_RANK.get(c_norm)
    if o_rank is not None and c_rank is not None:
        if c_rank >= o_rank:
            return (
                ParameterStatus.MATCH,
                f"Candidate dielectric ({cand}) meets or exceeds stability of original ({orig}).",
            )
        return (
            ParameterStatus.INCOMPATIBLE,
            f"Dielectric downgrade: candidate {cand} has wider drift/lower stability than {orig}.",
        )
    return ParameterStatus.INCOMPATIBLE, f"Dielectric mismatch: '{orig}' vs '{cand}'."


def _cmp_supply_voltage(orig: Optional[str], cand: Optional[str]) -> Tuple[ParameterStatus, str]:
    if not orig or not cand:
        return ParameterStatus.UNKNOWN, "Supply voltage specification incomplete."
    o_span = parse_voltage_span(orig)
    c_span = parse_voltage_span(cand)
    if not o_span or not c_span:
        return ParameterStatus.UNKNOWN, "Unable to normalize supply voltage range."
    if c_span[0] <= o_span[0] and c_span[1] >= o_span[1]:
        return ParameterStatus.MATCH, f"Candidate supply span ({cand}) covers original ({orig})."
    if c_span[1] < o_span[0] or c_span[0] > o_span[1]:
        return ParameterStatus.INCOMPATIBLE, f"Supply voltage range incompatible: {orig} vs {cand}."
    return ParameterStatus.PARTIAL, f"Partial supply voltage overlap ({orig} vs {cand}); verify rail voltage."


# (param_key, label, critical, rule_type, extra)
RuleDef = Tuple[str, str, bool, str, Any]

CATEGORY_RULE_TABLE: Dict[ComponentCategory, List[RuleDef]] = {
    ComponentCategory.RESISTOR: [
        ("resistance", "Resistance", True, "qty_exact", QuantityDimension.RESISTANCE),
        ("tolerance", "Tolerance", True, "qty_max", QuantityDimension.PERCENTAGE),
        ("power_rating", "Power Rating", True, "qty_min", QuantityDimension.POWER),
        ("package", "Package / Case", True, "package", None),
        ("mounting_type", "Mounting Type", False, "text_exact", None),
        ("operating_temperature", "Operating Temperature", False, "temp_range", None),
        ("rohs", "RoHS Status", False, "rohs", None),
    ],
    ComponentCategory.CAPACITOR: [
        ("capacitance", "Capacitance", True, "qty_exact", QuantityDimension.CAPACITANCE),
        ("voltage_rating", "Rated Voltage", True, "qty_min", QuantityDimension.VOLTAGE),
        ("dielectric", "Dielectric / TempCoeff", True, "dielectric", None),
        ("polarity", "Polarity", True, "text_exact", None),
        ("package", "Package / Case", True, "package", None),
        ("tolerance", "Tolerance", False, "qty_max", QuantityDimension.PERCENTAGE),
        ("esr", "ESR", False, "qty_max", QuantityDimension.RESISTANCE),
        ("operating_temperature", "Operating Temperature", False, "temp_range", None),
        ("rohs", "RoHS Status", False, "rohs", None),
    ],
    ComponentCategory.INDUCTOR: [
        ("inductance", "Inductance", True, "qty_exact", QuantityDimension.INDUCTANCE),
        ("current_rating", "Current Rating (Irms)", True, "qty_min", QuantityDimension.CURRENT),
        ("saturation_current", "Saturation Current (Isat)", True, "qty_min", QuantityDimension.CURRENT),
        ("package", "Package / Case", True, "package", None),
        ("dc_resistance", "DC Resistance (DCR)", False, "qty_max", QuantityDimension.RESISTANCE),
        ("tolerance", "Tolerance", False, "qty_max", QuantityDimension.PERCENTAGE),
        ("rohs", "RoHS Status", False, "rohs", None),
    ],
    ComponentCategory.DIODE: [
        ("diode_type", "Diode Topology / Type", True, "text_exact", None),
        ("reverse_voltage", "Reverse Voltage (Vr)", True, "qty_min", QuantityDimension.VOLTAGE),
        ("forward_current", "Forward Current (If)", True, "qty_min", QuantityDimension.CURRENT),
        ("package", "Package / Case", True, "package", None),
        ("forward_voltage", "Forward Voltage (Vf)", False, "qty_max", QuantityDimension.VOLTAGE),
        ("recovery_time", "Recovery Characteristics", False, "text_exact", None),
        ("rohs", "RoHS Status", False, "rohs", None),
    ],
    ComponentCategory.TRANSISTOR_MOSFET: [
        ("device_type", "Device Architecture", True, "text_exact", None),
        ("polarity", "Polarity / Channel Type", True, "text_exact", None),
        ("voltage_rating", "Max Drain/Collector Voltage", True, "qty_min", QuantityDimension.VOLTAGE),
        ("current_rating", "Max Continuous Current", True, "qty_min", QuantityDimension.CURRENT),
        ("package", "Package / Case", True, "package", None),
        ("gate_threshold", "Gate / Switching Threshold", False, "text_exact", None),
        ("rds_on_or_thermal", "Rds(on) / Thermal Characteristics", False, "qty_max", QuantityDimension.RESISTANCE),
        ("rohs", "RoHS Status", False, "rohs", None),
    ],
    ComponentCategory.INTEGRATED_CIRCUIT: [
        ("functional_type", "Functional Type", True, "text_exact", None),
        ("supply_voltage", "Supply Voltage Range", True, "supply_span", None),
        ("logic_family", "Logic Family / Architecture", True, "text_exact", None),
        ("pin_count", "Pin Count", True, "text_exact", None),
        ("pin_configuration", "Pin Configuration / Pinout", True, "pinout", None),
        ("package", "Package / Case", True, "package", None),
        ("timing", "Timing / Bandwidth / Speed", False, "qty_min", QuantityDimension.FREQUENCY),
        ("operating_temperature", "Operating Temperature", False, "temp_range", None),
        ("rohs", "RoHS Status", False, "rohs", None),
    ],
}


def evaluate_component_compatibility(
    original_specs: Dict[str, Optional[str]],
    candidate_specs: Dict[str, Optional[str]],
    *,
    identity_verified: bool,
    forced_category: Optional[ComponentCategory] = None,
) -> CompatibilityEvaluationResult:
    """
    Compare original and candidate specifications using deterministic, category-specific rules.
    Enforces strict anti-overclaim rules:
      - Unverified identity -> UNVERIFIED_CANDIDATE
      - Unsupported category -> INSUFFICIENT_INFORMATION
      - Any critical mismatch -> INCOMPATIBLE
      - Matching IC package/pin count NEVER assumes matching pinout
      - Missing critical parameters block VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS
    """
    orig_cat = forced_category or detect_component_category(
        original_specs.get("category"), original_specs.get("description")
    )
    cand_cat = detect_component_category(
        candidate_specs.get("category"), candidate_specs.get("description")
    )

    # Check explicit cross-category contradiction if both are known
    if (
        orig_cat != ComponentCategory.UNSUPPORTED
        and cand_cat != ComponentCategory.UNSUPPORTED
        and orig_cat != cand_cat
    ):
        cat_mismatch = ParameterComparison(
            parameter="category",
            label="Component Category",
            critical=True,
            original_value=orig_cat.value,
            candidate_value=cand_cat.value,
            status=ParameterStatus.INCOMPATIBLE,
            reason=f"Fundamental category mismatch: {orig_cat.value} vs {cand_cat.value}.",
        )
        return CompatibilityEvaluationResult(
            category=orig_cat,
            classification=(
                CompatibilityClassification.INCOMPATIBLE
                if identity_verified
                else CompatibilityClassification.UNVERIFIED_CANDIDATE
            ),
            score_breakdown=CompatibilityScoreBreakdown(
                technical_compatibility_score=0.0,
                evidence_completeness_pct=100.0,
                critical_checks_total=1,
                critical_checks_passed=0,
                critical_checks_failed=1,
                critical_checks_unknown=0,
                secondary_checks_passed=0,
                secondary_checks_failed=0,
                secondary_checks_unknown=0,
                scoring_explanation="Critical category mismatch yields 0 technical compatibility.",
            ),
            checks=[cat_mismatch],
            critical_mismatches=[cat_mismatch.reason],
            disadvantages=[cat_mismatch.reason],
        )

    if orig_cat == ComponentCategory.UNSUPPORTED:
        return CompatibilityEvaluationResult(
            category=ComponentCategory.UNSUPPORTED,
            classification=(
                CompatibilityClassification.INSUFFICIENT_INFORMATION
                if identity_verified
                else CompatibilityClassification.UNVERIFIED_CANDIDATE
            ),
            score_breakdown=CompatibilityScoreBreakdown(
                technical_compatibility_score=0.0,
                evidence_completeness_pct=0.0,
                critical_checks_total=0,
                critical_checks_passed=0,
                critical_checks_failed=0,
                critical_checks_unknown=0,
                secondary_checks_passed=0,
                secondary_checks_failed=0,
                secondary_checks_unknown=0,
                scoring_explanation="Unsupported component category; manual datasheet compatibility verification required.",
            ),
            missing_critical_specs=["Supported component category rules"],
        )

    rules = CATEGORY_RULE_TABLE[orig_cat]
    checks: List[ParameterComparison] = []
    critical_mismatches: List[str] = []
    missing_critical: List[str] = []
    missing_secondary: List[str] = []
    advantages: List[str] = []
    disadvantages: List[str] = []

    crit_total = crit_pass = crit_part = crit_fail = crit_unk = 0
    sec_total = sec_pass = sec_part = sec_fail = sec_unk = 0

    for key, label, critical, rule_type, extra in rules:
        o_val = original_specs.get(key)
        c_val = candidate_specs.get(key)

        if rule_type == "qty_exact":
            st_str, reason = compare_quantities(o_val, c_val, expected_dimension=extra, mode="exact")
        elif rule_type == "qty_min":
            st_str, reason = compare_quantities(o_val, c_val, expected_dimension=extra, mode="min_rating")
        elif rule_type == "qty_max":
            st_str, reason = compare_quantities(o_val, c_val, expected_dimension=extra, mode="max_limit")
        elif rule_type == "package":
            st_enum, reason = _cmp_package(o_val, c_val)
            st_str = st_enum.value
        elif rule_type == "rohs":
            st_enum, reason = _cmp_rohs(o_val, c_val)
            st_str = st_enum.value
        elif rule_type == "temp_range":
            st_enum, reason = _cmp_temp_range(o_val, c_val)
            st_str = st_enum.value
        elif rule_type == "supply_span":
            st_enum, reason = _cmp_supply_voltage(o_val, c_val)
            st_str = st_enum.value
        elif rule_type == "pinout":
            # Strictly never treat package/pin_count match as verified pinout!
            if not o_val or not c_val:
                st_str = ParameterStatus.UNKNOWN.value
                reason = "Pinout configuration not verified electronically; datasheet pinout check required."
            else:
                st_enum, reason = _cmp_exact_text(o_val, c_val, label)
                st_str = st_enum.value
        elif rule_type == "dielectric":
            st_enum, reason = _cmp_dielectric(o_val, c_val)
            st_str = st_enum.value
        else:
            st_enum, reason = _cmp_exact_text(o_val, c_val, label)
            st_str = st_enum.value

        status = ParameterStatus(st_str)
        checks.append(
            ParameterComparison(
                parameter=key,
                label=label,
                critical=critical,
                original_value=o_val,
                candidate_value=c_val,
                status=status,
                reason=reason,
            )
        )

        if critical:
            crit_total += 1
            if status == ParameterStatus.MATCH:
                crit_pass += 1
                advantages.append(reason)
            elif status == ParameterStatus.PARTIAL:
                crit_part += 1
                disadvantages.append(reason)
            elif status == ParameterStatus.INCOMPATIBLE:
                crit_fail += 1
                critical_mismatches.append(reason)
                disadvantages.append(reason)
            else:
                crit_unk += 1
                missing_critical.append(label)
        else:
            sec_total += 1
            if status == ParameterStatus.MATCH:
                sec_pass += 1
                advantages.append(reason)
            elif status == ParameterStatus.PARTIAL:
                sec_part += 1
                disadvantages.append(reason)
            elif status == ParameterStatus.INCOMPATIBLE:
                sec_fail += 1
                disadvantages.append(reason)
            else:
                sec_unk += 1
                missing_secondary.append(label)

    total_rules = crit_total + sec_total
    known_rules = total_rules - crit_unk - sec_unk
    evidence_pct = round((known_rules / total_rules) * 100.0, 1) if total_rules > 0 else 0.0

    # Score calculation strictly based on verified passes vs total applicable checks
    crit_points = (crit_pass + 0.5 * crit_part) / crit_total if crit_total > 0 else 0.0
    sec_points = (sec_pass + 0.5 * sec_part) / sec_total if sec_total > 0 else 0.0
    raw_score = round((crit_points * 75.0) + (sec_points * 25.0), 1)

    if crit_fail > 0:
        # Critical mismatches cannot be hidden behind favorable secondary scores
        raw_score = min(raw_score, 20.0)
    elif crit_unk > 0:
        raw_score = min(raw_score, 75.0)

    if not identity_verified:
        classification = CompatibilityClassification.UNVERIFIED_CANDIDATE
        raw_score = min(raw_score, 30.0)
        explanation = "Candidate identity has not passed strict manufacturer + MPN verification."
    elif crit_fail > 0:
        classification = CompatibilityClassification.INCOMPATIBLE
        explanation = f"{crit_fail} critical parameter mismatch(es) block drop-in compatibility."
    elif crit_pass == 0 and crit_part == 0:
        classification = CompatibilityClassification.INSUFFICIENT_INFORMATION
        explanation = "No critical parameters could be verified; evidence insufficient."
    elif crit_unk == 0 and crit_part == 0 and sec_fail == 0:
        classification = CompatibilityClassification.VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS
        explanation = "All checked category-critical specifications match verified evidence (engineering review still required)."
    else:
        classification = CompatibilityClassification.POTENTIALLY_COMPATIBLE
        explanation = (
            f"{crit_pass}/{crit_total} critical rules matched, {crit_unk} unknown, {sec_fail} secondary warnings; verify missing specs manually."
        )

    return CompatibilityEvaluationResult(
        category=orig_cat,
        classification=classification,
        score_breakdown=CompatibilityScoreBreakdown(
            technical_compatibility_score=raw_score,
            evidence_completeness_pct=evidence_pct,
            critical_checks_total=crit_total,
            critical_checks_passed=crit_pass,
            critical_checks_failed=crit_fail,
            critical_checks_unknown=crit_unk,
            secondary_checks_passed=sec_pass,
            secondary_checks_failed=sec_fail,
            secondary_checks_unknown=sec_unk,
            scoring_explanation=explanation,
        ),
        checks=checks,
        critical_mismatches=critical_mismatches,
        missing_critical_specs=missing_critical,
        missing_secondary_specs=missing_secondary,
        advantages=advantages,
        disadvantages=disadvantages,
        engineering_review_required=True,
        drop_in_claimed=False,
    )
