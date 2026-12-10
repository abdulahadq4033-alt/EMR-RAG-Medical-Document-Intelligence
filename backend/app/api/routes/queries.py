"""Authorized patient-scoped RAG generation and model health endpoints."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.gateway.base import ModelGatewayProtocol
from app.ai.providers.http_providers import build_model_gateway
from app.api.dependencies.auth import AuthenticatedPrincipal, require_clinical_read
from app.core.config import Settings, get_settings
from app.database.connection import get_db
from app.rag.embeddings.adapter import build_embedding_adapter
from app.rag.indexing.chroma_store import build_chroma_index
from app.rag.reranking.cross_encoder import build_reranker
from app.rag.retrieval.rewriter import ConversationTurn, QueryRewriteResult
from app.services.rag_generation_service import GroundedGenerationService
from app.services.retrieval_service import AuthorizedRetrievalService

router = APIRouter(tags=["queries"])


class PatientQueryRequest(BaseModel):
    """Patient-scoped grounded question payload."""

    question: str = Field(..., min_length=1, max_length=2000)
    include_structured_records: bool = Field(default=True)
    top_k: int = Field(default=8, ge=1, le=25)
    conversation_history: list[ConversationTurn] = Field(default_factory=list, max_length=20)
    encounter_id: UUID | None = Field(default=None)


class CitationResponseItem(BaseModel):
    """Citation item returned in query response."""

    chunk_id: UUID
    document_id: UUID | None = None
    document_version_id: UUID
    page_number: int
    quote: str = ""
    verified: bool = False


class StructuredReferenceResponseItem(BaseModel):
    """Structured EMR record reference item."""

    record_type: str
    record_id: UUID


class ModelMetadataResponse(BaseModel):
    """Non-secret model provenance and verification metadata."""

    provider: str
    model_id: str
    model_revision: str
    runtime: str
    prompt_version: str
    verified: bool
    verification_note: str | None = None


class PatientQueryResponse(BaseModel):
    """Grounded RAG response envelope."""

    query_id: UUID
    response_id: UUID
    patient_id: UUID
    status: str
    evidence_status: str
    answer: str
    limitations: list[str]
    citations: list[CitationResponseItem]
    structured_references: list[StructuredReferenceResponseItem]
    model_metadata: ModelMetadataResponse
    guardrail_flags: list[str] = Field(default_factory=list)
    clarification_required: bool = False
    rewrite_metadata: QueryRewriteResult | None = None


def get_model_gateway(
    settings: Settings = Depends(get_settings),
) -> ModelGatewayProtocol:
    """Provide the configured provider-neutral generation model gateway."""
    return build_model_gateway(settings)


def get_generation_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    gateway: ModelGatewayProtocol = Depends(get_model_gateway),
) -> GroundedGenerationService:
    """Provide GroundedGenerationService wired with authorized retrieval and model gateway."""
    retrieval = AuthorizedRetrievalService(
        db=db,
        vector_index=build_chroma_index(settings),
        embedding_adapter=build_embedding_adapter(settings),
        settings=settings,
        reranker=build_reranker(settings),
    )
    return GroundedGenerationService(
        db=db,
        retrieval_service=retrieval,
        model_gateway=gateway,
        settings=settings,
    )


@router.get("/ai/health")
def model_gateway_health(
    _principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    gateway: ModelGatewayProtocol = Depends(get_model_gateway),
) -> dict[str, object]:
    """Report model gateway availability and verification state without leaking secrets."""
    return gateway.health_check()


@router.post(
    "/patients/{patient_id}/queries",
    response_model=PatientQueryResponse,
)
def query_patient_records(
    patient_id: UUID,
    payload: PatientQueryRequest,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: GroundedGenerationService = Depends(get_generation_service),
) -> PatientQueryResponse:
    """Execute authorized retrieval and grounded structured generation for a patient."""
    exec_kwargs: dict[str, object] = {
        "hospital_id": principal.hospital_id,
        "user_id": principal.user_id,
        "patient_id": patient_id,
        "question": payload.question,
        "include_structured_records": payload.include_structured_records,
        "top_k": payload.top_k,
    }
    if payload.conversation_history:
        exec_kwargs["conversation_history"] = payload.conversation_history
    if payload.encounter_id is not None:
        exec_kwargs["encounter_id"] = payload.encounter_id
    result = service.execute_patient_query(**exec_kwargs)  # type: ignore[arg-type]
    return PatientQueryResponse(
        query_id=result.query_id,
        response_id=result.response_id,
        patient_id=result.patient_id,
        status=result.status,
        evidence_status=result.evidence_status,
        answer=result.answer,
        limitations=result.limitations,
        citations=[
            CitationResponseItem(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                document_version_id=c.document_version_id,
                page_number=c.page_number,
                quote=c.quote,
                verified=c.verified,
            )
            for c in result.citations
        ],
        structured_references=[
            StructuredReferenceResponseItem(
                record_type=r.record_type,
                record_id=r.record_id,
            )
            for r in result.structured_references
        ],
        model_metadata=ModelMetadataResponse(
            provider=result.model_metadata.provider,
            model_id=result.model_metadata.model_id,
            model_revision=result.model_metadata.model_revision,
            runtime=result.model_metadata.runtime,
            prompt_version=result.model_metadata.prompt_version,
            verified=result.model_metadata.verified,
            verification_note=result.model_metadata.verification_note,
        ),
        guardrail_flags=list(result.guardrail_flags),
        clarification_required=bool(getattr(result, "clarification_required", False)),
        rewrite_metadata=getattr(result, "rewrite_result", None),
    )


@router.get("/ai-queries/{query_id}", response_model=PatientQueryResponse)
def get_patient_query_result(
    query_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: GroundedGenerationService = Depends(get_generation_service),
) -> PatientQueryResponse:
    """Retrieve a previously executed patient query result within the same hospital."""
    query, resp = service.get_query_result(
        hospital_id=principal.hospital_id, query_id=query_id
    )
    return PatientQueryResponse(
        query_id=query.id,
        response_id=resp.id,
        patient_id=query.patient_id,
        status=resp.status,
        evidence_status=resp.evidence_status,
        answer=resp.answer_text,
        limitations=list(resp.limitations_json or []),
        citations=[
            CitationResponseItem(
                chunk_id=c.document_chunk_id,
                document_id=None,
                document_version_id=c.document_version_id,
                page_number=c.page_number,
                quote=c.quote_text,
                verified=c.verified,
            )
            for c in resp.citations
        ],
        structured_references=[
            StructuredReferenceResponseItem(
                record_type=str(ref["record_type"]),
                record_id=UUID(str(ref["record_id"])),
            )
            for ref in ((resp.response_json or {}).get("structured_references") or [])
            if isinstance(ref, dict) and "record_type" in ref and "record_id" in ref
        ],
        model_metadata=ModelMetadataResponse(
            provider="configured",
            model_id=resp.model_id,
            model_revision=resp.model_revision,
            runtime="recorded",
            prompt_version=resp.prompt_version,
            verified=False,
            verification_note=None,
        ),
        guardrail_flags=list((resp.response_json or {}).get("guardrail_flags") or []),
    )


class AiQueryHistoryItem(BaseModel):
    """Summary entry for persisted patient-scoped RAG query history."""

    query_id: UUID
    patient_id: UUID
    task_type: str
    question_text: str
    created_at: datetime
    status: str | None = None
    evidence_status: str | None = None
    answer: str | None = None


@router.get("/ai-queries", response_model=list[AiQueryHistoryItem])
def list_ai_queries(
    patient_id: UUID | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: GroundedGenerationService = Depends(get_generation_service),
) -> list[AiQueryHistoryItem]:
    """List recent authorized RAG queries within the hospital."""
    rows = service.list_queries(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
        limit=limit,
        offset=offset,
    )
    return [
        AiQueryHistoryItem(
            query_id=q.id,
            patient_id=q.patient_id,
            task_type=q.task_type,
            question_text=q.question_text,
            created_at=q.created_at,
            status=resp.status if resp else None,
            evidence_status=resp.evidence_status if resp else None,
            answer=resp.answer_text if resp else None,
        )
        for q, resp in rows
    ]
