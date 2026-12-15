"""Centralized environment settings for TalentPulse.

Every external API key or cloud credential is optional so the entire pipeline
and backend can run locally with zero external accounts or secrets.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application and pipeline settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Local storage & reporting thresholds
    DATA_DIR: Path = Field(default=Path("data"))
    MIN_SEGMENT_N: int = Field(default=30, ge=1)

    # Hugging Face private dataset for persistent state & artifacts (optional)
    HF_TOKEN: str | None = Field(default=None)
    HF_STATE_REPO: str | None = Field(default=None)
    # Optional public HF Dataset used when git repo size passes ~500 MB archival threshold
    HF_PUBLIC_GOLD_REPO: str | None = Field(default=None)

    # Adzuna API credentials (optional; Adzuna source is skipped when unset)
    ADZUNA_APP_ID: str | None = Field(default=None)
    ADZUNA_APP_KEY: str | None = Field(default=None)

    # Jooble API credentials (optional; Jooble source is skipped when unset)
    JOOBLE_API_KEY: str | None = Field(default=None)
    JOOBLE_COUNTRY_HOST: str = Field(default="in.jooble.org")

    # GitHub REST token for Hype vs Hiring telemetry (optional; raises rate limit to 5000/hr)
    GITHUB_TOKEN: str | None = Field(default=None)

    # OpenAI-compatible LLM client settings (optional; template fallback when unset)
    LLM_BASE_URL: str | None = Field(default=None)
    LLM_API_KEY: str | None = Field(default=None)
    LLM_MODEL: str | None = Field(default=None)
    LLM_MAX_TOKENS: int = Field(default=650, ge=64, le=4096)

    # FastAPI runtime & abuse protection
    PUBLIC_DATA_DIR: Path = Field(default=Path("frontend/public/data"))
    ALLOWED_ORIGINS: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")
    ALLOWED_ORIGIN_REGEX: str | None = Field(default=r"https://.*\.vercel\.app")
    MAX_BODY_BYTES: int = Field(default=2_097_152, ge=1024)
    MAX_PDF_PAGES: int = Field(default=10, ge=1, le=50)
    RATE_LIMIT_DEFAULT: str = Field(default="60/minute")
    RATE_LIMIT_HEAVY: str = Field(default="12/minute")

    @property
    def bronze_dir(self) -> Path:
        """Directory storing daily raw Bronze Parquet partitions."""
        return self.DATA_DIR / "bronze"

    @property
    def state_prev_dir(self) -> Path:
        """Directory holding the previous run's state downloaded before dbt runs."""
        return self.DATA_DIR / "state" / "prev"

    @property
    def state_next_dir(self) -> Path:
        """Directory holding the updated state written after dbt finishes."""
        return self.DATA_DIR / "state" / "next"

    @property
    def artifacts_dir(self) -> Path:
        """Directory holding ML model and embedding artifacts."""
        return self.DATA_DIR / "artifacts"

    @property
    def duckdb_path(self) -> Path:
        """Local DuckDB warehouse file path."""
        return self.DATA_DIR / "talentpulse.duckdb"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
