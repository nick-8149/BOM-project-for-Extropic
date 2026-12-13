"""
Offline unit tests for DigiKeyLifecycleProvider and LifecycleProviderRegistry wiring.
Verifies Phase 3 integration without activating DigiKey or making live HTTP requests.
"""

import httpx
import pytest

from app.config import settings
from app.services.lifecycle import DigiKeyLifecycleProvider, LifecycleProviderRegistry
from app.services.lifecycle.digikey_client import (
    DIGIKEY_KEYWORD_SEARCH_URL,
    DIGIKEY_TOKEN_URL,
    DigiKeyClient,
)
from app.services.lifecycle.registry import ProviderNotConfiguredError


def _provider_with_mock_response(product_payload: dict) -> DigiKeyLifecycleProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == DIGIKEY_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "mock-token", "expires_in": 599})
        if str(request.url) == DIGIKEY_KEYWORD_SEARCH_URL:
            return httpx.Response(200, json=product_payload)
        raise AssertionError(f"Unexpected request URL: {request.url}")

    client = DigiKeyClient(
        client_id="mock-id",
        client_secret="mock-secret",
        locale_site="IN",
        locale_currency="INR",
        locale_language="en",
        transport=httpx.MockTransport(handler),
    )
    return DigiKeyLifecycleProvider(client=client)


@pytest.mark.asyncio
async def test_provider_accepts_exact_and_alias_rejects_close_match():
    provider = _provider_with_mock_response(
        {
            "ExactMatches": [
                {
                    "Manufacturer": {"Id": 296, "Name": "Texas Instruments"},
                    "ManufacturerProductNumber": "LM358P",
                    "ProductStatus": {"Id": 0, "Status": "Active"},
                    "EndOfLife": False,
                    "Discontinued": False,
                    "DatasheetUrl": "https://www.ti.com/lit/ds/symlink/lm358.pdf",
                    "ProductUrl": "https://www.digikey.in/en/products/detail/ti/LM358P/1",
                    "ProductVariations": [
                        {
                            "DigiKeyProductNumber": "296-1395-5-ND",
                            "QuantityAvailableforPackageType": 0,
                        }
                    ],
                }
            ],
            "Products": [],
        }
    )

    try:
        assert provider.source_name == "digikey"
        lifecycle = await provider.lookup("Texas Instruments", "LM358P")
        assert lifecycle is not None
        assert lifecycle.source == "digikey"
        assert lifecycle.lifecycle_status == "ACTIVE"
        assert lifecycle.is_obsolete is False
        assert lifecycle.is_discontinued is False
        assert lifecycle.end_of_life_date is None
        assert lifecycle.availability_status == "Unknown"
        assert provider.last_product_data is not None
        assert provider.last_product_data.datasheet_url is not None

        # Close variant suffix / wrong manufacturer must return None
        assert await provider.lookup("Texas Instruments", "LM358PT") is None
        assert await provider.lookup("STMicroelectronics", "LM358P") is None

        # Verified alias lookup succeeds
        alias_res = await provider.lookup(
            "Texas Instruments",
            "LM358P-ALIAS",
            verified_aliases=["LM358P"],
        )
        assert alias_res is not None
        assert alias_res.lifecycle_status == "ACTIVE"
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_provider_normalizes_eol_discontinued_and_obsolete():
    eol_provider = _provider_with_mock_response(
        {
            "ExactMatches": [
                {
                    "Manufacturer": {"Id": 296, "Name": "Texas Instruments"},
                    "ManufacturerProductNumber": "OLD123",
                    "ProductStatus": {"Id": 2, "Status": "End of Life"},
                    "EndOfLife": True,
                    "Discontinued": False,
                }
            ],
            "Products": [],
        }
    )
    disc_provider = _provider_with_mock_response(
        {
            "ExactMatches": [
                {
                    "Manufacturer": {"Id": 296, "Name": "Texas Instruments"},
                    "ManufacturerProductNumber": "DKDISC123",
                    "ProductStatus": {"Id": 1, "Status": "Discontinued at Digi-Key"},
                    "EndOfLife": False,
                    "Discontinued": True,
                }
            ],
            "Products": [],
        }
    )

    try:
        eol_res = await eol_provider.lookup("TI", "OLD123")
        assert eol_res is not None
        assert eol_res.lifecycle_status == "EOL"
        assert eol_res.is_obsolete is False

        disc_res = await disc_provider.lookup("TI", "DKDISC123")
        assert disc_res is not None
        assert disc_res.lifecycle_status == "UNKNOWN"
        assert disc_res.is_obsolete is None
        assert disc_res.is_discontinued is True
    finally:
        await eol_provider.aclose()
        await disc_provider.aclose()


def test_registry_lazy_registration_and_default_provider_unchanged(monkeypatch):
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_ID", "")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_SECRET", "")
    monkeypatch.setattr(settings, "LIFECYCLE_PROVIDER", "mock")

    reg = LifecycleProviderRegistry()
    # App startup succeeds without DigiKey credentials and digikey is not eagerly instantiated
    assert "digikey" in reg.list_known_providers()
    assert "digikey" not in reg.list_providers()
    assert reg.get_default_provider().source_name == "MOCK"

    with pytest.raises(ProviderNotConfiguredError):
        reg.get_provider("digikey")

    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_ID", "fake-id")
    monkeypatch.setattr(settings, "DIGIKEY_CLIENT_SECRET", "fake-secret")
    dk = reg.get_provider("digikey")
    assert isinstance(dk, DigiKeyLifecycleProvider)
    assert dk.source_name == "digikey"
    assert dk.client.metrics.auth_requests == 0
    assert dk.client.metrics.product_requests == 0
