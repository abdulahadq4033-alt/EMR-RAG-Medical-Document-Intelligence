"""Focused security & observability unit tests (log redaction, JWT, metrics, worker/gateway failures)."""

from contextlib import contextmanager
import json
import logging
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import httpx
from pydantic import SecretStr, ValidationError
import pytest

from app.ai.gateway import GenerationRequest, ModelTimeoutError, ModelUnavailableError
from app.ai.providers.http_providers import OllamaModelGateway, OpenAICompatibleGateway
from app.core.config import Settings
from app.core.logging import (
    JsonFormatter,
    job_id_ctx,
    redact_message_text,
    request_id_ctx,
    task_id_ctx,
)
from app.core.metrics import metrics_registry
from app.core.security import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
)
from app.modules.patients.repository import _escape_like_term
from app.workers import tasks
from app.workers.retry_policy import PermanentProcessingError


def test_log_redaction_scrubs_phi_clinical_keys_and_message_secrets() -> None:
    formatter = JsonFormatter()
    r_tok = request_id_ctx.set("req-sec-1")
    j_tok = job_id_ctx.set("job-sec-2")
    t_tok = task_id_ctx.set("task-sec-3")
    try:
        record = logging.LogRecord(
            name="security.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg=(
                "Auth Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signaturevalue "
                "postgres postgresql+psycopg://emr_app:TopSecretPass!@127.0.0.1:5432/emr_intelligence "
                "password=InlinePass99"
            ),
            args=(),
            exc_info=None,
        )
        record.medical_record_number = "MRN-99999"
        record.first_name = "SyntheticAlice"
        record.last_name = "SyntheticPatient"
        record.date_of_birth = "1980-01-01"
        record.extracted_text = "Confidential synthetic lab hemoglobin 11.2 g/dL"
        record.question_text = "What is the patient diagnosis?"
        record.answer_text = "Recorded hemoglobin is 11.2 g/dL."
        record.quote = "Hemoglobin 11.2 g/dL"
        record.safe_count = 3

        formatted = formatter.format(record)
        parsed = json.loads(formatted)

        assert parsed["request_id"] == "req-sec-1"
        assert parsed["job_id"] == "job-sec-2"
        assert parsed["task_id"] == "task-sec-3"
        assert parsed["safe_count"] == 3

        for sensitive_field in (
            "medical_record_number",
            "first_name",
            "last_name",
            "date_of_birth",
            "extracted_text",
            "question_text",
            "answer_text",
            "quote",
        ):
            assert parsed[sensitive_field] == "[REDACTED]"

        assert "TopSecretPass!" not in formatted
        assert "InlinePass99" not in formatted
        assert "eyJhbGciOiJIUzI1NiJ9" not in formatted
        assert "MRN-99999" not in formatted
        assert "SyntheticAlice" not in formatted
        assert "11.2 g/dL" not in formatted
    finally:
        task_id_ctx.reset(t_tok)
        job_id_ctx.reset(j_tok)
        request_id_ctx.reset(r_tok)


def test_redact_message_text_handles_redis_and_api_keys() -> None:
    raw = "Connecting to redis://:RedisPass123@127.0.0.1:6379/0 api_key=sk-test-12345"
    scrubbed = redact_message_text(raw)
    assert "RedisPass123" not in scrubbed
    assert "sk-test-12345" not in scrubbed
    assert "[REDACTED]" in scrubbed


def test_jwt_hardening_rejects_malformed_segments_and_weak_secrets() -> None:
    import base64

    weak_settings = Settings(
        _env_file=None,
        APP_ENV="development",
        JWT_SECRET_KEY=SecretStr("CHANGE_ME_LOCAL_JWT_SECRET_MIN_32_CHARS"),
    )
    with pytest.raises(ValueError, match="CHANGE_ME"):
        create_access_token(user_id=uuid4(), hospital_id=uuid4(), settings=weak_settings)

    short_settings = Settings(
        _env_file=None,
        APP_ENV="test",
        JWT_SECRET_KEY=SecretStr("too-short"),
    )
    with pytest.raises(ValueError, match="32 bytes"):
        create_access_token(user_id=uuid4(), hospital_id=uuid4(), settings=short_settings)

    valid_settings = Settings(
        _env_file=None,
        APP_ENV="test",
        JWT_SECRET_KEY=SecretStr("unit-test-jwt-secret-key-at-least-32-bytes"),
    )
    # Non-ASCII segment must raise TokenValidationError, not UnicodeEncodeError
    with pytest.raises(TokenValidationError):
        decode_access_token("abc.déf.ghi", valid_settings)

    # JSON array instead of dict in header/payload must raise TokenValidationError, not AttributeError
    import hashlib
    import hmac

    hdr = base64.urlsafe_b64encode(b"[1,2,3]").rstrip(b"=").decode("ascii")
    pld = base64.urlsafe_b64encode(b"[4,5,6]").rstrip(b"=").decode("ascii")
    sig = hmac.new(
        b"unit-test-jwt-secret-key-at-least-32-bytes",
        f"{hdr}.{pld}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
    with pytest.raises(TokenValidationError, match="object"):
        decode_access_token(f"{hdr}.{pld}.{sig_b64}", valid_settings)


def test_cors_validator_rejects_wildcard_and_invalid_schemes() -> None:
    with pytest.raises(ValidationError, match="Wildcard"):
        Settings(_env_file=None, CORS_ORIGINS=["*"])
    with pytest.raises(ValidationError, match="Invalid CORS origin"):
        Settings(_env_file=None, CORS_ORIGINS=["ftp://example.invalid"])


def test_like_wildcard_escaping_in_patient_search() -> None:
    assert _escape_like_term(r"100%_test\a") == r"100\%\_test\\a"


def test_model_gateway_timeout_and_outage_emit_metrics_and_safe_logs(caplog) -> None:
    metrics_registry.reset()

    def _timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    def _error_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    ollama = OllamaModelGateway(
        base_url="http://127.0.0.1:11434",
        model_id="medgemma-2-e4b-unverified",
        model_revision="unverified",
        prompt_version="grounded-emr-v1",
        client=httpx.Client(transport=httpx.MockTransport(_timeout_handler)),
    )
    req = GenerationRequest(
        system_prompt="System prompt secret",
        user_prompt="Patient MRN-123 question",
    )
    with caplog.at_level(logging.WARNING):
        with pytest.raises(ModelTimeoutError):
            ollama.generate(req)

    openai = OpenAICompatibleGateway(
        base_url="http://127.0.0.1:8080",
        model_id="local-llm",
        model_revision="v1",
        prompt_version="grounded-emr-v1",
        api_key="super-secret-llm-key",
        client=httpx.Client(transport=httpx.MockTransport(_error_handler)),
    )
    with caplog.at_level(logging.ERROR):
        with pytest.raises(ModelUnavailableError):
            openai.generate(req)

    snap = metrics_registry.snapshot()
    calls = {(c["provider"], c["outcome"]): c["count"] for c in snap["rag"]["gateway_calls"]}
    assert calls[("ollama", "timeout")] == 1
    assert calls[("openai_compatible", "unavailable")] == 1
    assert "super-secret-llm-key" not in caplog.text
    assert "MRN-123" not in caplog.text


def test_worker_chunk_and_index_failures_mark_failed_and_record_metrics(
    monkeypatch, caplog
) -> None:
    metrics_registry.reset()
    hid = str(uuid4())
    vid = str(uuid4())
    marked: list[tuple[UUID, UUID, str]] = []

    @contextmanager
    def _fake_scope():
        yield MagicMock()

    class _FailingChunkSvc:
        def __init__(self, **_kwargs) -> None:
            pass

        def chunk_and_embed_version(self, **_kwargs):
            raise PermanentProcessingError("NO_EXTRACTED_PAGES", "No extracted pages")

    monkeypatch.setattr(tasks, "session_scope", _fake_scope)
    monkeypatch.setattr(tasks, "build_embedding_adapter", lambda _s: MagicMock())
    monkeypatch.setattr(tasks, "DocumentChunkingService", _FailingChunkSvc)
    monkeypatch.setattr(
        tasks,
        "_mark_version_pipeline_failed",
        lambda *, hospital_id, document_version_id, error_code: marked.append(
            (hospital_id, document_version_id, error_code)
        ),
    )

    with caplog.at_level(logging.ERROR):
        with pytest.raises(PermanentProcessingError):
            tasks.chunk_and_embed_document_version.run(hid, vid)

    assert marked == [(UUID(hid), UUID(vid), "NO_EXTRACTED_PAGES")]
    snap = metrics_registry.snapshot()
    events = {
        (e["stage"], e["outcome"], e["error_code"]): e["count"]
        for e in snap["processing"]["events"]
    }
    assert events[("chunking_embedding", "failed", "NO_EXTRACTED_PAGES")] == 1
    assert "Chunking/embedding stage failed" in caplog.text
