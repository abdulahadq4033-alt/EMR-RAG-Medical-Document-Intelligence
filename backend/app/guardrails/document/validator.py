"""Deterministic PDF upload validation and filename sanitization guardrails."""

from dataclasses import dataclass
import hashlib
from pathlib import PurePath
import re

from fastapi import status
import pymupdf

from app.core.exceptions import AppError

ALLOWED_MIME_TYPES = frozenset({"application/pdf", "application/x-pdf"})
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class ValidatedPdf:
    """Validated PDF upload metadata without inline text extraction or OCR."""

    display_name: str
    mime_type: str
    size_bytes: int
    page_count: int
    sha256: str


def sanitize_display_name(raw_name: str | None, fallback_filename: str | None) -> str:
    """Sanitize a display label, stripping paths and control characters."""
    candidate = (raw_name or "").strip() or (fallback_filename or "").strip()
    # Strip any Windows or POSIX path prefix
    base = PurePath(candidate.replace("\\", "/")).name
    cleaned = _CONTROL_CHARS.sub(" ", base)
    cleaned = _WHITESPACE.sub(" ", cleaned).strip()
    if not cleaned:
        return "uploaded-document.pdf"
    return cleaned[:255]


def validate_pdf_upload(
    *,
    content: bytes,
    filename: str | None,
    declared_content_type: str | None,
    display_name: str | None,
    max_size_bytes: int,
    max_pdf_pages: int,
) -> ValidatedPdf:
    """Validate uploaded PDF extension, MIME, signature, size, encryption, and page count."""
    if not content:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="EMPTY_FILE",
            message="Uploaded file is empty.",
        )

    size_bytes = len(content)
    if size_bytes > max_size_bytes:
        raise AppError(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="PAYLOAD_TOO_LARGE",
            message=f"File exceeds maximum allowed size of {max_size_bytes} bytes.",
        )

    ext = PurePath((filename or "").replace("\\", "/")).suffix.lower()
    if ext != ".pdf":
        raise AppError(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="UNSUPPORTED_MEDIA_TYPE",
            message="Only .pdf files are supported.",
        )

    normalized_mime = (declared_content_type or "").split(";")[0].strip().lower()
    if normalized_mime not in ALLOWED_MIME_TYPES:
        raise AppError(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="UNSUPPORTED_MEDIA_TYPE",
            message="Unsupported content type; expected application/pdf.",
        )

    if b"%PDF-" not in content[:1024]:
        raise AppError(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="INVALID_FILE_SIGNATURE",
            message="File signature does not match a valid PDF header.",
        )

    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise AppError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="INVALID_PDF",
            message="Uploaded PDF could not be parsed.",
        ) from exc

    try:
        if doc.needs_pass or doc.is_encrypted:
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="ENCRYPTED_PDF_UNSUPPORTED",
                message="Encrypted or password-protected PDFs are not supported.",
            )
        page_count = int(doc.page_count)
        if page_count < 1:
            raise AppError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="INVALID_PDF",
                message="PDF contains no pages.",
            )
        if page_count > max_pdf_pages:
            raise AppError(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                code="PDF_PAGE_LIMIT_EXCEEDED",
                message=f"PDF exceeds maximum allowed page count of {max_pdf_pages}.",
            )
    finally:
        doc.close()

    digest = hashlib.sha256(content).hexdigest()
    safe_name = sanitize_display_name(display_name, filename)
    return ValidatedPdf(
        display_name=safe_name,
        mime_type="application/pdf",
        size_bytes=size_bytes,
        page_count=page_count,
        sha256=digest,
    )
