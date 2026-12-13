"""
Pydantic schemas for validating AI-generated replacement analysis responses.

All AI output is validated through these models to ensure structured,
predictable data. The AI must never return arbitrary free-text — it must
conform to these schemas or the response is rejected.
"""

from pydantic import BaseModel, Field
from typing import Optional, Literal
from datetime import datetime


class AICompatibilityDetail(BaseModel):
    """Compatibility assessment for a single attribute dimension."""
    status: Literal["match", "partial_match", "incompatible", "unknown"] = "unknown"
    explanation: str = "Insufficient data to determine compatibility."


class AICandidateAnalysis(BaseModel):
    """AI analysis result for a single replacement candidate."""
    part_id: str
    part_number: str
    manufacturer: Optional[str] = None
    compatibility_score: float = Field(
        ge=0, le=100,
        description="AI Compatibility Estimate (0-100). NOT a guaranteed engineering score."
    )
    confidence: Literal["high", "medium", "low"] = "low"
    compatibility: dict[str, AICompatibilityDetail] = Field(
        default_factory=dict,
        description="Compatibility breakdown by dimension (category, package, lifecycle, compliance, supplier)"
    )
    strengths: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    reasoning: str = ""


class AIAnalysisResponse(BaseModel):
    """Complete structured AI analysis for a replacement recommendation."""
    summary: str = ""
    recommended_candidate: Optional[str] = None
    confidence: Literal["high", "medium", "low"] = "low"
    candidates: list[AICandidateAnalysis] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    validation_required: list[str] = Field(default_factory=list)
    reasoning: str = ""


class AIExplainRequest(BaseModel):
    """Request body for the AI explanation chat endpoint."""
    part_id: str
    question: str = Field(min_length=1, max_length=1000)
    analysis_context: Optional[str] = None


class AIExplainResponse(BaseModel):
    """Response from the AI explanation chat."""
    answer: str
    sources: list[str] = Field(default_factory=list)


class AIAnalyzeRequest(BaseModel):
    """Request body for triggering AI analysis."""
    replacement_goal: Literal[
        "eol", "compliance", "cost_reduction", "risk_mitigation"
    ] = "eol"


class AIReviewRequest(BaseModel):
    """Request body for human review of an AI recommendation."""
    decision: Literal["approved", "rejected", "needs_testing"]
    comments: str = ""


class AIReviewResponse(BaseModel):
    """Response after submitting a review decision."""
    id: str
    original_part_id: str
    replacement_part_id: str
    ai_score: Optional[float] = None
    ai_confidence: Optional[str] = None
    action_taken: str
    review_comments: Optional[str] = None
    reviewed_by: Optional[str] = None
    review_timestamp: Optional[datetime] = None

    class Config:
        from_attributes = True


class OriginalPartContext(BaseModel):
    """Serialized context of the original part sent to the AI."""
    part_id: str
    part_number: str
    description: Optional[str] = None
    category: Optional[str] = None
    package_type: Optional[str] = None
    standard_cert: Optional[str] = None
    manufacturers: list[str] = Field(default_factory=list)
    suppliers: list[dict] = Field(default_factory=list)
    lifecycle_status: Optional[str] = None
    eol_date: Optional[str] = None
    years_to_eol: Optional[float] = None
    rohs_status: Optional[str] = None
    risk_level: Optional[str] = None
    risk_score: Optional[float] = None


class CandidatePartContext(BaseModel):
    """Serialized context of a candidate part sent to the AI."""
    part_id: str
    part_number: str
    description: Optional[str] = None
    category: Optional[str] = None
    package_type: Optional[str] = None
    standard_cert: Optional[str] = None
    manufacturers: list[str] = Field(default_factory=list)
    suppliers: list[dict] = Field(default_factory=list)
    lifecycle_status: Optional[str] = None
    eol_date: Optional[str] = None
    years_to_eol: Optional[float] = None
    rohs_status: Optional[str] = None
    risk_level: Optional[str] = None
    risk_score: Optional[float] = None
    description_similarity: float = 0.0


# --- Phase 9 Verified AI Replacement & Deterministic Compatibility Schemas ---


CandidateIdentityStatus = Literal[
    "AI_GENERATED_UNVERIFIED",
    "IDENTITY_VERIFIED",
    "VERIFICATION_FAILED",
    "VERIFICATION_UNAVAILABLE",
]

CompatibilityClassificationLiteral = Literal[
    "VERIFIED_COMPATIBLE_WITH_KNOWN_REQUIREMENTS",
    "POTENTIALLY_COMPATIBLE",
    "INCOMPATIBLE",
    "INSUFFICIENT_INFORMATION",
    "UNVERIFIED_CANDIDATE",
]


class AISuggestedCandidateSchema(BaseModel):
    """Single AI-proposed replacement MPN prior to DigiKey & compatibility verification."""

    mpn: str = Field(..., min_length=1, max_length=120)
    manufacturer: Optional[str] = Field(default=None, max_length=150)
    reason_suggested: str = Field(default="", max_length=800)
    key_advantages: list[str] = Field(default_factory=list)
    key_differences: list[str] = Field(default_factory=list)
    validation_checks: list[str] = Field(default_factory=list)
    confidence_note: str = ""


class AIGeneratedCandidateBatchSchema(BaseModel):
    """Structured batch returned by AI candidate generation."""

    summary: str = ""
    missing_original_specs: list[str] = Field(default_factory=list)
    general_engineering_warnings: list[str] = Field(default_factory=list)
    candidates: list[AISuggestedCandidateSchema] = Field(default_factory=list)


class VerifyReplaceRequest(BaseModel):
    """Explicit engineer-triggered Phase 9 AI replacement & verification request."""

    replacement_goal: Literal[
        "eol", "compliance", "cost_reduction", "risk_mitigation"
    ] = "eol"
    required_quantity: float = Field(default=1.0, gt=0, le=1000000)
    max_candidates: int = Field(default=5, ge=1, le=8)
    include_pcn: bool = False
    explicit_specs: dict[str, str] = Field(default_factory=dict)


class ParameterComparisonOut(BaseModel):
    """Deterministic unit-normalized comparison for a single component specification."""

    parameter_key: str
    display_name: str
    critical: bool
    rule_type: str
    status: Literal["MATCH", "PARTIAL_MATCH", "INCOMPATIBLE", "UNKNOWN"]
    original_value: Optional[str] = None
    candidate_value: Optional[str] = None
    original_normalized: Optional[str] = None
    candidate_normalized: Optional[str] = None
    explanation: str


class CandidateLifecycleOut(BaseModel):
    """Normalized DigiKey lifecycle and PCN verification summary (transient)."""

    lifecycle_status: str = "UNKNOWN"
    raw_product_status: Optional[str] = None
    raw_product_status_id: Optional[int] = None
    end_of_life_flag: Optional[bool] = None
    is_obsolete: Optional[bool] = None
    is_discontinued: Optional[bool] = None
    ncnr: Optional[bool] = None
    backorder_not_allowed: Optional[bool] = None
    lifecycle_conflict_detected: bool = False
    last_time_buy_date: Optional[str] = None
    end_of_life_date: Optional[str] = None
    last_ship_date: Optional[str] = None
    eol_evidence_available: bool = False
    pcn_status: Optional[str] = None
    pcn_message: Optional[str] = None
    is_obsolete_or_eol: bool = False


class CandidateProcurementOut(BaseModel):
    """Transient Phase 8C DigiKey procurement snapshot for a verified candidate."""

    digikey_product_number: Optional[str] = None
    stock_status: str = "UNKNOWN"
    available_stock: Optional[int] = None
    required_quantity: int = 1
    purchase_quantity: int = 1
    minimum_order_quantity: Optional[int] = None
    order_increment: Optional[int] = None
    selected_package_type: Optional[str] = None
    unit_price: Optional[str] = None
    extended_line_cost: Optional[str] = None
    currency: Optional[str] = None
    priced: bool = False
    rohs_status: Optional[str] = None
    datasheet_url: Optional[str] = None
    product_url: Optional[str] = None
    source_endpoint: Optional[str] = None
    inventory_freshness_note: Optional[str] = None
    retrieved_at: Optional[str] = None


class VerifiedReplacementCandidateOut(BaseModel):
    """Candidate card separating AI suggestion, Identity Verification, Deterministic Compatibility, Lifecycle, Stock & Cost."""

    candidate_key: str
    suggested_mpn: str
    suggested_manufacturer: Optional[str] = None
    verified_mpn: Optional[str] = None
    verified_manufacturer: Optional[str] = None
    product_description: Optional[str] = None
    package_type: Optional[str] = None
    category: str

    identity_status: CandidateIdentityStatus
    match_classification: Optional[str] = None
    identity_message: str
    source_provider: Optional[str] = None

    compatibility_classification: CompatibilityClassificationLiteral
    technical_compatibility_score: Optional[float] = None
    evidence_completeness_pct: float = 0.0
    matched_critical_count: int = 0
    total_critical_count: int = 0
    matched_optional_count: int = 0
    total_optional_count: int = 0
    is_drop_in_claim_blocked: bool = True

    ai_explanation: str = ""
    ai_advantages: list[str] = Field(default_factory=list)
    ai_differences: list[str] = Field(default_factory=list)

    critical_mismatches: list[str] = Field(default_factory=list)
    missing_critical_specs: list[str] = Field(default_factory=list)
    non_critical_differences: list[str] = Field(default_factory=list)
    engineering_checks_required: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    parameter_comparisons: list[ParameterComparisonOut] = Field(default_factory=list)

    lifecycle: CandidateLifecycleOut = Field(default_factory=CandidateLifecycleOut)
    procurement: CandidateProcurementOut = Field(default_factory=CandidateProcurementOut)

    rank: int = 999
    rank_tier: int = 6
    rank_reason: str = ""
    recommended_for_review: bool = False


class OriginalPartVerifiedSummaryOut(BaseModel):
    """Original component catalog summary + extracted engineering baseline."""

    part_id: str
    part_number: str
    manufacturer: Optional[str] = None
    description: Optional[str] = None
    category: str
    package_type: Optional[str] = None
    lifecycle_status: Optional[str] = None
    rohs_status: Optional[str] = None
    extracted_specs: dict[str, Optional[str]] = Field(default_factory=dict)
    missing_critical_specs: list[str] = Field(default_factory=list)
    original_digikey_verified: bool = False


class VerifyReplaceResponse(BaseModel):
    """Complete Phase 9 response combining AI candidate generation, DigiKey verification & deterministic compatibility."""

    original_part: OriginalPartVerifiedSummaryOut
    storage_mode: str = "TRANSIENT_ONLY_UNCONFIRMED"
    persisted_to_database: bool = False
    persisted_to_browser_storage: bool = False
    digikey_data_sent_to_gemini: bool = False
    ai_provider_status: str = "AVAILABLE"  # AVAILABLE | MALFORMED_RESPONSE | UNAVAILABLE | EMPTY
    ai_summary: str = ""
    ai_warnings: list[str] = Field(default_factory=list)
    top_candidate_mpn: Optional[str] = None
    candidates: list[VerifiedReplacementCandidateOut] = Field(default_factory=list)
    attribution_notice: str = (
        "Component availability, pricing, lifecycle, and parametric verification data sourced from DigiKey Product Information V4 (transient memory view; not persisted locally)."
    )
    limitations_notice: str = (
        "Engineering decision support only. Automated compatibility evaluates known documented specifications and never proves pinout, timing, or circuit-level drop-in equivalence."
    )


class HumanReplacementReviewRequest(BaseModel):
    """Human engineering review recording decision + limitation acknowledgment without persisting DigiKey product specs."""

    original_part_id: str
    candidate_mpn: str = Field(..., min_length=1, max_length=120)
    candidate_manufacturer: Optional[str] = Field(default=None, max_length=150)
    decision: Literal["approved", "rejected", "needs_testing"]
    acknowledged_limitations: bool = False
    comments: str = Field(default="", max_length=2000)
    identity_status: CandidateIdentityStatus = "AI_GENERATED_UNVERIFIED"
    compatibility_classification: CompatibilityClassificationLiteral = "INSUFFICIENT_INFORMATION"
    limitations_summary: list[str] = Field(default_factory=list)
    candidate_record_id: Optional[str] = None


class HumanReplacementReviewResponse(BaseModel):
    """Audit-logged human review result (no automatic BOM modification, no DigiKey persistence)."""

    audit_log_id: str
    original_part_id: str
    candidate_mpn: str
    candidate_manufacturer: Optional[str] = None
    decision: str
    action_taken: str
    acknowledged_limitations: bool
    bom_auto_modified: bool = False
    digikey_specs_persisted: bool = False
    reviewed_by: Optional[str] = None
    review_timestamp: datetime
    comments: Optional[str] = None
