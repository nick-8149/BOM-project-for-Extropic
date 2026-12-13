"""
Transient DigiKey Product Information Analysis:
- Stock availability evaluation (IN_STOCK, OUT_OF_STOCK, INSUFFICIENT_STOCK, UNKNOWN)
- Packaging variation selection without double-counting overlapping stock
- Decimal-exact quantity break, MOQ, and order-increment pricing calculations
- Duplicate-safe BOM cost & shortage aggregation without persistent storage
"""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from .digikey_client import (
    DigiKeyParameter,
    DigiKeyProductData,
    DigiKeyProductVariation,
    sanitize_external_url,
)
from .models import PcnLookupResult

BOM_PRICING_DISCLAIMER = (
    "Estimated prices reflect non-binding DigiKey StandardPricing snapshots, may change "
    "at checkout, and may exclude GST, shipping, DigiReel fees, and customs/import duties."
)
KEYWORD_INVENTORY_DISCLAIMER = (
    "KeywordSearch inventory/pricing may reflect DigiKey server caching (up to 24 hours); "
    "not guaranteed real-time inventory."
)
PRODUCT_DETAILS_INVENTORY_DISCLAIMER = (
    "Live DigiKey ProductDetails snapshot (subject to order fulfillment verification at DigiKey)."
)


class StockAvailabilityStatus(str, Enum):
    IN_STOCK = "IN_STOCK"
    OUT_OF_STOCK = "OUT_OF_STOCK"
    INSUFFICIENT_STOCK = "INSUFFICIENT_STOCK"
    UNKNOWN = "UNKNOWN"


class PricingTierOut(BaseModel):
    break_quantity: int
    unit_price: str
    total_price: Optional[str] = None
    currency: str


class PackagingVariationSummary(BaseModel):
    digikey_product_number: Optional[str] = None
    package_type: Optional[str] = None
    available_stock: Optional[int] = None
    minimum_order_quantity: Optional[int] = None
    order_increment: Optional[int] = None
    standard_package: Optional[int] = None
    digireel_fee: Optional[str] = None
    pricing_tiers: List[PricingTierOut] = Field(default_factory=list)


class TransientProductEvaluation(BaseModel):
    group_key: str
    part_number: str
    manufacturer: Optional[str] = None
    manufacturer_part_number: Optional[str] = None
    digikey_product_number: Optional[str] = None
    product_description: Optional[str] = None
    detailed_description: Optional[str] = None

    bom_line_ids: List[str] = Field(default_factory=list)
    line_count: int = 1
    required_quantity: int = 0
    purchase_quantity: int = 0
    excess_quantity: int = 0
    quantity_missing: bool = False
    minimum_order_quantity: Optional[int] = None
    order_increment: Optional[int] = None
    minimum_order_adjusted: bool = False
    selected_package_type: Optional[str] = None
    digireel_fee: Optional[str] = None

    available_stock: Optional[int] = None
    stock_scope: str = "unknown"
    stock_status: StockAvailabilityStatus = StockAvailabilityStatus.UNKNOWN
    shortage_quantity: int = 0
    inventory_shared_across_variations: bool = False
    packaging_stock_note: Optional[str] = None

    unit_price: Optional[str] = None
    extended_line_cost: Optional[str] = None
    applied_break_quantity: Optional[int] = None
    currency: Optional[str] = None
    priced: bool = False

    lifecycle_status: Optional[str] = None
    raw_product_status: Optional[str] = None
    raw_product_status_id: Optional[int] = None
    end_of_life_flag: Optional[bool] = None
    is_obsolete: Optional[bool] = None
    is_discontinued: Optional[bool] = None
    ncnr: Optional[bool] = None
    backorder_not_allowed: Optional[bool] = None
    lifecycle_conflict_detected: bool = False
    eol_date: Optional[str] = None
    last_time_buy_date: Optional[str] = None
    last_ship_date: Optional[str] = None
    eol_announcement_date: Optional[str] = None
    discontinuation_date: Optional[str] = None
    eol_evidence_available: bool = False
    pcn_summary: Optional[PcnLookupResult] = None
    rohs_status: Optional[str] = None
    moisture_sensitivity_level: Optional[str] = None
    export_control_class_number: Optional[str] = None
    htsus_code: Optional[str] = None

    datasheet_url: Optional[str] = None
    product_url: Optional[str] = None

    parameters: List[DigiKeyParameter] = Field(default_factory=list)
    variations: List[PackagingVariationSummary] = Field(default_factory=list)

    # Provenance & transient risk breakdown
    source: str = "digikey"
    execution_type: str = "UNKNOWN"
    response_source_endpoint: Optional[str] = None
    is_guaranteed_realtime_inventory: bool = False
    inventory_freshness_note: Optional[str] = None
    retrieved_at: Optional[str] = None
    reason: Optional[str] = None
    transient_risk: Optional[Dict[str, Any]] = None


class TransientBOMProductReport(BaseModel):
    bom_id: str
    bom_name: str
    provider: str
    storage_mode: str = "TRANSIENT_ONLY_UNCONFIRMED"
    persisted_to_database: bool = False
    persisted_to_browser_storage: bool = False

    estimate_completeness: str = "UNAVAILABLE"  # COMPLETE | PARTIAL | UNAVAILABLE
    currency: Optional[str] = None
    mixed_currency_conflict: bool = False
    total_estimated_cost: Optional[str] = None

    total_line_items: int = 0
    unique_components: int = 0
    priced_components: int = 0
    unpriced_components: int = 0
    in_stock_components: int = 0
    out_of_stock_components: int = 0
    stock_shortage_components: int = 0
    unknown_availability_components: int = 0
    moq_adjusted_components: int = 0
    blocked_identities: int = 0
    failed_requests: int = 0
    actual_digikey_requests: int = 0
    historical_nexar_preserved_count: int = 0
    missing_quantity_components: int = 0

    total_required_quantity: int = 0
    total_purchase_quantity: int = 0
    total_excess_quantity: int = 0

    pricing_disclaimer: str = BOM_PRICING_DISCLAIMER
    provider_telemetry: Optional[Dict[str, Any]] = None
    items: List[TransientProductEvaluation] = Field(default_factory=list)


def _to_decimal(val: Any) -> Optional[Decimal]:
    if val is None or isinstance(val, bool):
        return None
    try:
        d = Decimal(str(val))
        if not d.is_finite():
            return None
        return d
    except (InvalidOperation, ValueError, TypeError):
        return None


def _format_money(val: Decimal) -> str:
    return f"{val.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"


def _format_unit_price(val: Decimal) -> str:
    # Preserve up to 4 fractional digits when DigiKey supplies sub-paisa/sub-cent break prices
    normalized = val.normalize()
    text = format(normalized, "f")
    if "." not in text:
        return f"{text}.00"
    decimals = len(text.split(".")[1])
    if decimals < 2:
        return f"{val.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"
    if decimals > 4:
        return f"{val.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)}"
    return text


def evaluate_stock_status(available_stock: Optional[int], purchase_quantity: int) -> Tuple[StockAvailabilityStatus, int]:
    """
    Compare available stock against required purchase quantity.
    Distinguishes missing stock (UNKNOWN) from explicit zero stock (OUT_OF_STOCK).
    Zero stock NEVER implies obsolescence.
    """
    if available_stock is None:
        return StockAvailabilityStatus.UNKNOWN, 0
    if available_stock <= 0:
        shortage = max(0, purchase_quantity)
        return StockAvailabilityStatus.OUT_OF_STOCK, shortage
    if purchase_quantity > available_stock:
        return StockAvailabilityStatus.INSUFFICIENT_STOCK, purchase_quantity - available_stock
    return StockAvailabilityStatus.IN_STOCK, 0


def compute_purchase_quantity(
    required_quantity: int,
    moq: Optional[int],
    order_increment: Optional[int],
) -> Tuple[int, int, bool]:
    """
    Compute actual purchase quantity enforcing MOQ and order increment cleanly.
    Returns (purchase_qty, excess_qty, adjusted_flag).
    """
    req = max(0, int(required_quantity))
    if req == 0:
        return 0, 0, False

    qty = req
    if moq is not None and moq >= 1 and qty < moq:
        qty = moq

    if order_increment is not None and order_increment > 1:
        qty = ((qty + order_increment - 1) // order_increment) * order_increment
        if moq is not None and moq >= 1 and qty < moq:
            # Ensure MOQ floor holds even if increment divides slightly below MOQ
            steps = ((moq + order_increment - 1) // order_increment)
            qty = steps * order_increment

    excess = max(0, qty - req)
    return qty, excess, qty > req


def select_variation_and_pricing(
    product: DigiKeyProductData,
    required_quantity: int,
    preferred_variation_dkpn: Optional[str] = None,
) -> Tuple[Optional[DigiKeyProductVariation], Optional[int], str, int, int, Optional[int], Optional[int], bool, Optional[Decimal], Optional[int], Optional[Decimal]]:
    """
    Select a single packaging variation cleanly (avoiding double-counting overlapping stock),
    compute MOQ/order-increment-adjusted purchase quantity, and choose the exact Decimal
    quantity-break unit price.

    Returns:
        (selected_var, available_stock, stock_scope, purchase_qty, excess_qty,
         moq, order_increment, adjusted, unit_price, applied_break, digireel_fee)
    """
    variations = list(product.variations or [])
    selected: Optional[DigiKeyProductVariation] = None

    if variations:
        if preferred_variation_dkpn:
            pref_clean = preferred_variation_dkpn.strip().lower()
            for var in variations:
                if (var.digikey_product_number or "").strip().lower() == pref_clean:
                    selected = var
                    break

        if selected is None:
            # Prefer non-DigiReel standard packaging that can supply required quantity,
            # or else has pricing tiers, avoiding arbitrary DigiReel fee penalties when possible.
            def _var_rank(v: DigiKeyProductVariation) -> Tuple[int, int, int, int]:
                pkg_lower = (v.package_type or "").lower()
                is_reel_fee = 1 if ("digireel" in pkg_lower or (v.digireel_fee or 0) > 0) else 0
                has_pricing = 0 if v.standard_pricing else 1
                stock = v.quantity_available_for_package_type
                can_cover = 0 if (stock is not None and stock >= required_quantity > 0) else (1 if (stock or 0) > 0 else 2)
                moq_val = v.minimum_order_quantity if v.minimum_order_quantity and v.minimum_order_quantity > 0 else 1
                return (is_reel_fee, can_cover, has_pricing, moq_val)

            selected = min(variations, key=_var_rank)

    moq = selected.minimum_order_quantity if selected else None
    increment = selected.order_increment if selected else None
    purchase_qty, excess_qty, adjusted = compute_purchase_quantity(required_quantity, moq, increment)

    # Stock resolution without double-counting overlapping Cut Tape / Tape & Reel variations
    available_stock: Optional[int] = None
    stock_scope = "unknown"
    if selected is not None and selected.quantity_available_for_package_type is not None:
        available_stock = selected.quantity_available_for_package_type
        stock_scope = "variation_specific"
    elif product.stock_quantity is not None:
        available_stock = product.stock_quantity
        stock_scope = "top_level"

    # Decimal pricing tier resolution (preserve unit price even when BOM quantity is missing)
    selected_unit_price: Optional[Decimal] = None
    applied_break: Optional[int] = None
    if selected is not None and selected.standard_pricing:
        valid_tiers = [
            (t.break_quantity, _to_decimal(t.unit_price))
            for t in selected.standard_pricing
            if t.break_quantity is not None and t.break_quantity >= 1 and _to_decimal(t.unit_price) is not None
        ]
        valid_tiers.sort(key=lambda pair: pair[0])
        if valid_tiers:
            if purchase_qty > 0:
                for bq, price in valid_tiers:
                    if bq <= purchase_qty:
                        selected_unit_price = price
                        applied_break = bq
                    else:
                        break
            else:
                # Missing BOM quantity: expose starting / MOQ unit price without assuming qty=1
                ref_floor = moq if (moq is not None and moq >= 1) else 1
                selected_unit_price = valid_tiers[0][1]
                applied_break = valid_tiers[0][0]
                for bq, price in valid_tiers:
                    if bq <= ref_floor:
                        selected_unit_price = price
                        applied_break = bq
                    else:
                        break

    if selected_unit_price is None and product.unit_price is not None:
        # Only use top-level UnitPrice when no variation pricing schedule applies
        if selected is None or not selected.standard_pricing:
            selected_unit_price = _to_decimal(product.unit_price)
            applied_break = 1 if selected_unit_price is not None else None

    reel_fee = _to_decimal(selected.digireel_fee) if (selected and selected.digireel_fee is not None) else None

    return (
        selected,
        available_stock,
        stock_scope,
        purchase_qty,
        excess_qty,
        moq,
        increment,
        adjusted,
        selected_unit_price,
        applied_break,
        reel_fee,
    )


def evaluate_product_for_quantity(
    product: DigiKeyProductData,
    *,
    group_key: str,
    part_number: str,
    required_quantity: float,
    bom_line_ids: Optional[List[str]] = None,
    execution_type: str = "ACTUAL_DIGIKEY_REQUEST",
    preferred_variation_dkpn: Optional[str] = None,
    transient_risk: Optional[Dict[str, Any]] = None,
    pcn_summary: Optional[PcnLookupResult] = None,
    quantity_missing: bool = False,
) -> TransientProductEvaluation:
    """Build complete transient product, stock, pricing, and technical spec view for one component."""
    if quantity_missing:
        req_int = 0
    else:
        req_dec = _to_decimal(required_quantity)
        req_int = max(0, int(math.ceil(req_dec))) if req_dec is not None else 0

    (
        selected,
        available_stock,
        stock_scope,
        purchase_qty,
        excess_qty,
        moq,
        increment,
        adjusted,
        unit_price,
        applied_break,
        reel_fee,
    ) = select_variation_and_pricing(
        product,
        required_quantity=req_int,
        preferred_variation_dkpn=preferred_variation_dkpn,
    )

    stock_status, shortage_qty = evaluate_stock_status(available_stock, purchase_qty)

    currency = (product.currency or "").strip().upper() or None
    extended_cost_str: Optional[str] = None
    unit_price_str: Optional[str] = None
    priced = False
    if unit_price is not None and currency:
        unit_price_str = _format_unit_price(unit_price)
        if not quantity_missing and purchase_qty > 0:
            ext = (Decimal(purchase_qty) * unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            extended_cost_str = _format_money(ext)
            priced = True

    var_stocks = [v.quantity_available_for_package_type for v in (product.variations or []) if v.quantity_available_for_package_type is not None]
    positive_stocks = [s for s in var_stocks if s > 0]
    shared_inv = len(positive_stocks) > 1 and len(set(positive_stocks)) < len(positive_stocks)
    pkg_stock_note = (
        "DigiKey stock is reported per packaging option from a shared reel/warehouse pool; do not sum variation stock quantities."
        if shared_inv
        else None
    )

    var_summaries: List[PackagingVariationSummary] = []
    for var in product.variations or []:
        tiers_out: List[PricingTierOut] = []
        for t in var.standard_pricing or []:
            up = _to_decimal(t.unit_price)
            tp = _to_decimal(t.total_price)
            if t.break_quantity is not None and up is not None:
                tiers_out.append(
                    PricingTierOut(
                        break_quantity=t.break_quantity,
                        unit_price=_format_unit_price(up),
                        total_price=_format_money(tp) if tp is not None else None,
                        currency=currency or "INR",
                    )
                )
        rf = _to_decimal(var.digireel_fee)
        var_summaries.append(
            PackagingVariationSummary(
                digikey_product_number=var.digikey_product_number,
                package_type=var.package_type,
                available_stock=var.quantity_available_for_package_type,
                minimum_order_quantity=var.minimum_order_quantity,
                order_increment=var.order_increment,
                standard_package=var.standard_package,
                digireel_fee=_format_money(rf) if rf is not None else None,
                pricing_tiers=tiers_out,
            )
        )

    inv_note = (
        PRODUCT_DETAILS_INVENTORY_DISCLAIMER
        if product.is_guaranteed_realtime_inventory
        else KEYWORD_INVENTORY_DISCLAIMER
    )

    return TransientProductEvaluation(
        group_key=group_key,
        part_number=part_number,
        manufacturer=product.canonical_manufacturer or product.manufacturer,
        manufacturer_part_number=product.matched_mpn,
        digikey_product_number=(
            selected.digikey_product_number if selected and selected.digikey_product_number else product.digikey_product_number
        ),
        product_description=product.product_description,
        detailed_description=product.detailed_description,
        bom_line_ids=bom_line_ids or [],
        line_count=len(bom_line_ids) if bom_line_ids else 1,
        required_quantity=req_int,
        purchase_quantity=purchase_qty,
        excess_quantity=excess_qty,
        minimum_order_quantity=moq,
        order_increment=increment,
        minimum_order_adjusted=adjusted,
        selected_package_type=selected.package_type if selected else None,
        digireel_fee=_format_money(reel_fee) if reel_fee is not None else None,
        available_stock=available_stock,
        stock_scope=stock_scope,
        stock_status=stock_status,
        shortage_quantity=shortage_qty,
        inventory_shared_across_variations=shared_inv,
        packaging_stock_note=pkg_stock_note,
        unit_price=unit_price_str,
        extended_line_cost=extended_cost_str,
        applied_break_quantity=applied_break,
        currency=currency,
        priced=priced,
        quantity_missing=quantity_missing,
        lifecycle_status=product.normalized_lifecycle.value,
        raw_product_status=product.raw_product_status,
        raw_product_status_id=product.raw_product_status_id,
        end_of_life_flag=product.end_of_life_flag,
        is_obsolete=(
            True
            if product.normalized_lifecycle.value == "OBSOLETE"
            else (False if product.normalized_lifecycle.value in {"ACTIVE", "NRND", "EOL"} else None)
        ),
        is_discontinued=product.discontinued_flag,
        ncnr=product.ncnr,
        backorder_not_allowed=product.backorder_not_allowed,
        lifecycle_conflict_detected=product.lifecycle_conflict_detected,
        eol_date=product.eol_date.isoformat() if product.eol_date else None,
        last_time_buy_date=product.last_time_buy_date.isoformat() if product.last_time_buy_date else None,
        last_ship_date=product.last_ship_date.isoformat() if product.last_ship_date else None,
        eol_announcement_date=product.eol_announcement_date.isoformat() if product.eol_announcement_date else None,
        discontinuation_date=product.discontinuation_date.isoformat() if product.discontinuation_date else None,
        eol_evidence_available=product.eol_evidence_available,
        pcn_summary=pcn_summary,
        rohs_status=product.rohs_status,
        moisture_sensitivity_level=product.moisture_sensitivity_level,
        export_control_class_number=product.export_control_class_number,
        htsus_code=product.htsus_code,
        datasheet_url=sanitize_external_url(product.datasheet_url),
        product_url=sanitize_external_url(product.product_url),
        parameters=list(product.parameters or []),
        variations=var_summaries,
        source=product.source or "digikey",
        execution_type=execution_type,
        response_source_endpoint=product.response_source_endpoint,
        is_guaranteed_realtime_inventory=product.is_guaranteed_realtime_inventory,
        inventory_freshness_note=inv_note,
        retrieved_at=product.retrieved_at.isoformat() if product.retrieved_at else None,
        reason=(
            f"{product.match_reason} | BOM quantity missing — line not priced (not assumed as 1)."
            if quantity_missing and product.match_reason
            else ("BOM quantity missing — line not priced (not assumed as 1)." if quantity_missing else product.match_reason)
        ),
        transient_risk=transient_risk,
    )


def aggregate_bom_cost_report(
    *,
    bom_id: str,
    bom_name: str,
    provider: str,
    total_line_items: int,
    evaluations: List[TransientProductEvaluation],
    blocked_identities: int = 0,
    failed_requests: int = 0,
    actual_digikey_requests: int = 0,
    historical_nexar_preserved_count: int = 0,
    provider_telemetry: Optional[Dict[str, Any]] = None,
) -> TransientBOMProductReport:
    """Aggregate deduplicated line evaluations into complete vs partial BOM cost totals safely."""
    total_cost = Decimal("0.00")
    currencies_seen = set()
    priced_count = 0
    unpriced_count = 0
    in_stock = 0
    out_of_stock = 0
    shortage_count = 0
    unknown_avail = 0
    moq_adjusted = 0
    total_req = 0
    total_purch = 0
    total_excess = 0
    missing_qty_count = 0

    for item in evaluations:
        if item.quantity_missing:
            missing_qty_count += 1
        total_req += item.required_quantity
        total_purch += item.purchase_quantity
        total_excess += item.excess_quantity
        if item.minimum_order_adjusted:
            moq_adjusted += 1

        if item.stock_status == StockAvailabilityStatus.IN_STOCK:
            in_stock += 1
        elif item.stock_status == StockAvailabilityStatus.OUT_OF_STOCK:
            out_of_stock += 1
            shortage_count += 1
        elif item.stock_status == StockAvailabilityStatus.INSUFFICIENT_STOCK:
            shortage_count += 1
        else:
            unknown_avail += 1

        if item.priced and item.extended_line_cost is not None and item.currency:
            priced_count += 1
            currencies_seen.add(item.currency)
            total_cost += Decimal(item.extended_line_cost)
        else:
            unpriced_count += 1

    mixed_currency = len(currencies_seen) > 1
    report_currency = next(iter(currencies_seen)) if len(currencies_seen) == 1 else None
    total_cost_str = _format_money(total_cost) if (priced_count > 0 and not mixed_currency) else None

    if priced_count == 0 or mixed_currency:
        completeness = "UNAVAILABLE"
    elif unpriced_count == 0 and missing_qty_count == 0 and len(evaluations) > 0:
        completeness = "COMPLETE"
    else:
        completeness = "PARTIAL"

    return TransientBOMProductReport(
        bom_id=bom_id,
        bom_name=bom_name,
        provider=provider,
        estimate_completeness=completeness,
        currency=report_currency,
        mixed_currency_conflict=mixed_currency,
        total_estimated_cost=total_cost_str,
        total_line_items=total_line_items,
        unique_components=len(evaluations),
        priced_components=priced_count,
        unpriced_components=unpriced_count,
        in_stock_components=in_stock,
        out_of_stock_components=out_of_stock,
        stock_shortage_components=shortage_count,
        unknown_availability_components=unknown_avail,
        moq_adjusted_components=moq_adjusted,
        blocked_identities=blocked_identities,
        failed_requests=failed_requests,
        actual_digikey_requests=actual_digikey_requests,
        historical_nexar_preserved_count=historical_nexar_preserved_count,
        missing_quantity_components=missing_qty_count,
        total_required_quantity=total_req,
        total_purchase_quantity=total_purch,
        total_excess_quantity=total_excess,
        provider_telemetry=provider_telemetry,
        items=evaluations,
    )
