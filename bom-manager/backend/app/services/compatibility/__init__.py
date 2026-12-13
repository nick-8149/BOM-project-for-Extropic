"""
Deterministic, provider-neutral component compatibility evaluation package.
"""

from .engine import (
    CompatibilityClassification,
    CompatibilityEvaluationResult,
    CompatibilityScoreBreakdown,
    ComponentCategory,
    ParameterComparison,
    ParameterStatus,
    detect_component_category,
    evaluate_component_compatibility,
    extract_specs_from_part_data,
)
from .unit_normalizer import (
    NormalizedQuantity,
    ParsedTempRange,
    QuantityDimension,
    compare_quantities,
    parse_physical_quantity,
    parse_temperature_range,
)

__all__ = [
    "CompatibilityClassification",
    "CompatibilityEvaluationResult",
    "CompatibilityScoreBreakdown",
    "ComponentCategory",
    "ParameterComparison",
    "ParameterStatus",
    "detect_component_category",
    "evaluate_component_compatibility",
    "extract_specs_from_part_data",
    "NormalizedQuantity",
    "ParsedTempRange",
    "QuantityDimension",
    "compare_quantities",
    "parse_physical_quantity",
    "parse_temperature_range",
]
