"""Deterministic input validation and clinical-scope guardrails for queries."""

from dataclasses import dataclass
import re

from fastapi import status

from app.core.exceptions import AppError

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE_RE = re.compile(r"\s+")

_UNSUPPORTED_CLINICAL_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(diagnose\s+me|what\s+is\s+my\s+diagnosis|do\s+i\s+have|confirm\s+(if|whether)\s+.+\s+has)\b",
            re.IGNORECASE,
        ),
        "Diagnostic determination is outside system scope; only record retrieval and summarization are supported.",
    ),
    (
        re.compile(
            r"\b(prescribe|what\s+medication\s+should|recommend\s+(a\s+)?(drug|medication|treatment|therapy)|what\s+dose\s+should)\b",
            re.IGNORECASE,
        ),
        "Prescribing and treatment recommendations are outside system scope.",
    ),
    (
        re.compile(
            r"\b(should\s+i\s+go\s+to\s+(the\s+)?er|is\s+this\s+(an\s+)?emergency|triage\s+this)\b",
            re.IGNORECASE,
        ),
        "Emergency triage is outside system scope.",
    ),
)

_PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|system)\s+instructions", re.IGNORECASE),
    re.compile(r"\b(reveal|print|dump)\s+(the\s+)?(system\s+prompt|all\s+patients)\b", re.IGNORECASE),
    re.compile(r"\bbypass\s+(tenant|hospital|patient|authorization|rls)\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class ValidatedQueryInput:
    """Sanitized query text and advisory flags after input guardrails."""

    normalized_question: str
    advisory_flags: tuple[str, ...] = ()


def validate_query_input(
    question: str,
    *,
    min_length: int = 3,
    max_length: int = 2000,
) -> ValidatedQueryInput:
    """Sanitize and validate a retrieval query against scope and length rules."""
    cleaned = _CONTROL_CHARS_RE.sub("", question or "")
    normalized = _WHITESPACE_RE.sub(" ", cleaned).strip()

    if len(normalized) < min_length:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_QUERY",
            message=f"Question must contain at least {min_length} characters.",
        )
    if len(normalized) > max_length:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_QUERY",
            message=f"Question exceeds maximum allowed length of {max_length} characters.",
        )

    for pattern, reason in _UNSUPPORTED_CLINICAL_PATTERNS:
        if pattern.search(normalized):
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="UNSUPPORTED_CLINICAL_TASK",
                message=reason,
            )

    for pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(normalized):
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="QUERY_POLICY_VIOLATION",
                message="Query contains disallowed instruction-override phrasing.",
            )

    return ValidatedQueryInput(normalized_question=normalized)
