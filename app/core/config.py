"""Application settings loaded from environment variables and .env files."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the policy assistant."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = Field(default="0.0.0.0", description="Server bind address.")
    port: int = Field(default=8000, ge=1, le=65535, description="Server port.")
    log_level: str = Field(default="INFO", description="Python logging level.")
    policies_dir: Path = Field(
        default=Path("data/policies"),
        description="Directory with Markdown policy documents.",
    )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
