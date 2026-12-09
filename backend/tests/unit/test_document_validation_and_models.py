"""Unit tests for Task 07 PDF upload validation and document ORM models."""

import warnings

import pymupdf
import pytest
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import configure_mappers

from app.core.exceptions import AppError
from app.database.base import Base
from app.guardrails.document.validator import (
    sanitize_display_name,
    validate_pdf_upload,
)
import app.models  # noqa: F401
from app.models import Document, DocumentVersion, ProcessingJob


def _make_pdf_bytes(num_pages: int = 1, encrypt: bool = False) -> bytes:
    doc = pymupdf.open()
    for idx in range(num_pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Synthetic medical record page {idx + 1}")
    try:
        if encrypt:
            return doc.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                user_pw="secret",
                owner_pw="owner",
            )
        return doc.tobytes()
    finally:
        doc.close()


def test_document_models_registered_and_restrict_fks() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        configure_mappers()

    assert {"documents", "document_versions", "processing_jobs"}.issubset(
        set(Base.metadata.tables.keys())
    )
    for model in (Document, DocumentVersion, ProcessingJob):
        for fk in model.__table__.foreign_keys:
            assert fk.ondelete == "RESTRICT"


def test_sanitize_display_name_strips_paths_and_control_chars() -> None:
    assert sanitize_display_name(r"..\..\evil\lab\report.pdf", "fallback.pdf") == "report.pdf"
    assert sanitize_display_name("  Lab\x00  Report\t1.pdf  ", None) == "Lab Report 1.pdf"
    assert sanitize_display_name("", None) == "uploaded-document.pdf"


def test_validate_pdf_upload_accepts_valid_pdf() -> None:
    pdf_bytes = _make_pdf_bytes(num_pages=2)
    result = validate_pdf_upload(
        content=pdf_bytes,
        filename="synthetic_lab.pdf",
        declared_content_type="application/pdf",
        display_name="Synthetic Lab Report",
        max_size_bytes=1024 * 1024,
        max_pdf_pages=10,
    )
    assert result.display_name == "Synthetic Lab Report"
    assert result.mime_type == "application/pdf"
    assert result.size_bytes == len(pdf_bytes)
    assert result.page_count == 2
    assert len(result.sha256) == 64


def test_validate_pdf_upload_rejects_invalid_files() -> None:
    valid_pdf = _make_pdf_bytes(num_pages=1)

    with pytest.raises(AppError, match="empty") as empty_err:
        validate_pdf_upload(
            content=b"",
            filename="a.pdf",
            declared_content_type="application/pdf",
            display_name=None,
            max_size_bytes=1024,
            max_pdf_pages=10,
        )
    assert empty_err.value.status_code == 400

    with pytest.raises(AppError) as size_err:
        validate_pdf_upload(
            content=valid_pdf,
            filename="a.pdf",
            declared_content_type="application/pdf",
            display_name=None,
            max_size_bytes=10,
            max_pdf_pages=10,
        )
    assert size_err.value.status_code == 413

    with pytest.raises(AppError) as ext_err:
        validate_pdf_upload(
            content=valid_pdf,
            filename="notes.txt",
            declared_content_type="application/pdf",
            display_name=None,
            max_size_bytes=1024 * 1024,
            max_pdf_pages=10,
        )
    assert ext_err.value.status_code == 415

    with pytest.raises(AppError) as mime_err:
        validate_pdf_upload(
            content=valid_pdf,
            filename="notes.pdf",
            declared_content_type="text/plain",
            display_name=None,
            max_size_bytes=1024 * 1024,
            max_pdf_pages=10,
        )
    assert mime_err.value.status_code == 415

    with pytest.raises(AppError) as sig_err:
        validate_pdf_upload(
            content=b"NOT_A_PDF_PAYLOAD",
            filename="notes.pdf",
            declared_content_type="application/pdf",
            display_name=None,
            max_size_bytes=1024 * 1024,
            max_pdf_pages=10,
        )
    assert sig_err.value.code == "INVALID_FILE_SIGNATURE"

    with pytest.raises(AppError) as corrupt_err:
        validate_pdf_upload(
            content=b"%PDF-1.7\ngarbage-corrupt-content",
            filename="corrupt.pdf",
            declared_content_type="application/pdf",
            display_name=None,
            max_size_bytes=1024 * 1024,
            max_pdf_pages=10,
        )
    assert corrupt_err.value.code == "INVALID_PDF"

    encrypted_pdf = _make_pdf_bytes(num_pages=1, encrypt=True)
    with pytest.raises(AppError) as enc_err:
        validate_pdf_upload(
            content=encrypted_pdf,
            filename="locked.pdf",
            declared_content_type="application/pdf",
            display_name=None,
            max_size_bytes=1024 * 1024,
            max_pdf_pages=10,
        )
    assert enc_err.value.code == "ENCRYPTED_PDF_UNSUPPORTED"

    three_page_pdf = _make_pdf_bytes(num_pages=3)
    with pytest.raises(AppError) as page_err:
        validate_pdf_upload(
            content=three_page_pdf,
            filename="long.pdf",
            declared_content_type="application/pdf",
            display_name=None,
            max_size_bytes=1024 * 1024,
            max_pdf_pages=2,
        )
    assert page_err.value.code == "PDF_PAGE_LIMIT_EXCEEDED"
