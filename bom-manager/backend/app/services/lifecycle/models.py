from enum import Enum
from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime


class NormalizedLifecycle(str, Enum):
    ACTIVE = "ACTIVE"
    NRND = "NRND"
    EOL = "EOL"
    OBSOLETE = "OBSOLETE"
    UNKNOWN = "UNKNOWN"


class MatchClassification(str, Enum):
    EXACT_MATCH = "EXACT_MATCH"
    VERIFIED_ALIAS = "VERIFIED_ALIAS"
    CLOSE_MATCH = "CLOSE_MATCH"
    NO_MATCH = "NO_MATCH"


class FreshnessStatus(str, Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    EXPIRED = "EXPIRED"
    HISTORICAL = "HISTORICAL"
    UNKNOWN = "UNKNOWN"


class PcnNotificationCategory(str, Enum):
    PRODUCT_CHANGE = "PRODUCT_CHANGE"
    PRODUCT_DISCONTINUATION = "PRODUCT_DISCONTINUATION"
    MANUFACTURING_PROCESS_CHANGE = "MANUFACTURING_PROCESS_CHANGE"
    PACKAGING_CHANGE = "PACKAGING_CHANGE"
    MATERIAL_CHANGE = "MATERIAL_CHANGE"
    MANUFACTURING_LOCATION_CHANGE = "MANUFACTURING_LOCATION_CHANGE"
    DATASHEET_CHANGE = "DATASHEET_CHANGE"
    OTHER = "OTHER"


class ProviderChangeNotification(BaseModel):
    notification_id: Optional[str] = None
    notification_type: PcnNotificationCategory = PcnNotificationCategory.OTHER
    raw_notification_type: Optional[str] = None
    manufacturer: Optional[str] = None
    affected_mpn: Optional[str] = None
    digikey_part_number: Optional[str] = None
    publication_date: Optional[datetime] = None
    effective_date: Optional[datetime] = None
    last_time_buy_date: Optional[datetime] = None
    last_shipment_date: Optional[datetime] = None
    description: Optional[str] = None
    notification_url: Optional[str] = None
    source_provider: str = "digikey"
    retrieved_at: datetime
    verification_status: str = "VERIFIED"


class PcnLookupResult(BaseModel):
    status: str  # SUPPORTED_AVAILABLE | NONE_FOUND | UNSUPPORTED_SUBSCRIPTION | IDENTITY_MISMATCH | UNAVAILABLE
    message: str
    notifications: List[ProviderChangeNotification] = Field(default_factory=list)
    subscription_confirmed: bool = False
    source_provider: str = "digikey"
    retrieved_at: Optional[datetime] = None


class LifecycleData(BaseModel):
    manufacturer: str
    manufacturer_part_number: str

    lifecycle_status: Optional[str] = None
    product_status: Optional[str] = None

    is_obsolete: Optional[bool] = None
    is_discontinued: Optional[bool] = None

    end_of_life_date: Optional[datetime] = None
    last_time_buy_date: Optional[datetime] = None
    last_ship_date: Optional[datetime] = None
    eol_announcement_date: Optional[datetime] = None
    discontinuation_date: Optional[datetime] = None
    eol_evidence_available: bool = False
    ncnr: Optional[bool] = None
    backorder_not_allowed: Optional[bool] = None
    lifecycle_conflict_detected: bool = False

    availability_status: Optional[str] = None
    match_type: Optional[str] = None
    stock_quantity: Optional[int] = None
    unit_price: Optional[float] = None
    currency: Optional[str] = None
    datasheet_url: Optional[str] = None
    product_url: Optional[str] = None
    rohs_status: Optional[str] = None

    source: str
    retrieved_at: datetime

    # Provider-neutral freshness & retention metadata (orthogonal to lifecycle_status)
    freshness_status: Optional[str] = None
    is_cached: Optional[bool] = None
    refresh_required: Optional[bool] = None
    retention_policy: Optional[str] = None
