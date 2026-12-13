"""
Offline unit tests for DigiKeyClient using httpx.MockTransport.
Zero live network requests or real credentials are used.
"""

import asyncio
import json
import logging
import time
from typing import Any, Callable, Dict, List

import httpx
import pytest

from app.services.lifecycle.digikey_client import (
    DIGIKEY_KEYWORD_SEARCH_URL,
    DIGIKEY_TOKEN_URL,
    DigiKeyClient,
    DigiKeyClientError,
    DigiKeyErrorCategory,
)
from app.services.lifecycle.models import MatchClassification, NormalizedLifecycle


def _verified_lm358p_product(
    *,
    mpn: str = "LM358P",
    manufacturer_name: str = "Texas Instruments",
    manufacturer_id: int = 296,
    status_text: str = "Active",
    status_id: int = 0,
    end_of_life: bool = False,
    discontinued: bool = False,
    include_top_level_stock: bool = False,
    top_level_stock: int = 1200,
    variation_stock: int = 0,
) -> Dict[str, Any]:
    """Fixture matching verified Phase 2 DigiKey Keyword Search V4 payload for LM358P."""
    product: Dict[str, Any] = {
        "Description": {
            "ProductDescription": "IC OPAMP GP 2 CIRCUIT 8DIP",
            "DetailedDescription": "General Purpose Amplifier 2 Circuit 8-PDIP",
        },
        "Manufacturer": {
            "Id": manufacturer_id,
            "Name": manufacturer_name,
        },
        "ManufacturerProductNumber": mpn,
        "UnitPrice": 35.12,
        "ProductUrl": "https://www.digikey.in/en/products/detail/texas-instruments/LM358P/277042",
        "DatasheetUrl": "https://www.ti.com/lit/ds/symlink/lm358.pdf",
        "ProductVariations": [
            {
                "DigiKeyProductNumber": "296-1395-5-ND",
                "PackageType": {"Id": 7, "Name": "Tube"},
                "StandardPricing": [
                    {"BreakQuantity": 1, "UnitPrice": 35.12, "TotalPrice": 35.12},
                    {"BreakQuantity": 10, "UnitPrice": 28.4, "TotalPrice": 284.0},
                ],
                "QuantityAvailableforPackageType": variation_stock,
                "MinimumOrderQuantity": 1,
                "StandardPackage": 50,
                "DigiReelFee": 0.0,
            }
        ],
        "ProductStatus": {"Id": status_id, "Status": status_text},
        "EndOfLife": end_of_life,
        "Discontinued": discontinued,
        "Classifications": {
            "RohsStatus": "ROHS3 Compliant",
            "ReachStatus": "REACH Unaffected",
        },
        "Parameters": [
            {
                "ParameterId": 1,
                "ParameterText": "Amplifier Type",
                "ParameterType": "String",
                "ValueId": "10",
                "ValueText": "General Purpose",
            }
        ],
    }
    if include_top_level_stock:
        product["QuantityAvailable"] = top_level_stock
    return product


def _make_client(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    client_id: str = "test-dk-id-1234",
    client_secret: str = "test-dk-secret-5678",
    max_retries: int = 1,
) -> DigiKeyClient:
    transport = httpx.MockTransport(handler)
    return DigiKeyClient(
        client_id=client_id,
        client_secret=client_secret,
        locale_site="IN",
        locale_currency="INR",
        locale_language="en",
        max_transient_retries=max_retries,
        retry_backoff_seconds=0.0,
        transport=transport,
    )


@pytest.mark.asyncio
async def test_oauth_success_and_token_reuse():
    seen_requests: List[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if str(request.url) == DIGIKEY_TOKEN_URL:
            assert request.method == "POST"
            body = request.content.decode("utf-8")
            assert "grant_type=client_credentials" in body
            assert "client_id=test-dk-id-1234" in body
            return httpx.Response(
                200,
                json={"access_token": "tok-abc-123", "token_type": "Bearer", "expires_in": 599},
            )
        if str(request.url) == DIGIKEY_KEYWORD_SEARCH_URL:
            return httpx.Response(
                200,
                headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "999"},
                json={
                    "ExactMatches": [_verified_lm358p_product()],
                    "Products": [],
                    "ProductsCount": 1,
                    "SearchLocaleUsed": {"Site": "IN", "Language": "en", "Currency": "INR"},
                },
            )
        raise AssertionError(f"Unexpected URL: {request.url}")

    async with _make_client(handler) as client:
        first = await client.search_keyword("LM358P", "Texas Instruments")
        second = await client.search_keyword("LM358P", "Texas Instruments")

    assert first is not None and second is not None
    assert client.metrics.auth_requests == 1
    assert client.metrics.product_requests == 2
    assert len(seen_requests) == 3


@pytest.mark.asyncio
async def test_oauth_proactive_expiry_refresh_and_concurrency_lock():
    auth_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal auth_calls
        if str(request.url) == DIGIKEY_TOKEN_URL:
            auth_calls += 1
            return httpx.Response(
                200,
                json={"access_token": f"tok-{auth_calls}", "token_type": "Bearer", "expires_in": 599},
            )
        return httpx.Response(200, json={"ExactMatches": [], "Products": []})

    async with _make_client(handler) as client:
        tokens = await asyncio.gather(*[client.get_access_token() for _ in range(6)])
        assert tokens == ["tok-1"] * 6
        assert auth_calls == 1

        # Simulate token entering the 60s expiry refresh buffer
        client._token_expires_at = time.monotonic() + 30.0
        refreshed = await client.get_access_token()
        assert refreshed == "tok-2"
        assert auth_calls == 2


@pytest.mark.asyncio
async def test_oauth_missing_and_invalid_credentials_latch():
    auth_attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal auth_attempts
        auth_attempts += 1
        return httpx.Response(401, json={"ErrorMessage": "Invalid client credentials"})

    # Missing credentials fail before any outbound HTTP call
    async with _make_client(handler, client_id="", client_secret="") as missing_client:
        with pytest.raises(DigiKeyClientError) as exc_info:
            await missing_client.get_access_token()
        assert exc_info.value.category == DigiKeyErrorCategory.CONFIGURATION
        assert auth_attempts == 0

    # Invalid credentials latch after one rejected attempt without hammering token endpoint
    async with _make_client(handler) as bad_client:
        with pytest.raises(DigiKeyClientError) as exc1:
            await bad_client.get_access_token()
        assert exc1.value.category == DigiKeyErrorCategory.AUTHENTICATION
        with pytest.raises(DigiKeyClientError) as exc2:
            await bad_client.get_access_token()
        assert exc2.value.category == DigiKeyErrorCategory.AUTHENTICATION
        assert auth_attempts == 1


@pytest.mark.asyncio
async def test_single_401_refresh_and_retry():
    product_calls = 0
    auth_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal product_calls, auth_calls
        if str(request.url) == DIGIKEY_TOKEN_URL:
            auth_calls += 1
            return httpx.Response(
                200,
                json={"access_token": f"token-{auth_calls}", "token_type": "Bearer", "expires_in": 599},
            )
        product_calls += 1
        if product_calls == 1:
            return httpx.Response(401, json={"detail": "Token expired"})
        assert request.headers["authorization"] == "Bearer token-2"
        return httpx.Response(
            200,
            json={"ExactMatches": [_verified_lm358p_product()], "Products": []},
        )

    async with _make_client(handler) as client:
        res = await client.search_keyword("LM358P", "Texas Instruments")

    assert res is not None
    assert res.match_classification == MatchClassification.EXACT_MATCH
    assert auth_calls == 2
    assert product_calls == 2


@pytest.mark.asyncio
async def test_verified_schema_headers_and_no_auto_details_call():
    captured_headers: Dict[str, str] = {}
    captured_payload: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 599})
        captured_headers.update({k.lower(): v for k, v in request.headers.items()})
        captured_payload.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "999"},
            json={
                "ExactMatches": [_verified_lm358p_product()],
                "Products": [_verified_lm358p_product()],  # Duplicate entry in Products[]
                "ProductsCount": 1,
                "SearchLocaleUsed": {"Site": "IN", "Language": "en", "Currency": "INR"},
            },
        )

    async with _make_client(handler) as client:
        data = await client.search_keyword("LM358P", "TI")

    assert captured_headers["x-digikey-client-id"] == "test-dk-id-1234"
    assert captured_headers["x-digikey-locale-site"] == "IN"
    assert captured_headers["x-digikey-locale-currency"] == "INR"
    assert captured_headers["x-digikey-locale-language"] == "en"
    assert captured_payload == {"Keywords": "LM358P", "Limit": 5, "Offset": 0}

    assert data is not None
    assert data.match_classification == MatchClassification.EXACT_MATCH
    assert data.matched_mpn == "LM358P"
    assert data.manufacturer == "Texas Instruments"
    assert data.manufacturer_id == 296
    assert data.normalized_lifecycle == NormalizedLifecycle.ACTIVE
    assert data.stock_quantity is None  # Top-level absent; variation stock 0 NOT summed blindly
    assert data.eol_date is None
    assert data.rohs_status == "ROHS3 Compliant"
    assert data.datasheet_url == "https://www.ti.com/lit/ds/symlink/lm358.pdf"
    assert len(data.variations) == 1
    assert data.variations[0].quantity_available_for_package_type == 0
    assert data.variations[0].standard_pricing[0].unit_price == 35.12
    assert len(data.parameters) == 1
    assert client.rate_limit_state.daily_limit == 1000
    assert client.rate_limit_state.daily_remaining == 999
    assert client.metrics.product_details_requests == 0


@pytest.mark.asyncio
async def test_products_fallback_ambiguous_wrong_mfr_close_variants_and_aliases():
    async def run_with_payload(payload: Dict[str, Any], mpn="LM358P", mfr="Texas Instruments", aliases=None):
        def handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == DIGIKEY_TOKEN_URL:
                return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 599})
            return httpx.Response(200, json=payload)

        async with _make_client(handler) as client:
            return await client.search_keyword(mpn, mfr, verified_aliases=aliases)

    # Match in Products[] when ExactMatches[] is empty
    in_products = await run_with_payload({"ExactMatches": [], "Products": [_verified_lm358p_product()]})
    assert in_products is not None and in_products.match_classification == MatchClassification.EXACT_MATCH

    # Ambiguous multiple distinct matches (different manufacturers when target manufacturer omitted)
    ambiguous = await run_with_payload(
        {
            "ExactMatches": [
                _verified_lm358p_product(manufacturer_name="Texas Instruments", manufacturer_id=296),
                _verified_lm358p_product(manufacturer_name="STMicroelectronics", manufacturer_id=497),
            ],
            "Products": [],
        },
        mfr=None,
    )
    assert ambiguous is not None
    assert ambiguous.match_classification == MatchClassification.CLOSE_MATCH
    assert "Ambiguous" in ambiguous.match_reason
    assert ambiguous.normalized_lifecycle == NormalizedLifecycle.UNKNOWN

    # Wrong manufacturer
    wrong_mfr = await run_with_payload(
        {"ExactMatches": [_verified_lm358p_product(manufacturer_name="STMicroelectronics")], "Products": []},
        mfr="Texas Instruments",
    )
    assert wrong_mfr is not None and wrong_mfr.match_classification == MatchClassification.CLOSE_MATCH

    # Close suffix variants LM358PT / LM358PE3
    for variant in ("LM358PT", "LM358PE3"):
        close_var = await run_with_payload(
            {"ExactMatches": [], "Products": [_verified_lm358p_product(mpn=variant)]},
            mpn="LM358P",
        )
        assert close_var is not None and close_var.match_classification == MatchClassification.CLOSE_MATCH

    # Verified alias match
    alias_hit = await run_with_payload(
        {"ExactMatches": [_verified_lm358p_product(mpn="LM358N")], "Products": []},
        mpn="LM358P",
        mfr="Texas Instruments",
        aliases=["LM358N"],
    )
    assert alias_hit is not None and alias_hit.match_classification == MatchClassification.VERIFIED_ALIAS

    # Empty & missing optional fields
    empty_res = await run_with_payload({"ExactMatches": [], "Products": []})
    assert empty_res is None

    minimal = await run_with_payload(
        {
            "ExactMatches": [
                {
                    "Manufacturer": {"Name": "Texas Instruments"},
                    "ManufacturerProductNumber": "LM358P",
                }
            ],
            "Products": [],
        }
    )
    assert minimal is not None
    assert minimal.match_classification == MatchClassification.EXACT_MATCH
    assert minimal.normalized_lifecycle == NormalizedLifecycle.UNKNOWN
    assert minimal.stock_quantity is None


@pytest.mark.parametrize(
    "status_text,eol_flag,disc_flag,expected_lifecycle,expected_conflict",
    [
        ("Active", False, False, NormalizedLifecycle.ACTIVE, False),
        ("Not For New Designs", False, False, NormalizedLifecycle.NRND, False),
        ("End of Life", True, False, NormalizedLifecycle.EOL, False),
        ("Obsolete", True, True, NormalizedLifecycle.OBSOLETE, False),
        ("Discontinued at Digi-Key", False, True, NormalizedLifecycle.UNKNOWN, False),
        ("Discontinued at Digi-Key", True, True, NormalizedLifecycle.EOL, False),
        ("Active", True, False, NormalizedLifecycle.UNKNOWN, True),
        ("Active", False, True, NormalizedLifecycle.UNKNOWN, True),
        ("", None, None, NormalizedLifecycle.UNKNOWN, False),
    ],
)
@pytest.mark.asyncio
async def test_lifecycle_normalization_and_zero_stock_safety(
    status_text, eol_flag, disc_flag, expected_lifecycle, expected_conflict
):
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 599})
        prod = _verified_lm358p_product(
            status_text=status_text,
            end_of_life=bool(eol_flag) if eol_flag is not None else False,
            discontinued=bool(disc_flag) if disc_flag is not None else False,
            include_top_level_stock=True,
            top_level_stock=0,
            variation_stock=0,
        )
        if eol_flag is None:
            prod.pop("EndOfLife", None)
        if disc_flag is None:
            prod.pop("Discontinued", None)
        return httpx.Response(200, json={"ExactMatches": [prod], "Products": []})

    async with _make_client(handler) as client:
        res = await client.search_keyword("LM358P", "Texas Instruments")

    assert res is not None
    assert res.normalized_lifecycle == expected_lifecycle
    assert res.lifecycle_conflict_detected is expected_conflict
    assert res.eol_date is None


@pytest.mark.asyncio
async def test_explicit_product_details_lookup():
    seen_urls: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 599})
        return httpx.Response(200, json={"Product": _verified_lm358p_product(mpn="LM358/P")})

    async with _make_client(handler) as client:
        res = await client.get_product_details("296-1395-5-ND", target_mpn="LM358/P", manufacturer="TI")

    assert res is not None
    assert res.match_classification == MatchClassification.EXACT_MATCH
    assert client.metrics.product_details_requests == 1
    assert any("296-1395-5-ND/productdetails" in u for u in seen_urls)


@pytest.mark.asyncio
async def test_error_taxonomy_rate_limits_retries_and_redaction(caplog):
    caplog.set_level(logging.WARNING)
    secret_id = "SUPER_SECRET_ID_999"
    secret_val = "SUPER_SECRET_VALUE_999"

    # 1. HTTP 400 / 403 / 404 / 429 burst / daily quota exhaustion / 500 bounded retry / malformed JSON
    for code, expected_cat, expected_calls in [
        (400, DigiKeyErrorCategory.CLIENT_ERROR, 1),
        (403, DigiKeyErrorCategory.AUTHENTICATION, 1),
        (500, DigiKeyErrorCategory.SERVER_ERROR, 2),  # 1 initial + 1 transient retry
        (503, DigiKeyErrorCategory.SERVER_ERROR, 2),
    ]:
        calls = 0

        def handler_err(request: httpx.Request, status=code) -> httpx.Response:
            nonlocal calls
            if str(request.url) == DIGIKEY_TOKEN_URL:
                return httpx.Response(200, json={"access_token": "tok-secret-val", "expires_in": 599})
            calls += 1
            return httpx.Response(status, json={"error": "fail"})

        async with _make_client(handler_err, client_id=secret_id, client_secret=secret_val, max_retries=1) as client:
            with pytest.raises(DigiKeyClientError) as exc:
                await client.search_keyword("LM358P", "Texas Instruments")
            assert exc.value.category == expected_cat
            assert calls == expected_calls
            assert secret_id not in str(exc.value)
            assert secret_val not in str(exc.value)

    # HTTP 404 returns None without retry
    calls_404 = 0

    def handler_404(request: httpx.Request) -> httpx.Response:
        nonlocal calls_404
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 599})
        calls_404 += 1
        return httpx.Response(404)

    async with _make_client(handler_404) as client_404:
        assert await client_404.search_keyword("MISSING-MPN", "TI") is None
        assert calls_404 == 1

    # Daily quota exhaustion prevents subsequent outbound calls
    calls_quota = 0

    def handler_quota(request: httpx.Request) -> httpx.Response:
        nonlocal calls_quota
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 599})
        calls_quota += 1
        return httpx.Response(
            429,
            headers={"x-ratelimit-limit": "1000", "x-ratelimit-remaining": "0", "retry-after": "3600"},
            json={"detail": "Daily limit exceeded"},
        )

    async with _make_client(handler_quota) as client_q:
        with pytest.raises(DigiKeyClientError) as q1:
            await client_q.search_keyword("LM358P", "TI")
        assert q1.value.category == DigiKeyErrorCategory.QUOTA_EXHAUSTED
        assert q1.value.retry_after == 3600
        # Next call immediately blocked locally without hitting network
        with pytest.raises(DigiKeyClientError) as q2:
            await client_q.search_keyword("LM358P", "TI")
        assert q2.value.category == DigiKeyErrorCategory.QUOTA_EXHAUSTED
        assert calls_quota == 1

    # Timeout & Network errors redact secrets cleanly
    def handler_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(f"Timeout calling with {secret_val} Bearer SECRET_TOK_XYZ", request=request)

    async with _make_client(handler_timeout, client_id=secret_id, client_secret=secret_val, max_retries=0) as client_t:
        with pytest.raises(DigiKeyClientError) as exc_t:
            await client_t.get_access_token()
        assert exc_t.value.category == DigiKeyErrorCategory.TIMEOUT
        assert secret_val not in str(exc_t.value)
        assert "SECRET_TOK_XYZ" not in str(exc_t.value)

    def handler_malformed(request: httpx.Request) -> httpx.Response:
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 599})
        return httpx.Response(200, content=b"{not-valid-json")

    async with _make_client(handler_malformed) as client_bad_json:
        with pytest.raises(DigiKeyClientError) as exc_j:
            await client_bad_json.search_keyword("LM358P", "TI")
        assert exc_j.value.category == DigiKeyErrorCategory.INVALID_RESPONSE
