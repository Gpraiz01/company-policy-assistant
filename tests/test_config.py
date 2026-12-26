"""Tests for environment-based configuration."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in ("HOST", "PORT", "LOG_LEVEL", "POLICIES_DIR"):
        monkeypatch.delenv(name, raising=False)


def make_settings() -> Settings:
    # Disable any local .env file so tests depend only on explicit env vars.
    return Settings(_env_file=None)


def test_default_settings():
    settings = make_settings()
    assert settings.host == "0.0.0.0"
    assert settings.port == 8000
    assert settings.log_level == "INFO"
    assert settings.policies_dir == Path("data/policies")


def test_environment_variables_override_defaults(monkeypatch):
    monkeypatch.setenv("HOST", "127.0.0.1")
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("POLICIES_DIR", "custom/policies")

    settings = make_settings()
    assert settings.host == "127.0.0.1"
    assert settings.port == 9000
    assert settings.log_level == "DEBUG"
    assert settings.policies_dir == Path("custom/policies")


@pytest.mark.parametrize("port", ["0", "70000", "abc"])
def test_invalid_port_is_rejected(monkeypatch, port):
    monkeypatch.setenv("PORT", port)
    with pytest.raises(ValidationError):
        make_settings()


def test_invalid_log_level_is_rejected(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "verbose")
    with pytest.raises(ValidationError):
        make_settings()
