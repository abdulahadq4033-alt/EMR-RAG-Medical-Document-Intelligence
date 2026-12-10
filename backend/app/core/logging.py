"""Structured JSON logging with correlation ID propagation and secret/PHI redaction."""

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
job_id_ctx: ContextVar[str | None] = ContextVar("job_id", default=None)
task_id_ctx: ContextVar[str | None] = ContextVar("task_id", default=None)

SENSITIVE_KEY_FRAGMENTS = (
    # Credentials & secrets
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "api_key",
    "credential",
    "access_key",
    "secret_key",
    "database_url",
    "dsn",
    "broker_url",
    "result_backend",
    "jwt",
    # Synthetic patient identifiers
    "medical_record_number",
    "mrn",
    "first_name",
    "last_name",
    "full_name",
    "patient_name",
    "date_of_birth",
    "dob",
    "email",
    "phone",
    "address",
    "ssn",
    # Clinical & document content
    "extracted_text",
    "chunk_text",
    "raw_text",
    "note_body",
    "subjective",
    "objective",
    "assessment",
    "plan",
    "chief_complaint",
    "question_text",
    "question",
    "answer_text",
    "answer",
    "quote_text",
    "quote",
    "prompt",
    "formatted_context",
    "clinical_content",
)

_BEARER_OR_JWT_RE = re.compile(
    r"(?i)(?:bearer\s+[A-Za-z0-9\-._~+/]+=*|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,})"
)
_URL_CRED_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/@\s]*:)([^@\s]+)(@)")
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|secret|token|api_key|access_key|secret_key)\s*([=:])\s*([^\s,;'\"]+)"
)

_STANDARD_LOG_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys())


def redact_message_text(message: str) -> str:
    """Scrub bearer tokens, JWTs, URL passwords, and key=value secrets from log strings."""
    if not message:
        return message
    scrubbed = _URL_CRED_RE.sub(r"\1[REDACTED]\3", message)
    scrubbed = _BEARER_OR_JWT_RE.sub("[REDACTED]", scrubbed)
    scrubbed = _KV_SECRET_RE.sub(r"\1\2[REDACTED]", scrubbed)
    return scrubbed


def redact_value(key: str, value: Any) -> Any:
    """Recursively redact values associated with sensitive keys or embedded secrets."""
    lowered = key.lower()
    if any(fragment in lowered for fragment in SENSITIVE_KEY_FRAGMENTS):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(k): redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(key, item) for item in value]
    if isinstance(value, str):
        return redact_message_text(value)
    return value


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON objects with redacted messages and extras."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_message_text(record.getMessage()),
            "request_id": getattr(record, "request_id", None) or request_id_ctx.get(),
        }

        job_id = getattr(record, "job_id", None) or job_id_ctx.get()
        if job_id:
            payload["job_id"] = str(job_id)

        task_id = getattr(record, "task_id", None) or task_id_ctx.get()
        if task_id:
            payload["task_id"] = str(task_id)

        for key, value in record.__dict__.items():
            if key in _STANDARD_LOG_ATTRS or key in (
                "message",
                "asctime",
                "request_id",
                "job_id",
                "task_id",
            ):
                continue
            payload[key] = redact_value(key, value)

        if record.exc_info and record.exc_info[0] is not None:
            payload["exception_type"] = record.exc_info[0].__name__

        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger with structured JSON output."""
    root_logger = logging.getLogger()
    root_logger.setLevel(level.upper())

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)
