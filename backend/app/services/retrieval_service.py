"""Authorized retrieval orchestration (authorize before retrieval, no generation)."""

from dataclasses import dataclass
import logging
import time
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.metrics import metrics_registry
from app.guardrails.input.query_guard import validate_query_input
from app.rag.embeddings.adapter import EmbeddingAdapterProtocol
from app.rag.indexing.chroma_store import VectorIndexProtocol
from app.rag.retrieval.hybrid import (
    HybridRetriever,
    RETRIEVER_VERSION,
    RetrievedEvidenceChunk,
)
from app.rag.retrieval.planner import QueryPlan, plan_patient_query
from app.rag.retrieval.structured import (
    StructuredRecordItem,
    StructuredRetriever,
)
from app.services.vector_index_service import VectorIndexService


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievalBundle:
    """Authorized structured + unstructured evidence ready for downstream generation."""

    hospital_id: UUID
    patient_id: UUID
    plan: QueryPlan
    retriever_version: str
    structured_records: tuple[StructuredRecordItem, ...]
    evidence_chunks: tuple[RetrievedEvidenceChunk, ...]
    warnings: tuple[str, ...]
    retrieval_ms: float


class AuthorizedRetrievalService:
    """Enforces patient authorization prior to structured and vector/lexical retrieval."""

    def __init__(
        self,
        *,
        db: Session,
        vector_index: VectorIndexProtocol | None = None,
        embedding_adapter: EmbeddingAdapterProtocol | None = None,
    ) -> None:
        self.db = db
        self.structured = StructuredRetriever(db)
        vector_service = (
            VectorIndexService(
                db=db,
                vector_index=vector_index,
                embedding_adapter=embedding_adapter,
            )
            if vector_index is not None and embedding_adapter is not None
            else None
        )
        self.hybrid = HybridRetriever(
            db=db,
            vector_index_service=vector_service,
            embedding_adapter=embedding_adapter,
        )

    def retrieve_patient_context(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        question: str,
        include_structured_records: bool = True,
        top_k: int = 8,
        document_id: UUID | None = None,
    ) -> RetrievalBundle:
        started = time.perf_counter()

        # 1. Input guardrails
        validated = validate_query_input(question)

        # 2. Authorize patient within tenant BEFORE any retrieval
        self.structured.require_authorized_patient(
            hospital_id=hospital_id, patient_id=patient_id
        )

        # 3. Deterministic query planning
        plan = plan_patient_query(
            normalized_question=validated.normalized_question,
            include_structured_records=include_structured_records,
        )

        # 4. Structured PostgreSQL retrieval (if enabled)
        structured_records: tuple[StructuredRecordItem, ...] = ()
        if plan.retrieve_structured:
            structured_res = self.structured.retrieve(
                hospital_id=hospital_id,
                patient_id=patient_id,
            )
            structured_records = structured_res.records

        # 5. Hybrid retrieval + DB revalidation
        hybrid_res = self.hybrid.retrieve(
            hospital_id=hospital_id,
            patient_id=patient_id,
            plan=plan,
            top_k=top_k,
            document_id=document_id,
        )

        warnings = list(hybrid_res.warnings)
        if not structured_records and not hybrid_res.chunks:
            warnings.append("no_matching_evidence_found")

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        unique_warnings = tuple(dict.fromkeys(warnings))
        metrics_registry.record_rag_retrieval(outcome="success", duration_ms=duration_ms)
        logger.info(
            "Patient-scoped RAG retrieval completed",
            extra={
                "hospital_id": str(hospital_id),
                "task_type": plan.task_type,
                "chunk_count": len(hybrid_res.chunks),
                "structured_record_count": len(structured_records),
                "warnings": list(unique_warnings),
                "duration_ms": duration_ms,
            },
        )
        return RetrievalBundle(
            hospital_id=hospital_id,
            patient_id=patient_id,
            plan=plan,
            retriever_version=RETRIEVER_VERSION,
            structured_records=structured_records,
            evidence_chunks=hybrid_res.chunks,
            warnings=unique_warnings,
            retrieval_ms=duration_ms,
        )
