"""
Application configuration using Pydantic Settings.

Loads values from environment variables / .env file.
All thresholds are configurable so they can be calibrated
against actual BOM data later (per requirements).
"""

from pydantic import model_validator
from pydantic_settings import BaseSettings
from typing import List, Optional
import json
import logging

logger = logging.getLogger(__name__)

INSECURE_DEFAULT_SECRET_KEY = "change-this-to-a-random-secret-key-in-production"
_WEAK_SECRET_VALUES = frozenset({
    "",
    INSECURE_DEFAULT_SECRET_KEY,
    "secret",
    "changeme",
    "default",
    "change-me",
})
_ALLOWED_JWT_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})


class Settings(BaseSettings):
    """Central configuration for the BOM Manager application."""

    # ── Application ──────────────────────────────────────────
    APP_NAME: str = "BOM Verification cum Obsolescence Manager"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"  # development | test | production
    DEBUG: bool = True

    # ── Database ─────────────────────────────────────────────
    DATABASE_URL: str = "sqlite+aiosqlite:///./bom_manager.db"

    # ── Authentication ───────────────────────────────────────
    SECRET_KEY: str = INSECURE_DEFAULT_SECRET_KEY
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    ALGORITHM: str = "HS256"

    # ── CORS ─────────────────────────────────────────────────
    CORS_ORIGINS: str = '["http://localhost:5173","http://127.0.0.1:5173","http://localhost:3000"]'

    @property
    def cors_origins_list(self) -> List[str]:
        """Parse CORS origins from JSON string, including loopback 127.0.0.1 alias for local dev."""
        try:
            origins = json.loads(self.CORS_ORIGINS)
            if not isinstance(origins, list):
                origins = ["http://localhost:5173"]
        except (json.JSONDecodeError, TypeError):
            origins = ["http://localhost:5173"]

        expanded = list(origins)
        for origin in origins:
            if isinstance(origin, str) and origin.startswith("http://localhost:"):
                loopback = origin.replace("http://localhost:", "http://127.0.0.1:", 1)
                if loopback not in expanded:
                    expanded.append(loopback)
        return expanded

    # ── File Upload ──────────────────────────────────────────
    UPLOAD_DIR: str = "./uploads"
    MAX_UPLOAD_SIZE_MB: int = 50

    # ── Matching Thresholds ──────────────────────────────────
    # These are configurable so they can be calibrated with
    # actual BOM data. Values are percentages (0-100).
    FUZZY_MATCH_THRESHOLD: int = 75
    HIGH_CONFIDENCE_THRESHOLD: int = 90
    MEDIUM_CONFIDENCE_THRESHOLD: int = 70
    LOW_CONFIDENCE_THRESHOLD: int = 50

    # ── EOL & Risk Alert Thresholds ──────────────────────────
    EOL_ALERT_THRESHOLD_YEARS: int = 2
    EOL_CRITICAL_DAYS: int = 90
    EOL_HIGH_DAYS: int = 180
    EOL_WARNING_DAYS: int = 365
    RISK_CRITICAL_THRESHOLD: float = 80.0
    RISK_HIGH_THRESHOLD: float = 60.0
    MAX_BOM_ROWS: int = 5000

    # ── AI Provider ──────────────────────────────────────────
    AI_PROVIDER: str = "gemini"           # gemini | openai | anthropic | ollama
    AI_API_KEY: str = ""                  # Loaded from .env, NEVER exposed to frontend
    AI_MODEL: str = "gemini-3.6-flash"    # Model identifier for the chosen provider
    AI_MAX_CANDIDATES: int = 10           # Max candidates sent to the AI for analysis
    AI_TIMEOUT_SECONDS: int = 30          # Timeout for AI API calls

    # ── DigiKey Integration ──────────────────────────────────
    DIGIKEY_CLIENT_ID: str = ""
    DIGIKEY_CLIENT_SECRET: str = ""
    DIGIKEY_LOCALE_SITE: str = "US"
    DIGIKEY_LOCALE_CURRENCY: str = "USD"
    DIGIKEY_LOCALE_LANGUAGE: str = "en"

    # ── Lifecycle Provider & Retention Policy ─────────────────
    # Options: "mock" (default for offline dev & tests) | "digikey"
    LIFECYCLE_PROVIDER: str = "mock"
    # Optional global cache TTL override in days. Note: when
    # DIGIKEY_PERSISTENT_STORAGE_CONFIRMED is False, DigiKey DB cache reuse is
    # still strictly capped by DIGIKEY_CACHE_MAX_AGE_HOURS (never indefinite).
    LIFECYCLE_CACHE_TTL_DAYS: Optional[int] = None

    # DigiKey API retention gate: remains False until the signed Developer Portal
    # agreement / written permission for persistent storage is verified.
    DIGIKEY_PERSISTENT_STORAGE_CONFIRMED: bool = False
    # Application freshness threshold (hours) before DigiKey cached records become STALE
    DIGIKEY_CACHE_FRESH_HOURS: int = 12
    # Maximum short-term retention ceiling (hours) when persistent storage is unconfirmed
    DIGIKEY_CACHE_MAX_AGE_HOURS: int = 24
    # Optional application freshness warning threshold (days) for historical Nexar records
    HISTORICAL_NEXAR_STALE_DAYS: Optional[int] = None

    # ── Phase 8D Outbound Guard & Subscription Gates ─────────
    # Fail-closed guard blocking unmocked external HTTP calls (DigiKey / Gemini / Nexar)
    BLOCK_EXTERNAL_APIS: bool = False
    # Remains False until ProductChangeNotifications subscription & terms are confirmed
    DIGIKEY_PCN_ENDPOINT_CONFIRMED: bool = False

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": True,
        "extra": "ignore",
    }

    @property
    def is_production(self) -> bool:
        """True when running in production mode (ENVIRONMENT=production or DEBUG=False)."""
        return (self.ENVIRONMENT or "").strip().lower() == "production" or (not self.DEBUG)

    def is_using_default_secret(self) -> bool:
        """True if SECRET_KEY still matches the insecure placeholder string."""
        return (self.SECRET_KEY or "").strip() == INSECURE_DEFAULT_SECRET_KEY

    @model_validator(mode="after")
    def validate_security_settings(self) -> "Settings":
        """Enforce strong JWT/CORS configuration in production while preserving local dev workflows."""
        alg = (self.ALGORITHM or "").strip().upper()
        if alg not in _ALLOWED_JWT_ALGORITHMS:
            raise ValueError(f"Unsupported JWT algorithm '{self.ALGORITHM}'. Allowed: {sorted(_ALLOWED_JWT_ALGORITHMS)}")
        if self.ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
            raise ValueError("ACCESS_TOKEN_EXPIRE_MINUTES must be a positive integer.")

        secret = (self.SECRET_KEY or "").strip()
        if self.is_production:
            if secret in _WEAK_SECRET_VALUES or len(secret) < 32:
                raise ValueError(
                    "Production configuration requires a strong unique SECRET_KEY (at least 32 characters)."
                )
            if "*" in self.cors_origins_list:
                raise ValueError("Wildcard CORS origin '*' is prohibited in production mode.")
        elif secret == INSECURE_DEFAULT_SECRET_KEY:
            logger.warning(
                "Development configuration is using the placeholder SECRET_KEY. "
                "Rotate SECRET_KEY before setting ENVIRONMENT=production or DEBUG=false."
            )
        return self


# Singleton instance
settings = Settings()
