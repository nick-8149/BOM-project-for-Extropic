"""
DigiKey LifecycleProvider adapter integrating DigiKeyClient with the
provider-independent LifecycleProvider abstraction.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from .digikey_client import DigiKeyClient, DigiKeyProductData
from .models import LifecycleData, MatchClassification, NormalizedLifecycle, PcnLookupResult
from .provider import LifecycleProvider

logger = logging.getLogger(__name__)


class DigiKeyLifecycleProvider(LifecycleProvider):
    """LifecycleProvider adapter backed by DigiKey Product Information V4 API."""

    def __init__(self, client: Optional[DigiKeyClient] = None):
        self._client = client or DigiKeyClient()
        self.last_product_data: Optional[DigiKeyProductData] = None

    @property
    def source_name(self) -> str:
        return "digikey"

    @property
    def client(self) -> DigiKeyClient:
        return self._client

    async def aclose(self) -> None:
        await self._client.aclose()

    def _to_lifecycle_data(
        self,
        product: DigiKeyProductData,
        fallback_manufacturer: str,
        fallback_mpn: str,
    ) -> LifecycleData:
        normalized = product.normalized_lifecycle

        if normalized == NormalizedLifecycle.OBSOLETE:
            is_obsolete: Optional[bool] = True
        elif normalized in (
            NormalizedLifecycle.ACTIVE,
            NormalizedLifecycle.NRND,
            NormalizedLifecycle.EOL,
        ):
            is_obsolete = False
        else:
            is_obsolete = None

        if product.stock_quantity is not None:
            availability_status = "In Stock" if product.stock_quantity > 0 else "Out of Stock"
        else:
            availability_status = "Unknown"

        return LifecycleData(
            manufacturer=product.canonical_manufacturer or product.manufacturer or fallback_manufacturer,
            manufacturer_part_number=product.matched_mpn or fallback_mpn,
            lifecycle_status=normalized.value,
            product_status=product.raw_product_status,
            is_obsolete=is_obsolete,
            is_discontinued=product.discontinued_flag,
            end_of_life_date=product.eol_date,
            last_time_buy_date=product.last_time_buy_date,
            last_ship_date=product.last_ship_date,
            eol_announcement_date=product.eol_announcement_date,
            discontinuation_date=product.discontinuation_date,
            eol_evidence_available=product.eol_evidence_available,
            ncnr=product.ncnr,
            backorder_not_allowed=product.backorder_not_allowed,
            lifecycle_conflict_detected=product.lifecycle_conflict_detected,
            availability_status=availability_status,
            match_type=product.match_classification.value,
            stock_quantity=product.stock_quantity,
            unit_price=product.unit_price,
            currency=product.currency,
            datasheet_url=product.datasheet_url,
            product_url=product.product_url,
            rohs_status=product.rohs_status,
            source=self.source_name,
            retrieved_at=product.retrieved_at or datetime.now(timezone.utc),
        )

    async def lookup_detailed(
        self,
        manufacturer: str,
        manufacturer_part_number: str,
        verified_aliases: Optional[Iterable[str]] = None,
    ) -> Optional[DigiKeyProductData]:
        """
        Lookup and verify a component via DigiKey Keyword Search V4,
        returning full typed DigiKeyProductData only for EXACT_MATCH or VERIFIED_ALIAS.
        """
        self.last_product_data = None
        result = await self._client.search_keyword(
            mpn=manufacturer_part_number,
            manufacturer=manufacturer,
            verified_aliases=verified_aliases,
        )
        if result is None:
            logger.info(
                "DigiKey found no candidates for %s / %s",
                manufacturer,
                manufacturer_part_number,
            )
            return None

        if result.match_classification not in (
            MatchClassification.EXACT_MATCH,
            MatchClassification.VERIFIED_ALIAS,
        ):
            logger.warning(
                "DigiKey match rejected (%s) for %s / %s: %s",
                result.match_classification.value,
                manufacturer,
                manufacturer_part_number,
                result.match_reason,
            )
            return None

        self.last_product_data = result
        return result

    async def lookup_candidates(
        self,
        manufacturer: str,
        manufacturer_part_number: str,
        verified_aliases: Optional[Iterable[Any]] = None,
        limit: int = 10,
    ) -> list[DigiKeyProductData]:
        """Return all deduplicated candidate evaluations for manufacturer-specific review."""
        return await self._client.search_keyword_candidates(
            mpn=manufacturer_part_number,
            manufacturer=manufacturer,
            limit=limit,
            verified_aliases=verified_aliases,
        )

    async def lookup_product_details(
        self,
        product_number: str,
        manufacturer: str,
        target_mpn: str,
        verified_aliases: Optional[Iterable[str]] = None,
    ) -> Optional[DigiKeyProductData]:
        """
        Explicit single-component Product Details V4 lookup enforcing strict
        EXACT_MATCH or VERIFIED_ALIAS verification.
        """
        self.last_product_data = None
        result = await self._client.get_product_details(
            product_number=product_number,
            target_mpn=target_mpn,
            manufacturer=manufacturer,
            verified_aliases=verified_aliases,
        )
        if result is None:
            return None
        if result.match_classification not in (
            MatchClassification.EXACT_MATCH,
            MatchClassification.VERIFIED_ALIAS,
        ):
            logger.warning(
                "DigiKey ProductDetails match rejected (%s) for %s / %s: %s",
                result.match_classification.value,
                manufacturer,
                target_mpn,
                result.match_reason,
            )
            return None
        self.last_product_data = result
        return result

    async def lookup_pcns(
        self,
        product_number: str,
        *,
        expected_mpn: Optional[str] = None,
        expected_manufacturer: Optional[str] = None,
        require_confirmed_subscription: bool = True,
    ) -> PcnLookupResult:
        """Explicit on-demand PCN lookup enforcing subscription gate and part-number verification."""
        return await self._client.get_product_change_notifications(
            product_number=product_number,
            expected_mpn=expected_mpn,
            expected_manufacturer=expected_manufacturer,
            require_confirmed_subscription=require_confirmed_subscription,
        )

    async def lookup(
        self,
        manufacturer: str,
        manufacturer_part_number: str,
        verified_aliases: Optional[Iterable[str]] = None,
    ) -> Optional[LifecycleData]:
        """
        Retrieve normalized LifecycleData for an exactly verified component identity.
        Returns None for missing parts, mismatched manufacturers, close variants, or ambiguity.
        """
        verified = await self.lookup_detailed(
            manufacturer=manufacturer,
            manufacturer_part_number=manufacturer_part_number,
            verified_aliases=verified_aliases,
        )
        if verified is None:
            return None

        return self._to_lifecycle_data(
            product=verified,
            fallback_manufacturer=manufacturer,
            fallback_mpn=manufacturer_part_number,
        )
