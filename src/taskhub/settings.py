"""Settings (pydantic-settings) — agent_05_ops OWNS this file.

Contract:

    class Settings(BaseSettings):
        database_url: str
        jwt_secret: str
        jwt_algorithm: str
        access_token_expire_minutes: int
        cors_origins: list[str]
        docs_url: str | None
        redoc_url: str | None
        environment: Literal["dev", "prod"]

    def get_settings() -> Settings  # cached
"""
from __future__ import annotations

import logging
import warnings
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("taskhub.settings")

_DEV_JWT_SECRET = "dev-secret-CHANGE-IN-PRODUCTION"


class Settings(BaseSettings):
    """Runtime configuration from env / .env / defaults.

    All env vars are prefixed with ``TASKHUB_`` (e.g. ``TASKHUB_JWT_SECRET``).
    """

    model_config = SettingsConfigDict(env_prefix="TASKHUB_", env_file=".env")

    database_url: str = "sqlite+aiosqlite:///./taskhub.db"
    jwt_secret: str = _DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # CORS — demo default is wide open. In prod set a real list.
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # OpenAPI docs. Set either to None to hide that endpoint in prod.
    docs_url: str | None = "/docs"
    redoc_url: str | None = "/redoc"

    environment: Literal["dev", "prod"] = "dev"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors(cls, v: object) -> object:
        """Accept comma-separated env var `TASKHUB_CORS_ORIGINS=a,b,c`."""
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @model_validator(mode="after")
    def _warn_on_dev_secret_in_prod(self) -> "Settings":
        """Warn (don't crash) if prod is using the dev JWT secret."""
        if self.environment == "prod" and self.jwt_secret == _DEV_JWT_SECRET:
            msg = (
                "TASKHUB_JWT_SECRET is still the development default while "
                "TASKHUB_ENVIRONMENT=prod — tokens are trivially forgeable. "
                "Set a real secret."
            )
            warnings.warn(msg, RuntimeWarning, stacklevel=2)
            logger.warning(msg)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
