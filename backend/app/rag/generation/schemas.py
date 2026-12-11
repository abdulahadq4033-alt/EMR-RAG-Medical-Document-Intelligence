"""Strict Pydantic output schemas for grounded RAG generation."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.gateway.base import ModelInvalidOutputError

EvidenceStatus = Literal[
    "answered",
    "partial_evidence",
    "conflicting_evidence",
    "insufficient_evidence",
]


class DraftCitation(BaseModel):
    """Model-proposed citation pending server-side provenance verification."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int = Field(..., ge=1)
    quote: str = Field(default="", max_length=500)


class DraftStructuredReference(BaseModel):
    """Model-proposed reference to a structured EMR record."""

    model_config = ConfigDict(extra="forbid")

    record_type: Literal[
        "patient",
        "appointment",
        "encounter",
        "clinical_note",
        "document_metadata",
    ]
    record_id: UUID


class DraftGenerationOutput(BaseModel):
    """Validated structured JSON response produced by a generation model."""

    model_config = ConfigDict(extra="forbid")

    evidence_status: EvidenceStatus
    answer: str = Field(..., min_length=1, max_length=4000)
    limitations: list[str] = Field(default_factory=list, max_length=20)
    citations: list[DraftCitation] = Field(default_factory=list, max_length=50)
    structured_references: list[DraftStructuredReference] = Field(
        default_factory=list, max_length=50
    )


def validate_draft_generation_output(
    payload: dict[str, object] | str,
) -> DraftGenerationOutput:
    """Strictly validate model JSON output against DraftGenerationOutput."""
    try:
        if isinstance(payload, str):
            return DraftGenerationOutput.model_validate_json(payload)
        return DraftGenerationOutput.model_validate(payload)
    except ValidationError as exc:
        raise ModelInvalidOutputError(
            "Model output failed strict response schema validation."
        ) from exc
