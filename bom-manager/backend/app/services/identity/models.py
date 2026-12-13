from pydantic import BaseModel, Field
from typing import Optional, List


class VerifiedManufacturerIdentity(BaseModel):
    mapping_id: Optional[str] = None
    canonical_manufacturer: str
    raw_manufacturer: Optional[str] = None
    manufacturer_part_number: str
    verification_status: str = "VERIFIED"
    verification_evidence: Optional[str] = None
    mapping_source: str = "manufacturer_identity_mappings"


class ResolvedPartIdentity(BaseModel):
    original_part_number: str
    part_number_type: str  # MPN, IPN, CUSTOM, AMBIGUOUS, MISSING

    manufacturer_raw: str
    manufacturer_canonical: Optional[str] = None
    manufacturer_id: Optional[str] = None

    # If the original PN was an IPN, this will hold the VERIFIED mapped MPN.
    # If the original PN was an MPN, this is identical to original_part_number.
    manufacturer_part_number: Optional[str] = None

    resolution_status: str  # RESOLVED, REQUIRES_MPN_MAPPING, REQUIRES_MANUFACTURER_REVIEW, AMBIGUOUS, MISSING_DATA
    resolution_confidence: float = 0.0
    resolution_source: str  # e.g. "Direct", "part_number_mapping_table", "manufacturer_identity_mappings"

    parsed_oems: List[str] = Field(default_factory=list)
    parsed_distributors: List[str] = Field(default_factory=list)
    deduplicated_oems: List[str] = Field(default_factory=list)
    verified_identities: List[VerifiedManufacturerIdentity] = Field(default_factory=list)
    is_custom_component: bool = False
    custom_reason: Optional[str] = None
    block_reason: Optional[str] = None
