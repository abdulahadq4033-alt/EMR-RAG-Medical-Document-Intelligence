"""Pydantic schemas for patient documents, versions, and processing jobs."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

DocumentType = Literal[
    "lab_report",
    "prescription",
    "discharge_summary",
    "progress_note",
    "imaging_report",
    "other",
]


class DocumentUploadResponse(BaseModel):
    """202 Accepted response payload for asynchronous document ingestion."""

    document_id: UUID
    document_version_id: UUID
    processing_job_id: UUID
    status: str


class DocumentResponse(BaseModel):
    """Public document metadata (never exposes internal storage keys)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hospital_id: UUID
    patient_id: UUID
    document_type: str
    display_name: str
    status: str
    created_by: UUID
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    """Paginated list of authorized patient documents."""

    items: list[DocumentResponse]
    total: int
    limit: int
    offset: int


class DocumentVersionResponse(BaseModel):
    """Public version provenance metadata without internal MinIO object_key."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    version_number: int
    sha256: str
    mime_type: str
    size_bytes: int
    page_count: int
    processing_status: str
    uploaded_by: UUID
    uploaded_at: datetime


class ProcessingJobResponse(BaseModel):
    """Asynchronous document processing job status."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_version_id: UUID
    job_type: str
    status: str
    attempt_count: int
    error_code: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class DocumentPageResponse(BaseModel):
    """Extracted document page text, provenance, and quality indicators."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_version_id: UUID
    page_number: int
    extracted_text: str
    extraction_method: str
    pipeline_version: str
    char_count: int
    replacement_char_count: int
    ocr_confidence: Decimal | None
    quality_score: Decimal
    quality_warnings: list[str]
    extracted_at: datetime
