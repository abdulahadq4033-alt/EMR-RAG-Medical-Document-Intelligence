"""Shared pytest fixtures for backend unit, API, and integration tests."""

from pathlib import Path
import sys

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture
def unit_settings() -> Settings:
    """Provide isolated test settings without reading the local .env file."""
    return Settings(
        _env_file=None,
        APP_ENV="test",
        LOG_LEVEL="INFO",
        POSTGRES_HOST="127.0.0.1",
        POSTGRES_PORT=5432,
        POSTGRES_DB="emr_intelligence",
        POSTGRES_USER="emr_admin",
        POSTGRES_PASSWORD="unit-admin-password",
        EMR_APP_USER="emr_app",
        EMR_APP_PASSWORD="unit-app-password",
    )


@pytest.fixture
def api_client(unit_settings: Settings) -> TestClient:
    """Create a FastAPI TestClient wired with isolated test settings."""
    app = create_app(unit_settings)
    return TestClient(app)
