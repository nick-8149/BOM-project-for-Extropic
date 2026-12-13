from pydantic import BaseModel, Field
from typing import Literal, List, Optional


class IdentityResolutionSummary(BaseModel):
    total_rows: int
    total_mpns: int
    total_ipns: int
    total_custom: int = 0
    resolved: int
    requires_mpn_mapping: int
    ambiguous: int
    missing_data: int
    requires_manufacturer_review: int


class ManufacturerCandidate(BaseModel):
    raw: str
    canonical: Optional[str]
    status: Literal["CONFIRMED_ALIAS", "POSSIBLE_ALIAS", "DISTINCT"]
    ambiguity_reason: Optional[str] = None
    candidate_mapping_id: Optional[str] = None
    candidate_mpn: Optional[str] = None
    verification_status: Optional[str] = None
    match_classification: Optional[str] = None
    verification_evidence: Optional[str] = None
    decision_action: Optional[str] = None
    eligible_for_provider_check: bool = True


class VerifiedManufacturerIdentityOut(BaseModel):
    mapping_id: Optional[str] = None
    canonical_manufacturer: str
    raw_manufacturer: Optional[str] = None
    manufacturer_part_number: str
    verification_status: str
    verification_evidence: Optional[str] = None
    mapping_source: str


class IdentityResolutionRecord(BaseModel):
    id: str
    internal_part_number: Optional[str]
    manufacturer_raw: Optional[str]
    manufacturers: List[ManufacturerCandidate]
    distributors: List[str] = Field(default_factory=list)

    part_classification: Literal["IPN", "MPN", "CUSTOM", "UNKNOWN"]
    manufacturer_part_number: Optional[str]

    resolution_status: Literal[
        "RESOLVED",
        "REQUIRES_MPN_MAPPING",
        "AMBIGUOUS",
        "MISSING_DATA",
        "REQUIRES_MANUFACTURER_REVIEW",
    ]

    verification_status: Optional[Literal["DRAFT", "VERIFIED", "REJECTED"]]
    mapping_id: Optional[str]
    proposed_mpn: Optional[str] = None
    mapping_notes: Optional[str] = None
    mapping_source: Optional[str] = None
    description: Optional[str] = None
    suggested_mpn_clue: Optional[str] = None
    clue_raw: Optional[str] = None
    clue_classification: Optional[str] = None
    clue_extraction_reason: Optional[str] = None
    clue_requires_suffix_review: bool = False
    clue_evidence_requirements: List[str] = Field(default_factory=list)
    canonical_manufacturer: Optional[str] = None
    bom_id: Optional[str] = None
    bom_name: Optional[str] = None

    verified_manufacturer_count: int = 0
    verified_identities: List[VerifiedManufacturerIdentityOut] = Field(default_factory=list)

    lifecycle_lookup_allowed: bool
    lifecycle_block_reason: Optional[str]


class IdentityResolutionListResponse(BaseModel):
    items: List[IdentityResolutionRecord]
    total: int
    page: int
    page_size: int
    has_next: bool


class ManufacturerVerifyRequest(BaseModel):
    raw_manufacturer: str
    canonical_manufacturer: Optional[str] = None
    proposed_mpn: Optional[str] = None


class ManufacturerProviderCandidateItem(BaseModel):
    candidate_mpn: Optional[str] = None
    candidate_manufacturer: Optional[str] = None
    canonical_manufacturer: Optional[str] = None
    match_classification: str
    match_reason: str
    digikey_product_number: Optional[str] = None
    product_description: Optional[str] = None
    lifecycle_status: Optional[str] = None
    rohs_status: Optional[str] = None
    requires_alias_review: bool = False


class ManufacturerVerifyResponse(BaseModel):
    bom_item_id: str
    original_part_number: str
    selected_manufacturer: str
    canonical_manufacturer: str
    queried_mpn: str
    verification_outcome: str  # EXACT_MATCH | VERIFIED_ALIAS | MULTIPLE_CANDIDATES | ACQUISITION_REVIEW_REQUIRED | PARTIAL_MPN_MATCH_ONLY | MANUFACTURER_MISMATCH | NO_MATCH | BLOCKED_OFFLINE | PROVIDER_ERROR
    auto_approved: bool = False
    persisted_to_database: bool = False
    existing_mapping_status: Optional[str] = None
    is_clue_discovery: bool = False
    clue_classification: Optional[str] = None
    clue_search_note: Optional[str] = None
    reason: str
    candidates: List[ManufacturerProviderCandidateItem] = Field(default_factory=list)


class ManufacturerDecisionRequest(BaseModel):
    raw_manufacturer: str
    canonical_manufacturer: Optional[str] = None
    manufacturer_part_number: Optional[str] = None
    action: Literal["ACCEPT", "REJECT", "UNRESOLVED", "REQUEST_COMPANY_DOCS"]
    verification_evidence: Optional[str] = None
    match_classification: Optional[str] = None
    save_as_draft: bool = False


class ManufacturerDecisionResponse(BaseModel):
    mapping_id: str
    internal_part_number: str
    canonical_manufacturer: str
    manufacturer_part_number: str
    verification_status: str
    decision_action: str
    verification_evidence: Optional[str] = None
    persisted_table: str = "manufacturer_identity_mappings"
    message: str
