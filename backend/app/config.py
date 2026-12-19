"""Environment-based settings.

Values come from real environment variables first, then the repo-root .env.
Postgres runs locally; the defaults point at localhost:5432.
Set DATABASE_URL to override all POSTGRES_* values.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE), env_file_encoding="utf-8", extra="ignore"
    )

    postgres_user: str = "bank"
    postgres_password: str = "bank"
    postgres_db: str = "bank"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    # Optional full override, e.g. postgresql://bank:bank@db:5432/bank
    database_url_override: str | None = Field(default=None, validation_alias="DATABASE_URL")

    frontend_dir: str = str(REPO_ROOT / "frontend")
    admin_email: str | None = Field(default=None, validation_alias="ADMIN_EMAIL")
    admin_password: str | None = Field(default=None, validation_alias="ADMIN_PASSWORD")
    # Shared password used when provisioning customer credentials.
    customer_password: str | None = Field(default=None, validation_alias="CUSTOMER_PASSWORD")
    cookie_secure: bool = Field(default=True, validation_alias="COOKIE_SECURE")

    # Used by the broken-mode transfer in a later phase.
    broken_delay_ms: int = 50

    db_pool_min_size: int = 2
    # Simulations run up to 50 threads; each needs a connection while it works.
    db_pool_max_size: int = 40
    db_pool_timeout: float = 30.0
    lock_timeout_s: float = 30.0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        return (
            f"postgresql://{quote(self.postgres_user, safe='')}:"
            f"{quote(self.postgres_password, safe='')}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()
