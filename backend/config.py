import logging
import os
from typing import List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

_DEFAULT_DEV_SECRET = "fluxcart-dev-only-secret-change-in-production-9f4a7c2e1b8d"


class Settings(BaseSettings):
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    # Security & JWT
    SECRET_KEY: str = _DEFAULT_DEV_SECRET
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./test.db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_ENABLED: bool = True
    REDIS_TIMEOUT_SECONDS: float = 0.5

    # CORS
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Google OAuth
    GOOGLE_CLIENT_ID: str = ""

    # Admin bootstrap emails (comma-separated)
    ADMIN_EMAILS: str = "admin@fluxcart.com"

    # Background dynamic pricing ticker
    PRICING_TICKER_ENABLED: bool = True
    PRICING_TICKER_INTERVAL_SECONDS: int = 30

    # Rate limiting
    AUTH_RATE_LIMIT_PER_MINUTE: int = 30

    # Referral program defaults
    REFERRAL_REWARD_AMOUNT: float = 10.0
    REFERRAL_REFEREE_DISCOUNT: float = 5.0
    REFERRAL_QUALIFYING_ORDER_MIN: float = 25.0

    # Optional Discord webhook for alerts
    DISCORD_WEBHOOK_URL: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def admin_emails_list(self) -> List[str]:
        return [e.strip().lower() for e in self.ADMIN_EMAILS.split(",") if e.strip()]

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    def validate_runtime(self) -> None:
        """Validate critical environment settings at application startup."""
        if self.is_production:
            if not self.SECRET_KEY or self.SECRET_KEY == _DEFAULT_DEV_SECRET or len(self.SECRET_KEY) < 32:
                raise RuntimeError(
                    "Invalid SECRET_KEY in production. Set a strong random SECRET_KEY (>=32 chars) in environment."
                )
            if "sqlite" in self.DATABASE_URL.lower():
                logger.warning("SQLite DATABASE_URL detected in production; PostgreSQL is recommended.")
        else:
            if self.SECRET_KEY == _DEFAULT_DEV_SECRET:
                logger.warning("Using default development SECRET_KEY. Set SECRET_KEY in .env for production.")

        if self.ACCESS_TOKEN_EXPIRE_MINUTES <= 0:
            raise RuntimeError("ACCESS_TOKEN_EXPIRE_MINUTES must be > 0.")
        if self.REFRESH_TOKEN_EXPIRE_DAYS <= 0:
            raise RuntimeError("REFRESH_TOKEN_EXPIRE_DAYS must be > 0.")
        if not self.DATABASE_URL:
            raise RuntimeError("DATABASE_URL must be configured.")


settings = Settings()
