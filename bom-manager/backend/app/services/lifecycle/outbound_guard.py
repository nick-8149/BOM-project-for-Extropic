"""
Fail-closed outbound external API network guard & request accounting.

Prevents accidental live HTTP calls to DigiKey, legacy Nexar, or Gemini
when offline/isolated mode (`BLOCK_EXTERNAL_APIS=True`) is enabled, and tracks
attempted, blocked, and transmitted external request counts transparently.
"""

from __future__ import annotations

import os
import threading
from typing import Dict

import httpx

from app.config import settings

_LOCK = threading.Lock()
_FORCE_OFFLINE_BLOCK = False

_COUNTERS: Dict[str, Dict[str, int]] = {
    "digikey": {"attempted": 0, "blocked": 0, "transmitted": 0},
    "nexar": {"attempted": 0, "blocked": 0, "transmitted": 0},
    "gemini": {"attempted": 0, "blocked": 0, "transmitted": 0},
}


class OutboundNetworkBlockedError(RuntimeError):
    """Raised whenever a fail-closed offline guard blocks an outbound external API request."""


def _ensure_provider(provider: str) -> str:
    key = (provider or "unknown").strip().lower()
    if key not in _COUNTERS:
        _COUNTERS[key] = {"attempted": 0, "blocked": 0, "transmitted": 0}
    return key


def is_external_blocking_enabled(app_settings=settings) -> bool:
    """Return True when unmocked live external network calls must fail closed."""
    return bool(_FORCE_OFFLINE_BLOCK or getattr(app_settings, "BLOCK_EXTERNAL_APIS", False))


def set_force_offline_block(enabled: bool) -> None:
    """Process-local override forcing fail-closed outbound blocking during offline verification."""
    global _FORCE_OFFLINE_BLOCK
    with _LOCK:
        _FORCE_OFFLINE_BLOCK = bool(enabled)


def reset_outbound_counters() -> None:
    """Reset process-local attempted/blocked/transmitted counters (intended for isolated tests)."""
    with _LOCK:
        for bucket in _COUNTERS.values():
            bucket["attempted"] = 0
            bucket["blocked"] = 0
            bucket["transmitted"] = 0


def record_outbound_attempted(provider: str) -> None:
    key = _ensure_provider(provider)
    with _LOCK:
        _COUNTERS[key]["attempted"] += 1


def record_outbound_blocked(provider: str) -> None:
    key = _ensure_provider(provider)
    with _LOCK:
        _COUNTERS[key]["blocked"] += 1


def record_outbound_transmitted(provider: str) -> None:
    key = _ensure_provider(provider)
    with _LOCK:
        _COUNTERS[key]["transmitted"] += 1


def get_outbound_telemetry_summary() -> Dict[str, Dict[str, int]]:
    """Return snapshot of attempted/blocked/transmitted external API counts per provider."""
    with _LOCK:
        return {k: dict(v) for k, v in _COUNTERS.items()}


def guard_decommissioned_nexar(operation: str = "lookup") -> None:
    """Fail-closed guard ensuring legacy Nexar outbound requests can never fire."""
    record_outbound_attempted("nexar")
    record_outbound_blocked("nexar")
    raise OutboundNetworkBlockedError(
        f"Outbound Nexar API call blocked ({operation}): Nexar live integration is decommissioned."
    )


def guard_gemini_outbound(operation: str = "generate") -> None:
    """Fail-closed guard invoked before any Gemini SDK network operation."""
    record_outbound_attempted("gemini")
    block_gemini_env = os.environ.get("BLOCK_GEMINI_APIS", "").strip().lower() in {"1", "true", "yes"}
    if is_external_blocking_enabled() or block_gemini_env:
        record_outbound_blocked("gemini")
        raise OutboundNetworkBlockedError(
            f"Outbound Gemini API call blocked ({operation}): Gemini fail-closed guard is active."
        )


class FailClosedOfflineTransport(httpx.AsyncBaseTransport):
    """
    httpx AsyncBaseTransport installed BEFORE AsyncClient creation when live external
    network calls must fail closed. Guarantees zero real sockets open while counting
    attempted & blocked calls without concealing accidents.
    """

    def __init__(self, provider: str = "digikey", reason: str = "Fail-closed offline guard is active"):
        self.provider = _ensure_provider(provider)
        self.reason = reason

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        record_outbound_attempted(self.provider)
        record_outbound_blocked(self.provider)
        raise OutboundNetworkBlockedError(
            f"Outbound {self.provider} request blocked ({request.method} {request.url}): {self.reason}"
        )
