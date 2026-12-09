"""Integration tests for live PostgreSQL connectivity and SQLAlchemy session lifecycle."""

import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.database.connection import check_database_health, get_db, session_scope
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.mark.integration
def test_live_database_health_and_session_lifecycle() -> None:
    assert check_database_health() is True

    gen = get_db()
    db = next(gen)
    row = db.execute(text("SELECT current_user, current_database()")).fetchone()
    assert row == ("emr_app", "emr_intelligence")
    gen.close()


@pytest.mark.integration
def test_session_scope_rolls_back_on_exception() -> None:
    with pytest.raises(RuntimeError, match="boom"):
        with session_scope() as db:
            db.execute(text("SELECT 1"))
            raise RuntimeError("boom")

    assert check_database_health() is True


@pytest.mark.integration
def test_live_readiness_endpoint_returns_200() -> None:
    app = create_app(get_settings())
    client = TestClient(app)

    resp = client.get("/api/v1/health/ready")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "checks": {"database": "up"}}
