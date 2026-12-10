"""Authorized patient-scoped retrieval endpoint (no LLM generation)."""

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies.auth import AuthenticatedPrincipal, require_clinical_read
from app.core.config import Settings, get_settings
from app.database.connection import get_db
from app.rag.embeddings.adapter import build_embedding_adapter
from app.rag.indexing.chroma_store import build_chroma_index
from app.rag.reranking.cross_encoder import build_reranker
from app.rag.retrieval.rewriter import ConversationTurn, QueryRewriteResult
from app.services.retrieval_service import AuthorizedRetrievalService

router = APIRouter(tags=["retrieval"])


class RetrievalRequest(BaseModel):
    """Patient-scoped retrieval query payload."""

    question: str = Field(..., min_length=1, max_length=2000)
    include_structured_records: bool = Field(default=True)
    top_k: int = Field(default=8, ge=1, le=25)
    document_id: UUID | None = Field(default=None)
    conversation_history: list[ConversationTurn] = Field(default_factory=list, max_length=20)
    encounter_id: UUID | None = Field(default=None)


class StructuredRecordResponse(BaseModel):
    """Structured EMR record returned alongside retrieved document chunks."""

    record_type: str
    record_id: UUID
    timestamp: str | None
    status: str
    source_kind: str
    data: dict[str, object]


class RetrievedChunkResponse(BaseModel):
    """Authorized, revalidated canonical document chunk evidence."""

    chunk_id: UUID
    document_id: UUID
    document_version_id: UUID
    document_type: str
    display_name: str
    chunk_index: int
    page_start: int
    page_end: int
    page_numbers: list[int]
    section_heading: str | None
    text: str
    text_sha256: str
    chunker_version: str
    embedding_model_id: str | None
    vector_score: float | None
    lexical_score: float | None
    rrf_score: float
    retrieval_sources: list[str]
    extraction_methods: list[str]
    quality_warnings: list[str]
    rerank_score: float | None = None


class RetrievalResponse(BaseModel):
    """Structured + unstructured retrieval response without answer generation."""

    hospital_id: UUID
    patient_id: UUID
    task_type: str
    retriever_version: str
    search_terms: list[str]
    structured_records: list[StructuredRecordResponse]
    evidence_chunks: list[RetrievedChunkResponse]
    warnings: list[str]
    retrieval_ms: float
    clarification_required: bool = False
    rewrite_metadata: QueryRewriteResult | None = None
    reranked: bool = False


def get_retrieval_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthorizedRetrievalService:
    """Provide AuthorizedRetrievalService configured from runtime Settings."""
    return AuthorizedRetrievalService(
        db=db,
        vector_index=build_chroma_index(settings),
        embedding_adapter=build_embedding_adapter(settings),
        settings=settings,
        reranker=build_reranker(settings),
    )


@router.post(
    "/patients/{patient_id}/retrieve",
    response_model=RetrievalResponse,
)
def retrieve_patient_evidence(
    patient_id: UUID,
    payload: RetrievalRequest,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: AuthorizedRetrievalService = Depends(get_retrieval_service),
) -> RetrievalResponse:
    """Retrieve authorized structured and document evidence for a patient."""
    ret_kwargs: dict[str, object] = {
        "hospital_id": principal.hospital_id,
        "patient_id": patient_id,
        "question": payload.question,
        "include_structured_records": payload.include_structured_records,
        "top_k": payload.top_k,
        "document_id": payload.document_id,
    }
    if payload.conversation_history:
        ret_kwargs["conversation_history"] = payload.conversation_history
    if payload.encounter_id is not None:
        ret_kwargs["encounter_id"] = payload.encounter_id
    bundle = service.retrieve_patient_context(**ret_kwargs)  # type: ignore[arg-type]
    rewrite_meta = getattr(bundle, "rewrite_result", None)
    return RetrievalResponse(
        hospital_id=bundle.hospital_id,
        patient_id=bundle.patient_id,
        task_type=bundle.plan.task_type,
        retriever_version=bundle.retriever_version,
        search_terms=list(bundle.plan.search_terms),
        structured_records=[
            StructuredRecordResponse(
                record_type=r.record_type,
                record_id=r.record_id,
                timestamp=r.timestamp,
                status=r.status,
                source_kind=r.source_kind,
                data=r.data,
            )
            for r in bundle.structured_records
        ],
        evidence_chunks=[
            RetrievedChunkResponse(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                document_version_id=c.document_version_id,
                document_type=c.document_type,
                display_name=c.display_name,
                chunk_index=c.chunk_index,
                page_start=c.page_start,
                page_end=c.page_end,
                page_numbers=list(c.page_numbers),
                section_heading=c.section_heading,
                text=c.text,
                text_sha256=c.text_sha256,
                chunker_version=c.chunker_version,
                embedding_model_id=c.embedding_model_id,
                vector_score=c.vector_score,
                lexical_score=c.lexical_score,
                rrf_score=c.rrf_score,
                retrieval_sources=list(c.retrieval_sources),
                extraction_methods=list(c.extraction_methods),
                quality_warnings=list(c.quality_warnings),
                rerank_score=getattr(c, "rerank_score", None),
            )
            for c in bundle.evidence_chunks
        ],
        warnings=list(bundle.warnings),
        retrieval_ms=bundle.retrieval_ms,
        clarification_required=bool(rewrite_meta.clarification_required) if rewrite_meta else False,
        rewrite_metadata=rewrite_meta,
        reranked=bool(getattr(bundle, "reranked", False)),
    )
