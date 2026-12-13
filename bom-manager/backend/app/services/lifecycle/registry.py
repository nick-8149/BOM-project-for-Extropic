from typing import Dict, List, Optional, Callable
import logging

from .provider import LifecycleProvider
from .mock_provider import MockLifecycleProvider

logger = logging.getLogger(__name__)


class UnknownProviderError(Exception):
    """Raised when an unrecognized provider name is requested."""
    pass


class ProviderNotConfiguredError(Exception):
    """Raised when a recognized provider is requested but lacks required configuration or credentials."""
    pass


class LifecycleProviderRegistry:
    """
    Registry for managing and retrieving configured LifecycleProvider implementations.

    Guarantees:
    - Explicit provider naming (e.g. 'mock', 'digikey').
    - Unknown provider names raise UnknownProviderError.
    - Decommissioned or unconfigured providers raise ProviderNotConfiguredError.
    - No credentials are hardcoded.
    - No silent fallback to mock on provider failure.
    """

    def __init__(self):
        self._providers: Dict[str, LifecycleProvider] = {}
        self._factories: Dict[str, Callable[[], LifecycleProvider]] = {}
        self._default_provider_name: str = "mock"

        # Register default mock provider
        self.register_provider("mock", MockLifecycleProvider())

        # Register lazy factory for DigiKey (live production provider)
        self.register_factory("digikey", self._create_digikey_provider)

    def _create_digikey_provider(self) -> LifecycleProvider:
        from app.config import settings
        from .digikey_client import DigiKeyClient
        from .digikey_provider import DigiKeyLifecycleProvider

        if not settings.DIGIKEY_CLIENT_ID or not settings.DIGIKEY_CLIENT_SECRET:
            raise ProviderNotConfiguredError(
                "DigiKey provider credentials (DIGIKEY_CLIENT_ID / DIGIKEY_CLIENT_SECRET) are not configured."
            )
        return DigiKeyLifecycleProvider(client=DigiKeyClient())

    def register_provider(self, name: str, provider: LifecycleProvider) -> None:
        key = name.lower().strip()
        self._providers[key] = provider

    def register_factory(self, name: str, factory: Callable[[], LifecycleProvider]) -> None:
        key = name.lower().strip()
        self._factories[key] = factory

    def unregister(self, name: str) -> None:
        key = name.lower().strip()
        self._providers.pop(key, None)
        self._factories.pop(key, None)

    def get_provider(self, name: str) -> LifecycleProvider:
        key = name.lower().strip()
        if key in self._providers:
            return self._providers[key]
        if key in self._factories:
            provider = self._factories[key]()
            self._providers[key] = provider
            return provider

        if key == "nexar":
            raise ProviderNotConfiguredError(
                "Lifecycle provider 'nexar' has been decommissioned and removed from live execution. "
                "Configure 'digikey' as the active lifecycle provider."
            )

        # Known secondary providers that are not yet implemented / configured
        if key in ("z2data", "siliconexpert"):
            raise ProviderNotConfiguredError(
                f"Secondary provider '{name}' is not configured. Missing official credentials and API implementation."
            )

        known = self.list_known_providers()
        raise UnknownProviderError(
            f"Unknown lifecycle provider: '{name}'. Available/known providers: {known}"
        )

    def list_providers(self) -> List[str]:
        """List currently registered provider instances."""
        return sorted(list(self._providers.keys()))

    def list_known_providers(self) -> List[str]:
        """List all registered providers, factories, and known placeholders."""
        all_known = set(self._providers.keys()) | set(self._factories.keys()) | {"z2data", "siliconexpert"}
        return sorted(list(all_known))

    def set_default_provider(self, name: str) -> None:
        key = name.lower().strip()
        if key not in self._providers and key not in self._factories:
            raise UnknownProviderError(f"Cannot set unknown provider '{name}' as default.")
        self._default_provider_name = key

    def get_default_provider(self) -> LifecycleProvider:
        from app.config import settings
        env_provider = getattr(settings, "LIFECYCLE_PROVIDER", None)
        target = env_provider.lower().strip() if env_provider else self._default_provider_name
        return self.get_provider(target)

    async def aclose_all(self) -> None:
        """Close async resources for all instantiated providers safely."""
        for provider in self._providers.values():
            aclose = getattr(provider, "aclose", None)
            if callable(aclose):
                await aclose()


# Global singleton registry instance
provider_registry = LifecycleProviderRegistry()
