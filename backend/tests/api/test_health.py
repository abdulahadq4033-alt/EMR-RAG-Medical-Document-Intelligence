"""API tests for health endpoints, correlation IDs, and consistent error envelopes."""

from fastapi import status
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.routes.health import get_db_health_checker
from app.core.config import Settings
from app.core.exceptions import AppError
from app.main import create_app


def test_liveness_returns_ok_and_preserves_valid_request_id(
    api_client: TestClient,
) -> None:
    resp = api_client.get(
        "/api/v1/health/live",
        headers={"X-Request-ID": "trace-abc-123"},
    )
    assert resp.status_code == status.HTTP_200_OK
    assert resp.headers["X-Request-ID"] == "trace-abc-123"
    body = resp.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"


def test_invalid_request_id_is_replaced_with_uuid(api_client: TestClient) -> None:
    resp = api_client.get(
        "/api/v1/health/live",
        headers={"X-Request-ID": "bad header with spaces\n"},
    )
    assert resp.status_code == status.HTTP_200_OK
    generated = resp.headers["X-Request-ID"]
    assert generated
    assert "bad header" not in generated


def test_readiness_returns_200_when_database_is_up(unit_settings: Settings) -> None:
    app = create_app(unit_settings)
    app.dependency_overrides[get_db_health_checker] = lambda: (lambda: True)
    client = TestClient(app)

    resp = client.get("/api/v1/health/ready")
    assert resp.status_code == status.HTTP_200_OK
    assert resp.json() == {"status": "ready", "checks": {"database": "up"}}


def test_readiness_returns_503_without_leaking_secrets_when_db_down(
    unit_settings: Settings,
) -> None:
    app = create_app(unit_settings)
    app.dependency_overrides[get_db_health_checker] = lambda: (lambda: False)
    client = TestClient(app)

    resp = client.get("/api/v1/health/ready")
    assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert resp.json() == {"status": "not_ready", "checks": {"database": "down"}}
    assert "unit-app-password" not in resp.text
    assert "postgresql" not in resp.text.lower()


def test_not_found_uses_standard_error_envelope(api_client: TestClient) -> None:
    resp = api_client.get(
        "/api/v1/does-not-exist",
        headers={"X-Request-ID": "req-404-check"},
    )
    assert resp.status_code == status.HTTP_404_NOT_FOUND
    assert resp.headers["X-Request-ID"] == "req-404-check"
    assert resp.json() == {
        "error": {
            "code": "RESOURCE_NOT_FOUND",
            "message": "Not Found",
            "request_id": "req-404-check",
            "details": [],
        }
    }


def test_app_error_validation_and_unhandled_error_envelopes(
    unit_settings: Settings,
) -> None:
    class SamplePayload(BaseModel):
        count: int

    app = create_app(unit_settings)

    @app.get("/api/v1/_test/app-error")
    def raise_app_error() -> None:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="DUPLICATE_STATE",
            message="Resource state conflict.",
            details=[{"field": "status"}],
        )

    @app.post("/api/v1/_test/validate")
    def validate_body(payload: SamplePayload) -> dict[str, int]:
        return {"count": payload.count}

    @app.get("/api/v1/_test/crash")
    def crash() -> None:
        raise RuntimeError("sensitive internal detail: unit-app-password")

    client = TestClient(app, raise_server_exceptions=False)

    err_resp = client.get("/api/v1/_test/app-error", headers={"X-Request-ID": "r1"})
    assert err_resp.status_code == status.HTTP_409_CONFLICT
    assert err_resp.json()["error"]["code"] == "DUPLICATE_STATE"
    assert err_resp.json()["error"]["request_id"] == "r1"

    val_resp = client.post(
        "/api/v1/_test/validate",
        json={"count": "not-an-int"},
        headers={"X-Request-ID": "r2"},
    )
    assert val_resp.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert val_resp.json()["error"]["code"] == "VALIDATION_ERROR"
    assert val_resp.json()["error"]["request_id"] == "r2"
    assert len(val_resp.json()["error"]["details"]) == 1

    crash_resp = client.get("/api/v1/_test/crash", headers={"X-Request-ID": "r3"})
    assert crash_resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert crash_resp.json() == {
        "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected error occurred.",
            "request_id": "r3",
            "details": [],
        }
    }
    assert "unit-app-password" not in crash_resp.text
