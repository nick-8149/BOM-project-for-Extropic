"""
Phase 2 Standalone DigiKey Product Information V4 Connection Test.

Manually executable script only. Never executes on import, startup, or pytest.
Budget:
  - Maximum 1 OAuth2 token POST request
  - Maximum 1 Keyword Search POST request (Keywords="LM358P", Limit=5)
  - Zero automatic retries
  - Zero database modifications
  - Zero credential or token logging/persistence
"""

import asyncio
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

import httpx

BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

DIGIKEY_TOKEN_URL = "https://api.digikey.com/v1/oauth2/token"
DIGIKEY_KEYWORD_SEARCH_URL = "https://api.digikey.com/products/v4/search/keyword"

TARGET_MPN = "LM358P"
TARGET_MANUFACTURER = "Texas Instruments"
REQUEST_TIMEOUT_SECONDS = 20.0


def _norm(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"[^A-Z0-9]", "", str(val).upper())


def _classify_http_error(status_code: int) -> str:
    if status_code == 400:
        return "HTTP_400_INVALID_REQUEST"
    if status_code == 401:
        return "HTTP_401_AUTHENTICATION_FAILURE"
    if status_code == 403:
        return "HTTP_403_ACCESS_OR_PERMISSION_FAILURE"
    if status_code == 404:
        return "HTTP_404_RESOURCE_NOT_FOUND"
    if status_code == 429:
        return "HTTP_429_RATE_LIMIT_EXCEEDED"
    if 500 <= status_code < 600:
        return f"HTTP_{status_code}_SERVER_SIDE_FAILURE"
    return f"HTTP_{status_code}_UNEXPECTED_STATUS"


def _sanitize_error_body(resp: httpx.Response) -> Dict[str, Any]:
    try:
        body = resp.json()
        if isinstance(body, dict):
            return {
                k: body.get(k)
                for k in ("type", "title", "status", "detail", "error", "error_description", "ErrorMessage")
                if k in body
            }
    except Exception:
        pass
    text = (resp.text or "").strip()
    return {"raw_preview": text[:300]}


def _extract_rate_limit_headers(headers: httpx.Headers) -> Dict[str, Any]:
    rl: Dict[str, Any] = {}
    for k, v in headers.items():
        kl = k.lower()
        if "ratelimit" in kl or "rate-limit" in kl or kl == "retry-after":
            rl[k] = v
    return rl


def _inspect_field(obj: Any, path: str, value: Any, present: bool) -> Dict[str, Any]:
    if not present:
        return {
            "presence": "NOT_RETURNED_BY_API",
            "json_path": path,
            "data_type": None,
            "sample_or_summary": None,
        }
    is_empty = value is None or value == "" or (isinstance(value, (list, dict)) and len(value) == 0)
    summary: Any
    if isinstance(value, list):
        summary = f"list(len={len(value)})"
    elif isinstance(value, dict):
        summary = f"dict(keys={list(value.keys())})"
    else:
        summary = value
    return {
        "presence": "PRESENT_NULL_OR_EMPTY" if is_empty else "PRESENT_WITH_VALID_VALUE",
        "json_path": path,
        "data_type": type(value).__name__,
        "sample_or_summary": summary,
    }


def _get_nested(d: Dict[str, Any], *keys: str) -> Tuple[bool, Any]:
    curr: Any = d
    for k in keys:
        if not isinstance(curr, dict) or k not in curr:
            return False, None
        curr = curr[k]
    return True, curr


def _analyze_product_fields(product: Dict[str, Any], top_level_keys: List[str], root_data: Dict[str, Any]) -> Dict[str, Any]:
    fields: Dict[str, Any] = {}

    # Manufacturer name & ID
    p_mfr_name, v_mfr_name = _get_nested(product, "Manufacturer", "Name")
    fields["manufacturer_name"] = _inspect_field(product, "Products[i].Manufacturer.Name", v_mfr_name, p_mfr_name)

    p_mfr_id, v_mfr_id = _get_nested(product, "Manufacturer", "Id")
    fields["manufacturer_id"] = _inspect_field(product, "Products[i].Manufacturer.Id", v_mfr_id, p_mfr_id)

    # MPN
    p_mpn, v_mpn = _get_nested(product, "ManufacturerProductNumber")
    fields["manufacturer_product_number"] = _inspect_field(product, "Products[i].ManufacturerProductNumber", v_mpn, p_mpn)

    # DigiKey Part Number (check Product-level and ProductVariations[0])
    p_dkpn, v_dkpn = _get_nested(product, "DigiKeyProductNumber")
    if p_dkpn:
        fields["digikey_product_number"] = _inspect_field(product, "Products[i].DigiKeyProductNumber", v_dkpn, True)
    else:
        vars_list = product.get("ProductVariations")
        if isinstance(vars_list, list) and len(vars_list) > 0 and isinstance(vars_list[0], dict) and "DigiKeyProductNumber" in vars_list[0]:
            fields["digikey_product_number"] = _inspect_field(
                product,
                "Products[i].ProductVariations[0].DigiKeyProductNumber",
                vars_list[0].get("DigiKeyProductNumber"),
                True,
            )
        else:
            fields["digikey_product_number"] = _inspect_field(product, "Products[i].DigiKeyProductNumber / ProductVariations[].DigiKeyProductNumber", None, False)

    # Description
    p_desc_obj, v_desc_obj = _get_nested(product, "Description")
    if p_desc_obj and isinstance(v_desc_obj, dict):
        p_pd, v_pd = _get_nested(v_desc_obj, "ProductDescription")
        p_dd, v_dd = _get_nested(v_desc_obj, "DetailedDescription")
        fields["product_description"] = {
            "ProductDescription": _inspect_field(product, "Products[i].Description.ProductDescription", v_pd, p_pd),
            "DetailedDescription": _inspect_field(product, "Products[i].Description.DetailedDescription", v_dd, p_dd),
        }
    else:
        fields["product_description"] = _inspect_field(product, "Products[i].Description", v_desc_obj, p_desc_obj)

    # ProductStatus
    p_ps_id, v_ps_id = _get_nested(product, "ProductStatus", "Id")
    fields["product_status_id"] = _inspect_field(product, "Products[i].ProductStatus.Id", v_ps_id, p_ps_id)

    p_ps_st, v_ps_st = _get_nested(product, "ProductStatus", "Status")
    fields["product_status_status"] = _inspect_field(product, "Products[i].ProductStatus.Status", v_ps_st, p_ps_st)

    # EndOfLife & Discontinued
    p_eol, v_eol = _get_nested(product, "EndOfLife")
    fields["end_of_life"] = _inspect_field(product, "Products[i].EndOfLife", v_eol, p_eol)

    p_disc, v_disc = _get_nested(product, "Discontinued")
    fields["discontinued"] = _inspect_field(product, "Products[i].Discontinued", v_disc, p_disc)

    # QuantityAvailable
    p_qty, v_qty = _get_nested(product, "QuantityAvailable")
    fields["quantity_available"] = _inspect_field(product, "Products[i].QuantityAvailable", v_qty, p_qty)

    # Packaging variants (ProductVariations)
    p_vars, v_vars = _get_nested(product, "ProductVariations")
    var_info = _inspect_field(product, "Products[i].ProductVariations", v_vars, p_vars)
    if p_vars and isinstance(v_vars, list) and len(v_vars) > 0:
        var_samples = []
        for idx, pv in enumerate(v_vars[:5]):
            if isinstance(pv, dict):
                var_samples.append({
                    "index": idx,
                    "keys": list(pv.keys()),
                    "DigiKeyProductNumber": pv.get("DigiKeyProductNumber"),
                    "PackageType": pv.get("PackageType"),
                    "QuantityAvailableforPackageType": pv.get("QuantityAvailableforPackageType"),
                    "StandardPricing_count": len(pv.get("StandardPricing", [])) if isinstance(pv.get("StandardPricing"), list) else None,
                })
        var_info["variations_sample"] = var_samples
    fields["packaging_variants"] = var_info

    # StandardPricing (check product-level and first ProductVariation)
    p_sp, v_sp = _get_nested(product, "StandardPricing")
    if p_sp and isinstance(v_sp, list) and len(v_sp) > 0:
        sp_info = _inspect_field(product, "Products[i].StandardPricing", v_sp, True)
        sp_info["tiers_sample"] = v_sp[:3]
        fields["standard_pricing"] = sp_info
    elif p_vars and isinstance(v_vars, list) and any(isinstance(pv, dict) and pv.get("StandardPricing") for pv in v_vars):
        first_with_price = next(pv for pv in v_vars if isinstance(pv, dict) and pv.get("StandardPricing"))
        sp_list = first_with_price.get("StandardPricing", [])
        sp_info = _inspect_field(product, "Products[i].ProductVariations[].StandardPricing", sp_list, True)
        sp_info["tiers_sample"] = sp_list[:3]
        fields["standard_pricing"] = sp_info
    else:
        fields["standard_pricing"] = _inspect_field(product, "Products[i].StandardPricing / ProductVariations[].StandardPricing", v_sp, p_sp)

    # Currency (root SearchLocaleUsed.Currency or product-level)
    p_cur, v_cur = _get_nested(root_data, "SearchLocaleUsed", "Currency")
    if p_cur:
        fields["currency"] = _inspect_field(root_data, "SearchLocaleUsed.Currency", v_cur, True)
    else:
        p_pcur, v_pcur = _get_nested(product, "Currency")
        fields["currency"] = _inspect_field(product, "Products[i].Currency", v_pcur, p_pcur)

    # DatasheetUrl & ProductUrl
    p_ds, v_ds = _get_nested(product, "DatasheetUrl")
    fields["datasheet_url"] = _inspect_field(product, "Products[i].DatasheetUrl", v_ds, p_ds)

    p_pu, v_pu = _get_nested(product, "ProductUrl")
    fields["product_url"] = _inspect_field(product, "Products[i].ProductUrl", v_pu, p_pu)

    # RoHS information (Classifications.RohsStatus or Product.RohsStatus)
    p_rohs_cls, v_rohs_cls = _get_nested(product, "Classifications", "RohsStatus")
    p_rohs_top, v_rohs_top = _get_nested(product, "RohsStatus")
    if p_rohs_cls:
        fields["rohs_information"] = _inspect_field(product, "Products[i].Classifications.RohsStatus", v_rohs_cls, True)
    elif p_rohs_top:
        fields["rohs_information"] = _inspect_field(product, "Products[i].RohsStatus", v_rohs_top, True)
    else:
        fields["rohs_information"] = _inspect_field(product, "Products[i].Classifications.RohsStatus / RohsStatus", None, False)

    # Technical parameters
    p_params, v_params = _get_nested(product, "Parameters")
    param_info = _inspect_field(product, "Products[i].Parameters", v_params, p_params)
    if p_params and isinstance(v_params, list) and len(v_params) > 0:
        param_info["parameter_sample"] = v_params[:5]
    fields["technical_parameters"] = param_info

    # EOL Date, Last-Time-Buy Date, Last-Ship Date
    date_keys = {
        "eol_date": ("EndOfLifeDate", "EolDate", "EOLDate"),
        "last_time_buy_date": ("LastTimeBuyDate", "LtbDate", "LastBuyDate"),
        "last_ship_date": ("LastShipDate", "LastTimeShipDate"),
    }
    for out_key, candidates in date_keys.items():
        found_key = next((ck for ck in candidates if ck in product), None)
        if found_key:
            fields[out_key] = _inspect_field(product, f"Products[i].{found_key}", product.get(found_key), True)
        else:
            fields[out_key] = _inspect_field(product, f"Products[i].({'|'.join(candidates)})", None, False)

    fields["_product_object_keys"] = sorted(list(product.keys()))
    fields["_response_root_keys"] = sorted(top_level_keys)
    return fields


async def run_connection_test() -> Dict[str, Any]:
    os.chdir(BACKEND_ROOT)
    from app.config import settings

    report: Dict[str, Any] = {
        "live_oauth_requests_executed": 0,
        "live_product_search_requests_executed": 0,
        "total_live_api_requests": 0,
        "auth": {
            "endpoint": DIGIKEY_TOKEN_URL,
            "http_status": None,
            "success": False,
            "token_type": None,
            "expires_in_seconds": None,
            "error": None,
        },
        "search": {
            "endpoint": DIGIKEY_KEYWORD_SEARCH_URL,
            "target_mpn": TARGET_MPN,
            "target_manufacturer": TARGET_MANUFACTURER,
            "locale_site": settings.DIGIKEY_LOCALE_SITE,
            "locale_currency": settings.DIGIKEY_LOCALE_CURRENCY,
            "locale_language": settings.DIGIKEY_LOCALE_LANGUAGE,
            "http_status": None,
            "success": False,
            "error": None,
            "rate_limit_headers": {},
            "products_count_in_page": 0,
            "total_products_count": None,
            "exact_match_found": False,
            "candidates_summary": [],
            "field_analysis": None,
        },
    }

    client_id = (settings.DIGIKEY_CLIENT_ID or "").strip()
    client_secret = (settings.DIGIKEY_CLIENT_SECRET or "").strip()
    if not client_id or not client_secret:
        report["auth"]["error"] = "CONFIGURATION_ERROR: Missing DIGIKEY_CLIENT_ID or DIGIKEY_CLIENT_SECRET."
        return report

    access_token: Optional[str] = None

    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        # ── Step 1: Exactly ONE OAuth2 client_credentials request (NO retries) ──
        report["live_oauth_requests_executed"] = 1
        report["total_live_api_requests"] = 1
        try:
            auth_resp = await client.post(
                DIGIKEY_TOKEN_URL,
                data={
                    "grant_type": "client_credentials",
                    "client_id": client_id,
                    "client_secret": client_secret,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            report["auth"]["http_status"] = auth_resp.status_code

            if auth_resp.status_code != 200:
                report["auth"]["error"] = {
                    "category": _classify_http_error(auth_resp.status_code),
                    "details": _sanitize_error_body(auth_resp),
                }
                return report

            token_payload = auth_resp.json()
            access_token = token_payload.get("access_token")
            report["auth"]["token_type"] = token_payload.get("token_type")
            report["auth"]["expires_in_seconds"] = token_payload.get("expires_in")
            if not access_token:
                report["auth"]["error"] = "AUTHENTICATION_ERROR: Empty access_token returned."
                return report
            report["auth"]["success"] = True
        except httpx.TimeoutException:
            report["auth"]["error"] = "NETWORK_TIMEOUT: OAuth2 token request timed out."
            return report
        except httpx.RequestError as exc:
            report["auth"]["error"] = f"NETWORK_ERROR: {type(exc).__name__}"
            return report

        # ── Step 2: Exactly ONE Keyword Search request (NO retries) ─────────────
        report["live_product_search_requests_executed"] = 1
        report["total_live_api_requests"] = 2

        search_headers = {
            "Authorization": f"Bearer {access_token}",
            "X-DIGIKEY-Client-Id": client_id,
            "X-DIGIKEY-Locale-Site": settings.DIGIKEY_LOCALE_SITE,
            "X-DIGIKEY-Locale-Currency": settings.DIGIKEY_LOCALE_CURRENCY,
            "X-DIGIKEY-Locale-Language": settings.DIGIKEY_LOCALE_LANGUAGE,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        search_payload = {
            "Keywords": TARGET_MPN,
            "Limit": 5,
            "Offset": 0,
        }

        try:
            search_resp = await client.post(
                DIGIKEY_KEYWORD_SEARCH_URL,
                json=search_payload,
                headers=search_headers,
            )
            report["search"]["http_status"] = search_resp.status_code
            report["search"]["rate_limit_headers"] = _extract_rate_limit_headers(search_resp.headers)

            if search_resp.status_code != 200:
                report["search"]["error"] = {
                    "category": _classify_http_error(search_resp.status_code),
                    "details": _sanitize_error_body(search_resp),
                }
                return report

            data = search_resp.json()
            report["search"]["success"] = True
            root_keys = list(data.keys()) if isinstance(data, dict) else []
            products = data.get("Products", []) if isinstance(data, dict) else []
            report["search"]["products_count_in_page"] = len(products)
            report["search"]["total_products_count"] = data.get("ProductsCount") if isinstance(data, dict) else None
            if isinstance(data, dict) and "SearchLocaleUsed" in data:
                report["search"]["search_locale_used"] = data.get("SearchLocaleUsed")

            # Check ExactMatches array if returned separately by V4
            exact_matches_arr = data.get("ExactMatches", []) if isinstance(data, dict) else []
            if exact_matches_arr:
                report["search"]["exact_matches_array_len"] = len(exact_matches_arr)

            # Evaluate candidates strictly
            all_candidates = list(exact_matches_arr) + list(products)
            selected_product: Optional[Dict[str, Any]] = None
            target_mpn_norm = _norm(TARGET_MPN)
            target_mfr_norm = _norm(TARGET_MANUFACTURER)

            for idx, prod in enumerate(all_candidates):
                if not isinstance(prod, dict):
                    continue
                mpn_val = prod.get("ManufacturerProductNumber", "")
                mfr_name = (prod.get("Manufacturer") or {}).get("Name", "") if isinstance(prod.get("Manufacturer"), dict) else ""
                is_mpn_exact = _norm(mpn_val) == target_mpn_norm
                is_mfr_exact = (target_mfr_norm == _norm(mfr_name)) or (target_mfr_norm in _norm(mfr_name))
                is_exact = is_mpn_exact and is_mfr_exact

                report["search"]["candidates_summary"].append({
                    "index": idx,
                    "source_list": "ExactMatches" if idx < len(exact_matches_arr) else "Products",
                    "manufacturer_name": mfr_name,
                    "manufacturer_product_number": mpn_val,
                    "product_status": (prod.get("ProductStatus") or {}).get("Status") if isinstance(prod.get("ProductStatus"), dict) else None,
                    "mpn_exact": is_mpn_exact,
                    "manufacturer_exact": is_mfr_exact,
                    "overall_exact_match": is_exact,
                })

                if is_exact and selected_product is None:
                    selected_product = prod
                    report["search"]["exact_match_found"] = True

            if selected_product is None and all_candidates:
                selected_product = all_candidates[0]

            if selected_product is not None:
                report["search"]["field_analysis"] = _analyze_product_fields(selected_product, root_keys, data)

        except httpx.TimeoutException:
            report["search"]["error"] = "NETWORK_TIMEOUT: Keyword search request timed out."
        except httpx.RequestError as exc:
            report["search"]["error"] = f"NETWORK_ERROR: {type(exc).__name__}"

    return report


if __name__ == "__main__":
    result = asyncio.run(run_connection_test())
    print(json.dumps(result, indent=2, default=str))
