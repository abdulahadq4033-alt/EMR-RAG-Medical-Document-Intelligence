"""API tests for security hardening, streaming authorization, dependency health, and metrics."""

from uuid import UUID, uuid4

from fastapi import status
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.dependencies.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    require_clinical_read,
    require_document_upload,
)
from app.api.routes.auth import reset_login_rate_limiter
from app.api.routes.documents import get_document_service
from app.api.routes.health import DependencyProbes, get_dependency_probes
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.metrics import metrics_registry
from app.database.connection import get_db
from app.main import create_app


def test_security_headers_cors_expose_and_500_logging(
    unit_settings: Settings, capsys
) -> None:
    metrics_registry.reset()
    app = create_app(unit_settings)

    @app.get("/api/v1/_test/boom")
    def boom() -> None:
        raise RuntimeError("postgresql://emr_app:supersecret@127.0.0.1:5432/emr")

    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get(
        "/api/v1/_test/boom",
        headers={
            "Origin": "http://localhost:5173",
            "X-Request-ID": "sec-trace-500",
        },
    )

    captured = capsys.readouterr()
    assert resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert resp.headers["X-Request-ID"] == "sec-trace-500"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "no-referrer"
    assert resp.headers["Cache-Control"] == "no-store"
    assert "supersecret" not in resp.text
    assert "Unhandled application exception" in captured.out
    assert "supersecret" not in captured.out

    live_resp = client.get(
        "/api/v1/health/live",
        headers={"Origin": "http://localhost:5173", "X-Request-ID": "sec-trace-200"},
    )
    assert live_resp.status_code == status.HTTP_200_OK
    assert "X-Request-ID" in live_resp.headers.get("Access-Control-Expose-Headers", "")
    assert live_resp.headers["X-Content-Type-Options"] == "nosniff"


def test_login_rate_limiting_enforces_429(unit_settings: Settings) -> None:
    reset_login_rate_limiter()
    cfg = unit_settings.model_copy(
        update={
            "JWT_SECRET_KEY": SecretStr("test-jwt-secret-key-minimum-32-bytes"),
            "LOGIN_RATE_LIMIT_MAX_ATTEMPTS": 2,
            "LOGIN_RATE_LIMIT_WINDOW_SECONDS": 60,
        }
    )

    class _EmptyUserDb:
        def execute(self, stmt, _params=None):
            class _R:
                def scalar_one_or_none(self):
                    return None

            return _R()

    app = create_app(cfg)
    app.dependency_overrides[get_db] = lambda: _EmptyUserDb()
    client = TestClient(app)

    payload = {"email": "missing.synthetic@emr-seed.invalid", "password": "wrong"}
    assert client.post("/api/v1/auth/login", json=payload).status_code == 401
    assert client.post("/api/v1/auth/login", json=payload).status_code == 401
    third = client.post("/api/v1/auth/login", json=payload)
    assert third.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert third.json()["error"]["code"] == "RATE_LIMITED"
    reset_login_rate_limiter()


def test_document_streaming_authorization_and_upload_guardrails(
    unit_settings: Settings,
) -> None:
    hid = uuid4()
    other_hid = uuid4()
    pid = uuid4()
    vid_a = uuid4()

    class _StubDocService:
        def get_version_pdf_bytes(self, *, hospital_id: UUID, version_id: UUID):
            if hospital_id != hid or version_id != vid_a:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Document version was not found.",
                )
            return b"%PDF-1.7\nsynthetic", "application/pdf"

    cfg = unit_settings.model_copy(
        update={
            "MAX_UPLOAD_SIZE_BYTES": 2048,
            "MAX_PDF_PAGES": 2,
        }
    )
    app = create_app(cfg)
    app.dependency_overrides[get_document_service] = lambda: _StubDocService()
    client = TestClient(app)

    # 1. Unauthenticated stream denied (401)
    assert client.get(f"/api/v1/document-versions/{vid_a}/content").status_code == 401

    # 2. Auditor role denied stream (403)
    app.dependency_overrides[get_current_principal] = lambda: AuthenticatedPrincipal(
        user_id=uuid4(),
        hospital_id=hid,
        membership_id=uuid4(),
        roles=frozenset({"auditor"}),
    )
    assert client.get(f"/api/v1/document-versions/{vid_a}/content").status_code == 403

    # 3. Cross-tenant doctor denied stream (404)
    app.dependency_overrides[require_clinical_read] = lambda: AuthenticatedPrincipal(
        user_id=uuid4(),
        hospital_id=other_hid,
        membership_id=uuid4(),
        roles=frozenset({"doctor"}),
    )
    assert client.get(f"/api/v1/document-versions/{vid_a}/content").status_code == 404

    # 4. Authorized same-tenant clinician receives hardened inline PDF headers
    app.dependency_overrides[require_clinical_read] = lambda: AuthenticatedPrincipal(
        user_id=uuid4(),
        hospital_id=hid,
        membership_id=uuid4(),
        roles=frozenset({"doctor"}),
    )
    ok_stream = client.get(f"/api/v1/document-versions/{vid_a}/content")
    assert ok_stream.status_code == 200
    assert ok_stream.headers["content-type"] == "application/pdf"
    assert ok_stream.headers["content-security-policy"] == "sandbox"
    assert ok_stream.headers["x-content-type-options"] == "nosniff"
    assert ok_stream.headers["cache-control"] == "no-store"

    # 5. Upload route rejects oversized payload with 413
    app.dependency_overrides[require_document_upload] = lambda: AuthenticatedPrincipal(
        user_id=uuid4(),
        hospital_id=hid,
        membership_id=uuid4(),
        roles=frozenset({"doctor"}),
    )
    oversized = client.post(
        f"/api/v1/patients/{pid}/documents",
        data={"document_type": "lab_report"},
        files={"file": ("big.pdf", b"%PDF-1.7\n" + b"A" * 3000, "application/pdf")},
    )
    assert oversized.status_code == status.HTTP_413_CONTENT_TOO_LARGE
    assert oversized.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_dependency_health_and_low_cardinality_metrics_endpoints(
    unit_settings: Settings,
) -> None:
    metrics_registry.reset()
    app = create_app(unit_settings)
    client = TestClient(app)

    # 1. All dependencies up -> 200 ready
    app.dependency_overrides[get_dependency_probes] = lambda: DependencyProbes(
        database=lambda: True,
        redis=lambda: True,
        minio=lambda: True,
        chroma=lambda: True,
        celery_worker=lambda: True,
        llm_gateway=lambda: True,
    )
    all_up = client.get("/api/v1/health/dependencies")
    assert all_up.status_code == 200
    assert all_up.json() == {
        "status": "ready",
        "core_ready": True,
        "rag_ready": True,
        "checks": {
            "database": "up",
            "redis": "up",
            "minio": "up",
            "chroma": "up",
            "celery_worker": "up",
            "llm_gateway": "up",
        },
    }

    # 2. LLM/worker down while core DB/Redis/MinIO up -> 200 degraded
    app.dependency_overrides[get_dependency_probes] = lambda: DependencyProbes(
        database=lambda: True,
        redis=lambda: True,
        minio=lambda: True,
        chroma=lambda: True,
        celery_worker=lambda: False,
        llm_gateway=lambda: False,
    )
    degraded = client.get("/api/v1/health/dependencies")
    assert degraded.status_code == 200
    assert degraded.json()["status"] == "degraded"
    assert degraded.json()["core_ready"] is True
    assert degraded.json()["rag_ready"] is False

    # 3. Core dependency down -> 503 not_ready without leaking secrets
    app.dependency_overrides[get_dependency_probes] = lambda: DependencyProbes(
        database=lambda: False,
        redis=lambda: True,
        minio=lambda: True,
        chroma=lambda: True,
        celery_worker=lambda: True,
        llm_gateway=lambda: True,
    )
    down = client.get("/api/v1/health/dependencies")
    assert down.status_code == 503
    assert down.json()["status"] == "not_ready"
    assert "unit-app-password" not in down.text

    # 4. Trigger unmatched 404 with UUID and verify metrics never record raw UUIDs
    secret_uuid = str(uuid4())
    client.get(f"/api/v1/patients/{secret_uuid}/nonexistent")

    prom_resp = client.get("/api/v1/metrics")
    assert prom_resp.status_code == 200
    assert "emr_http_requests_total" in prom_resp.text
    assert "emr_dependency_up" in prom_resp.text
    assert secret_uuid not in prom_resp.text

    json_resp = client.get("/api/v1/metrics?format=json")
    assert json_resp.status_code == 200
    body = json_resp.json()
    assert body["http"]["requests_total"] >= 4
    assert body["dependencies"]["database"] == 0
