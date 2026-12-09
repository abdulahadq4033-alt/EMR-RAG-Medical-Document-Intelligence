"""Document, document version, and asynchronous processing job ORM models."""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.clinical import Patient
    from app.models.hospital import Hospital
    from app.models.identity import User


class Document(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Logical patient document record scoped to a single hospital."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "document_type IN ('lab_report', 'prescription', 'discharge_summary', 'progress_note', 'imaging_report', 'other')",
            name="document_type_valid",
        ),
        CheckConstraint(
            "status IN ('active', 'archived')",
            name="status_valid",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            ondelete="RESTRICT",
            name="fk_documents_hospital_patient",
        ),
        UniqueConstraint("hospital_id", "id", name="uq_documents_hospital_id_id"),
        Index("ix_documents_hospital_patient_created", "hospital_id", "patient_id", "created_at"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    patient_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    hospital: Mapped["Hospital"] = relationship(overlaps="patient,versions")
    patient: Mapped["Patient"] = relationship(
        foreign_keys=[hospital_id, patient_id],
        overlaps="hospital,versions",
    )
    creator: Mapped["User"] = relationship(foreign_keys=[created_by])
    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document",
        foreign_keys="DocumentVersion.document_id",
        primaryjoin="and_(Document.hospital_id == DocumentVersion.hospital_id, Document.id == DocumentVersion.document_id)",
        passive_deletes="all",
        overlaps="hospital,patient",
    )


class DocumentVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Immutable uploaded file version with checksum, object key, and processing state."""

    __tablename__ = "document_versions"
    __table_args__ = (
        CheckConstraint("version_number >= 1", name="version_number_positive"),
        CheckConstraint("size_bytes > 0", name="size_bytes_positive"),
        CheckConstraint("page_count >= 1", name="page_count_positive"),
        CheckConstraint(
            "processing_status IN ('uploading', 'stored', 'queued', 'processing', 'extracted', 'indexed', 'failed', 'cancelled')",
            name="processing_status_valid",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "document_id"],
            ["documents.hospital_id", "documents.id"],
            ondelete="RESTRICT",
            name="fk_document_versions_hospital_document",
        ),
        UniqueConstraint(
            "document_id",
            "version_number",
            name="uq_document_versions_document_id_version_number",
        ),
        UniqueConstraint("object_key", name="uq_document_versions_object_key"),
        UniqueConstraint("hospital_id", "id", name="uq_document_versions_hospital_id_id"),
        Index("ix_document_versions_hospital_document", "hospital_id", "document_id"),
        Index("ix_document_versions_hospital_status", "hospital_id", "processing_status"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="queued",
        server_default=text("'queued'"),
    )
    uploaded_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    hospital: Mapped["Hospital"] = relationship(overlaps="document,jobs")
    document: Mapped["Document"] = relationship(
        back_populates="versions",
        foreign_keys=[hospital_id, document_id],
        overlaps="hospital,jobs",
    )
    uploader: Mapped["User"] = relationship(foreign_keys=[uploaded_by])
    jobs: Mapped[list["ProcessingJob"]] = relationship(
        back_populates="document_version",
        foreign_keys="ProcessingJob.document_version_id",
        primaryjoin="and_(DocumentVersion.hospital_id == ProcessingJob.hospital_id, DocumentVersion.id == ProcessingJob.document_version_id)",
        passive_deletes="all",
        overlaps="hospital,document",
    )
    pages: Mapped[list["DocumentPage"]] = relationship(
        back_populates="document_version",
        foreign_keys="DocumentPage.document_version_id",
        primaryjoin="and_(DocumentVersion.hospital_id == DocumentPage.hospital_id, DocumentVersion.id == DocumentPage.document_version_id)",
        passive_deletes="all",
        overlaps="hospital,document",
    )
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document_version",
        foreign_keys="DocumentChunk.document_version_id",
        primaryjoin="and_(DocumentVersion.hospital_id == DocumentChunk.hospital_id, DocumentVersion.id == DocumentChunk.document_version_id)",
        passive_deletes="all",
        overlaps="hospital,document,pages",
    )


class ProcessingJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Idempotent asynchronous ingestion job tracking record."""

    __tablename__ = "processing_jobs"
    __table_args__ = (
        CheckConstraint("attempt_count >= 0", name="attempt_count_nonnegative"),
        CheckConstraint(
            "job_type IN ('document_ingestion', 'reindex')",
            name="job_type_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'completed', 'failed', 'cancelled')",
            name="status_valid",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "document_version_id"],
            ["document_versions.hospital_id", "document_versions.id"],
            ondelete="RESTRICT",
            name="fk_processing_jobs_hospital_version",
        ),
        UniqueConstraint(
            "idempotency_key",
            name="uq_processing_jobs_idempotency_key",
        ),
        Index(
            "ix_processing_jobs_hospital_version",
            "hospital_id",
            "document_version_id",
        ),
        Index("ix_processing_jobs_status_created", "status", "created_at"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    job_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="document_ingestion",
        server_default=text("'document_ingestion'"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="queued",
        server_default=text("'queued'"),
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    hospital: Mapped["Hospital"] = relationship(overlaps="document_version")
    document_version: Mapped["DocumentVersion"] = relationship(
        back_populates="jobs",
        foreign_keys=[hospital_id, document_version_id],
        overlaps="hospital",
    )


class DocumentPage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Extracted page text and provenance for a specific document version."""

    __tablename__ = "document_pages"
    __table_args__ = (
        CheckConstraint("page_number >= 1", name="page_number_positive"),
        CheckConstraint(
            "extraction_method IN ('native_text', 'ocr')",
            name="extraction_method_valid",
        ),
        CheckConstraint("char_count >= 0", name="char_count_nonnegative"),
        CheckConstraint(
            "replacement_char_count >= 0",
            name="replacement_char_count_nonnegative",
        ),
        CheckConstraint(
            "ocr_confidence IS NULL OR (ocr_confidence >= 0 AND ocr_confidence <= 100)",
            name="ocr_confidence_range",
        ),
        CheckConstraint(
            "quality_score >= 0 AND quality_score <= 1",
            name="quality_score_range",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "document_version_id"],
            ["document_versions.hospital_id", "document_versions.id"],
            ondelete="RESTRICT",
            name="fk_document_pages_hospital_version",
        ),
        UniqueConstraint(
            "document_version_id",
            "page_number",
            name="uq_document_pages_document_version_id_page_number",
        ),
        UniqueConstraint(
            "hospital_id",
            "id",
            name="uq_document_pages_hospital_id_id",
        ),
        Index(
            "ix_document_pages_hospital_version_page",
            "hospital_id",
            "document_version_id",
            "page_number",
        ),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    extracted_text: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    extraction_method: Mapped[str] = mapped_column(String(32), nullable=False)
    pipeline_version: Mapped[str] = mapped_column(String(32), nullable=False)
    char_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    replacement_char_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    ocr_confidence: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2), nullable=True
    )
    quality_score: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    quality_warnings: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    hospital: Mapped["Hospital"] = relationship(overlaps="document_version,pages,chunks")
    document_version: Mapped["DocumentVersion"] = relationship(
        back_populates="pages",
        foreign_keys=[hospital_id, document_version_id],
        overlaps="hospital,chunks",
    )
    chunk_links: Mapped[list["DocumentChunkPage"]] = relationship(
        back_populates="document_page",
        foreign_keys="DocumentChunkPage.document_page_id",
        primaryjoin="and_(DocumentPage.hospital_id == DocumentChunkPage.hospital_id, DocumentPage.id == DocumentChunkPage.document_page_id)",
        passive_deletes="all",
        overlaps="hospital,document_version",
    )


class DocumentChunk(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Canonical structure-aware text chunk with versioned embedding metadata."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        CheckConstraint("chunk_index >= 0", name="chunk_index_nonnegative"),
        CheckConstraint("length(trim(text)) > 0", name="text_nonempty"),
        CheckConstraint("page_start >= 1", name="page_start_positive"),
        CheckConstraint("page_end >= page_start", name="page_end_gte_start"),
        CheckConstraint("char_offset_start >= 0", name="char_offset_start_nonnegative"),
        CheckConstraint(
            "char_offset_end >= char_offset_start",
            name="char_offset_end_gte_start",
        ),
        CheckConstraint(
            "embedding_dimension IS NULL OR embedding_dimension > 0",
            name="embedding_dimension_positive",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "document_version_id"],
            ["document_versions.hospital_id", "document_versions.id"],
            ondelete="RESTRICT",
            name="fk_document_chunks_hospital_version",
        ),
        UniqueConstraint(
            "document_version_id",
            "chunk_index",
            name="uq_document_chunks_document_version_id_chunk_index",
        ),
        UniqueConstraint(
            "hospital_id",
            "id",
            name="uq_document_chunks_hospital_id_id",
        ),
        Index(
            "ix_document_chunks_hospital_version_index",
            "hospital_id",
            "document_version_id",
            "chunk_index",
        ),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_start: Mapped[int] = mapped_column(Integer, nullable=False)
    page_end: Mapped[int] = mapped_column(Integer, nullable=False)
    char_offset_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_offset_end: Mapped[int] = mapped_column(Integer, nullable=False)
    section_heading: Mapped[str | None] = mapped_column(String(255), nullable=True)
    chunker_version: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedding_model_revision: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    embedding_dimension: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding_preprocessing_version: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    chunk_metadata: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )

    hospital: Mapped["Hospital"] = relationship(
        overlaps="document_version,pages,chunks"
    )
    document_version: Mapped["DocumentVersion"] = relationship(
        back_populates="chunks",
        foreign_keys=[hospital_id, document_version_id],
        overlaps="hospital,pages",
    )
    page_links: Mapped[list["DocumentChunkPage"]] = relationship(
        back_populates="document_chunk",
        foreign_keys="DocumentChunkPage.document_chunk_id",
        primaryjoin="and_(DocumentChunk.hospital_id == DocumentChunkPage.hospital_id, DocumentChunk.id == DocumentChunkPage.document_chunk_id)",
        passive_deletes="all",
        overlaps="hospital,document_version,chunk_links",
    )


class DocumentChunkPage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Junction mapping multi-page chunks to exact document_pages provenance."""

    __tablename__ = "document_chunk_pages"
    __table_args__ = (
        CheckConstraint("page_number >= 1", name="page_number_positive"),
        CheckConstraint("char_offset_start >= 0", name="char_offset_start_nonnegative"),
        CheckConstraint(
            "char_offset_end >= char_offset_start",
            name="char_offset_end_gte_start",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "document_chunk_id"],
            ["document_chunks.hospital_id", "document_chunks.id"],
            ondelete="RESTRICT",
            name="fk_document_chunk_pages_hospital_chunk",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "document_page_id"],
            ["document_pages.hospital_id", "document_pages.id"],
            ondelete="RESTRICT",
            name="fk_document_chunk_pages_hospital_page",
        ),
        UniqueConstraint(
            "document_chunk_id",
            "document_page_id",
            name="uq_document_chunk_pages_chunk_page",
        ),
        Index(
            "ix_document_chunk_pages_hospital_chunk",
            "hospital_id",
            "document_chunk_id",
        ),
        Index(
            "ix_document_chunk_pages_hospital_page",
            "hospital_id",
            "document_page_id",
        ),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    document_chunk_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    document_page_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    char_offset_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_offset_end: Mapped[int] = mapped_column(Integer, nullable=False)

    hospital: Mapped["Hospital"] = relationship(
        overlaps="document_chunk,document_page,page_links,chunk_links"
    )
    document_chunk: Mapped["DocumentChunk"] = relationship(
        back_populates="page_links",
        foreign_keys=[hospital_id, document_chunk_id],
        overlaps="hospital,chunk_links",
    )
    document_page: Mapped["DocumentPage"] = relationship(
        back_populates="chunk_links",
        foreign_keys=[hospital_id, document_page_id],
        overlaps="hospital,page_links,document_chunk",
    )
