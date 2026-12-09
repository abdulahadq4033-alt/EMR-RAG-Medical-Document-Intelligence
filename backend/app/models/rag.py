"""AI query, retrieval run, response, and citation ORM models."""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    Boolean,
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
    from app.models.document import DocumentChunk, DocumentVersion
    from app.models.hospital import Hospital
    from app.models.identity import User


class AiQuery(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Patient-scoped user query submitted for RAG retrieval and grounded generation."""

    __tablename__ = "ai_queries"
    __table_args__ = (
        CheckConstraint("length(trim(question_text)) > 0", name="question_nonempty"),
        ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            ondelete="RESTRICT",
            name="fk_ai_queries_hospital_patient",
        ),
        UniqueConstraint("hospital_id", "id", name="uq_ai_queries_hospital_id_id"),
        Index(
            "ix_ai_queries_hospital_patient_created",
            "hospital_id",
            "patient_id",
            "created_at",
        ),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    patient_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    question_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    include_structured_records: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa_text("true")
    )

    hospital: Mapped["Hospital"] = relationship(overlaps="patient,responses,retrieval_runs")
    user: Mapped["User"] = relationship()
    patient: Mapped["Patient"] = relationship(
        foreign_keys=[hospital_id, patient_id],
        overlaps="hospital,responses,retrieval_runs",
    )
    retrieval_runs: Mapped[list["RetrievalRun"]] = relationship(
        back_populates="ai_query",
        foreign_keys="RetrievalRun.ai_query_id",
        primaryjoin="and_(AiQuery.hospital_id == RetrievalRun.hospital_id, AiQuery.id == RetrievalRun.ai_query_id)",
        passive_deletes="all",
        overlaps="hospital,patient,responses",
    )
    responses: Mapped[list["AiResponse"]] = relationship(
        back_populates="ai_query",
        foreign_keys="AiResponse.ai_query_id",
        primaryjoin="and_(AiQuery.hospital_id == AiResponse.hospital_id, AiQuery.id == AiResponse.ai_query_id)",
        passive_deletes="all",
        overlaps="hospital,patient,retrieval_runs",
    )


class RetrievalRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Audit/diagnostic trace of structured + vector/lexical retrieval per query."""

    __tablename__ = "retrieval_runs"
    __table_args__ = (
        CheckConstraint("chunk_count >= 0", name="chunk_count_nonnegative"),
        CheckConstraint(
            "structured_record_count >= 0",
            name="structured_record_count_nonnegative",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "ai_query_id"],
            ["ai_queries.hospital_id", "ai_queries.id"],
            ondelete="RESTRICT",
            name="fk_retrieval_runs_hospital_query",
        ),
        Index(
            "ix_retrieval_runs_hospital_query",
            "hospital_id",
            "ai_query_id",
        ),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    ai_query_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    retriever_version: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    structured_record_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    retrieval_ms: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0.00")
    )
    filters_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )

    hospital: Mapped["Hospital"] = relationship(overlaps="ai_query")
    ai_query: Mapped["AiQuery"] = relationship(
        back_populates="retrieval_runs",
        foreign_keys=[hospital_id, ai_query_id],
        overlaps="hospital",
    )


class AiResponse(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Grounded structured model output persisted with model and prompt provenance."""

    __tablename__ = "ai_responses"
    __table_args__ = (
        CheckConstraint(
            "status IN ('completed', 'abstained', 'failed')",
            name="status_valid",
        ),
        CheckConstraint(
            "evidence_status IN ('answered', 'partial_evidence', 'conflicting_evidence', 'insufficient_evidence')",
            name="evidence_status_valid",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "ai_query_id"],
            ["ai_queries.hospital_id", "ai_queries.id"],
            ondelete="RESTRICT",
            name="fk_ai_responses_hospital_query",
        ),
        UniqueConstraint("hospital_id", "id", name="uq_ai_responses_hospital_id_id"),
        Index("ix_ai_responses_hospital_query", "hospital_id", "ai_query_id"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    ai_query_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    model_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_status: Mapped[str] = mapped_column(String(32), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, nullable=False)
    limitations_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=sa_text("'[]'::jsonb")
    )
    response_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    hospital: Mapped["Hospital"] = relationship(overlaps="ai_query,citations")
    ai_query: Mapped["AiQuery"] = relationship(
        back_populates="responses",
        foreign_keys=[hospital_id, ai_query_id],
        overlaps="hospital",
    )
    citations: Mapped[list["AiCitation"]] = relationship(
        back_populates="ai_response",
        foreign_keys="AiCitation.ai_response_id",
        primaryjoin="and_(AiResponse.hospital_id == AiCitation.hospital_id, AiResponse.id == AiCitation.ai_response_id)",
        passive_deletes="all",
        overlaps="hospital,ai_query",
    )


class AiCitation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Citation record linking an AI response to canonical chunk, version, and page."""

    __tablename__ = "ai_citations"
    __table_args__ = (
        CheckConstraint("page_number >= 1", name="page_number_positive"),
        ForeignKeyConstraint(
            ["hospital_id", "ai_response_id"],
            ["ai_responses.hospital_id", "ai_responses.id"],
            ondelete="RESTRICT",
            name="fk_ai_citations_hospital_response",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "document_chunk_id"],
            ["document_chunks.hospital_id", "document_chunks.id"],
            ondelete="RESTRICT",
            name="fk_ai_citations_hospital_chunk",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "document_version_id"],
            ["document_versions.hospital_id", "document_versions.id"],
            ondelete="RESTRICT",
            name="fk_ai_citations_hospital_version",
        ),
        Index("ix_ai_citations_hospital_response", "hospital_id", "ai_response_id"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    ai_response_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    document_chunk_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    document_version_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    quote_text: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    quote_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_text("false")
    )

    hospital: Mapped["Hospital"] = relationship(
        overlaps="ai_response,document_chunk,document_version"
    )
    ai_response: Mapped["AiResponse"] = relationship(
        back_populates="citations",
        foreign_keys=[hospital_id, ai_response_id],
        overlaps="hospital",
    )
    document_chunk: Mapped["DocumentChunk"] = relationship(
        foreign_keys=[hospital_id, document_chunk_id],
        overlaps="hospital,ai_response,document_version",
    )
    document_version: Mapped["DocumentVersion"] = relationship(
        foreign_keys=[hospital_id, document_version_id],
        overlaps="hospital,ai_response,document_chunk",
    )
