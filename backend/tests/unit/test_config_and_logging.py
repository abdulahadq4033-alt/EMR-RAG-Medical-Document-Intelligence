"""Unit tests for typed configuration, structured logging, and SQLAlchemy base."""

import json
import logging

from pydantic import SecretStr, ValidationError
import pytest

from app.core.config import Settings
from app.core.logging import JsonFormatter, request_id_ctx
from app.database.base import Base


def test_settings_build_distinct_app_and_alembic_urls(unit_settings: Settings) -> None:
    app_url = unit_settings.sqlalchemy_database_url
    alembic_url = unit_settings.alembic_database_url

    assert app_url.drivername == "postgresql+psycopg"
    assert app_url.username == "emr_app"
    assert app_url.database == "emr_intelligence"
    assert alembic_url.username == "emr_admin"
    assert alembic_url.database == "emr_intelligence"

    # SecretStr should prevent accidental credential printing in repr
    rendered = repr(unit_settings)
    assert "unit-app-password" not in rendered
    assert "unit-admin-password" not in rendered


def test_missing_passwords_fail_clearly() -> None:
    cfg = Settings(
        _env_file=None,
        POSTGRES_PASSWORD=None,
        EMR_APP_PASSWORD=SecretStr(""),
    )
    with pytest.raises(ValueError, match="EMR_APP_PASSWORD"):
        _ = cfg.sqlalchemy_database_url
    with pytest.raises(ValueError, match="POSTGRES_PASSWORD"):
        _ = cfg.alembic_database_url


def test_invalid_log_level_fails_validation() -> None:
    with pytest.raises(ValidationError, match="LOG_LEVEL"):
        Settings(_env_file=None, LOG_LEVEL="VERBOSE")


def test_json_formatter_includes_request_id_and_redacts_secrets() -> None:
    formatter = JsonFormatter()
    token = request_id_ctx.set("req-12345")
    try:
        record = logging.LogRecord(
            name="test.logger",
            level=logging.INFO,
            pathname=__file__,
            lineno=10,
            msg="DB check",
            args=(),
            exc_info=None,
        )
        record.password = "super-secret"
        record.nested = {"api_key": "abc", "safe": "ok"}

        parsed = json.loads(formatter.format(record))
        assert parsed["request_id"] == "req-12345"
        assert parsed["password"] == "[REDACTED]"
        assert parsed["nested"]["api_key"] == "[REDACTED]"
        assert parsed["nested"]["safe"] == "ok"
    finally:
        request_id_ctx.reset(token)


def test_declarative_base_has_alembic_naming_convention() -> None:
    assert set(Base.metadata.naming_convention.keys()) == {
        "ix",
        "uq",
        "ck",
        "fk",
        "pk",
    }
