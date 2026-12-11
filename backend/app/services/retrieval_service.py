"""Authorized retrieval orchestration (authorize before retrieval, no generation)."""

from collections.abc import Sequence
from dataclasses import dataclass
import logging
import time
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.gateway.base import ModelGatewayProtocol
from app.core.config import Settings
from app.core.metrics import metrics_registry
from app.guardrails.input.query_guard import validate_query_input
from app.rag.context.contradictions import (
    DetectedConflict,
    PrecedenceMode,
    detect_bundle_conflicts,
    filter_relevant_conflicts,
)
from app.rag.context.parent_child import (
    PARENT_CHILD_RETRIEVER_VERSION,
    ParentChildRetriever,
)
from app.rag.context.temporal import (
    analyze_temporal_query,
    annotate_temporal_chunks,
    select_and_order_temporal_chunks,
)
from app.rag.embeddings.adapter import EmbeddingAdapterProtocol
from app.rag.indexing.chroma_store import VectorIndexProtocol
from app.rag.retrieval.hybrid import (
    HybridRetrievalResult,
    HybridRetriever,
    RETRIEVER_VERSION,
    RetrievalMode,
    RetrievedEvidenceChunk,
    merge_hybrid_results_rrf,
)
from app.rag.retrieval.planner import QueryPlan, plan_patient_query
from app.rag.reranking.cross_encoder import (
    RerankerProtocol,
    rerank_evidence_chunks,
)
from app.rag.retrieval.rewriter import (
    ConversationTurn,
    QueryRewriteResult,
    RewriteRetrievalStrategy,
    rewrite_medical_query,
)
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
    rewrite_result: QueryRewriteResult | None = None
    retrieval_strategy: str = "original_only"
    retrieval_mode: str = "hybrid"
    reranked: bool = False
    reranker_model_id: str | None = None
    temporal_intent: str = "none"
    detected_conflicts: tuple[DetectedConflict, ...] = ()


class AuthorizedRetrievalService:
    """Enforces patient authorization prior to structured and vector/lexical retrieval."""

    def __init__(
        self,
        *,
        db: Session,
        vector_index: VectorIndexProtocol | None = None,
        embedding_adapter: EmbeddingAdapterProtocol | None = None,
        settings: Settings | None = None,
        rewrite_gateway: ModelGatewayProtocol | None = None,
        reranker: RerankerProtocol | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.rewrite_gateway = rewrite_gateway
        self.reranker = reranker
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
        self.parent_child = ParentChildRetriever(
            db=db,
            embedding_adapter=embedding_adapter,
            child_max_chars=settings.CHILD_CHUNK_MAX_CHARS if settings else 420,
            child_overlap_chars=settings.CHILD_CHUNK_OVERLAP_CHARS if settings else 60,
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
        conversation_history: Sequence[ConversationTurn] = (),
        encounter_id: UUID | None = None,
        rewrite_strategy: RewriteRetrievalStrategy | None = None,
        retrieval_mode: RetrievalMode | None = None,
        rerank_enabled: bool | None = None,
        parent_child_enabled: bool | None = None,
    ) -> RetrievalBundle:
        started = time.perf_counter()

        # 1. Input guardrails
        validated = validate_query_input(question)

        # 2. Authorize patient within tenant BEFORE any rewriting or retrieval
        self.structured.require_authorized_patient(
            hospital_id=hospital_id, patient_id=patient_id
        )

        # 3. Safe medical query rewriting & clarification check
        rewrite_enabled = (
            self.settings.QUERY_REWRITE_ENABLED if self.settings is not None else True
        )
        effective_strategy: RewriteRetrievalStrategy = rewrite_strategy or (
            self.settings.QUERY_REWRITE_STRATEGY
            if self.settings is not None
            else "dual_rrf"
        )
        use_llm = (
            self.settings.QUERY_REWRITE_USE_LLM if self.settings is not None else False
        )

        rewrite_res: QueryRewriteResult | None = None
        if rewrite_enabled:
            rewrite_res = rewrite_medical_query(
                original_query=validated.normalized_question,
                patient_id=patient_id,
                encounter_id=encounter_id,
                conversation_history=conversation_history,
                gateway=self.rewrite_gateway,
                use_llm=use_llm,
            )

        if rewrite_res is not None and rewrite_res.clarification_required:
            orig_plan = plan_patient_query(
                normalized_question=validated.normalized_question,
                include_structured_records=include_structured_records,
            )
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            metrics_registry.record_rag_retrieval(
                outcome="clarification_required", duration_ms=duration_ms
            )
            return RetrievalBundle(
                hospital_id=hospital_id,
                patient_id=patient_id,
                plan=orig_plan,
                retriever_version=RETRIEVER_VERSION,
                structured_records=(),
                evidence_chunks=(),
                warnings=("clarification_required",),
                retrieval_ms=duration_ms,
                rewrite_result=rewrite_res,
                retrieval_strategy=effective_strategy,
            )

        # 4. Deterministic query planning
        orig_plan = plan_patient_query(
            normalized_question=validated.normalized_question,
            include_structured_records=include_structured_records,
        )
        rewritten_text = (
            rewrite_res.rewritten_query
            if rewrite_res is not None
            else validated.normalized_question
        )
        rewritten_plan = (
            plan_patient_query(
                normalized_question=rewritten_text,
                include_structured_records=include_structured_records,
            )
            if rewritten_text != validated.normalized_question
            else orig_plan
        )
        active_plan = (
            orig_plan if effective_strategy == "original_only" else rewritten_plan
        )

        # 5. Structured PostgreSQL retrieval (if enabled)
        structured_records: tuple[StructuredRecordItem, ...] = ()
        if active_plan.retrieve_structured:
            ret_struct_kwargs: dict[str, object] = {
                "hospital_id": hospital_id,
                "patient_id": patient_id,
            }
            if encounter_id is not None:
                ret_struct_kwargs["encounter_id"] = encounter_id
            structured_res = self.structured.retrieve(**ret_struct_kwargs)  # type: ignore[arg-type]
            structured_records = structured_res.records

        effective_retrieval_mode: RetrievalMode = retrieval_mode or (
            self.settings.RETRIEVAL_MODE if self.settings is not None else "hybrid"
        )
        effective_rerank = (
            rerank_enabled
            if rerank_enabled is not None
            else (self.settings.RERANKER_ENABLED if self.settings is not None else False)
        )
        effective_parent_child = (
            parent_child_enabled
            if parent_child_enabled is not None
            else (self.settings.PARENT_CHILD_RETRIEVAL_ENABLED if self.settings is not None else False)
        )
        use_reranker = effective_rerank and self.reranker is not None
        temporal_enabled = (
            self.settings.TEMPORAL_RETRIEVAL_ENABLED
            if self.settings is not None
            else True
        )
        contradiction_enabled = (
            self.settings.CONTRADICTION_DETECTION_ENABLED
            if self.settings is not None
            else True
        )
        precedence_mode: PrecedenceMode = (
            self.settings.TEMPORAL_PRECEDENCE_MODE
            if self.settings is not None
            else "neutral_preserve_both"
        )
        temporal_query_text = (
            validated.normalized_question
            if effective_strategy == "original_only"
            else rewritten_text
        )
        temporal_analysis = analyze_temporal_query(temporal_query_text)
        base_fetch_k = (
            max(top_k, 16)
            if (temporal_enabled and temporal_analysis.intent != "none")
            else top_k
        )
        fetch_k = (
            min(25, max(base_fetch_k, self.settings.RERANKER_CANDIDATE_K if self.settings else 16))
            if use_reranker
            else min(25, base_fetch_k)
        )

        def _run_retriever_for_plan(target_plan: QueryPlan, k_limit: int) -> HybridRetrievalResult:
            if effective_parent_child and effective_retrieval_mode == "hybrid":
                return self.parent_child.retrieve(
                    hospital_id=hospital_id,
                    patient_id=patient_id,
                    plan=target_plan,
                    top_k=k_limit,
                    document_id=document_id,
                )
            return self.hybrid.retrieve(
                hospital_id=hospital_id,
                patient_id=patient_id,
                plan=target_plan,
                top_k=k_limit,
                document_id=document_id,
                retrieval_mode=effective_retrieval_mode,
            )

        # 6. Hybrid (or parent-child) retrieval + DB revalidation according to rewrite strategy
        warnings: list[str] = []
        final_chunks: tuple[RetrievedEvidenceChunk, ...] = ()
        reranked = False
        reranker_model_id: str | None = None
        relevant_conflicts: tuple[DetectedConflict, ...] = ()

        if active_plan.retrieve_unstructured:
            if effective_strategy == "original_only" or rewritten_text == validated.normalized_question:
                chosen_plan = orig_plan if effective_strategy == "original_only" else rewritten_plan
                hybrid_res = _run_retriever_for_plan(chosen_plan, fetch_k)
            elif effective_strategy == "rewritten_only":
                hybrid_res = _run_retriever_for_plan(rewritten_plan, fetch_k)
            else:
                # dual_rrf: retrieve with both original and rewritten queries, then fuse via RRF
                candidate_top_k = min(25, max(fetch_k, fetch_k * 2))
                orig_res = _run_retriever_for_plan(orig_plan, candidate_top_k)
                rew_res = _run_retriever_for_plan(rewritten_plan, candidate_top_k)
                hybrid_res = merge_hybrid_results_rrf(
                    primary=rew_res,
                    secondary=orig_res,
                    top_k=fetch_k,
                )

            warnings = list(hybrid_res.warnings)
            final_chunks = annotate_temporal_chunks(
                chunks=hybrid_res.chunks,
                structured_records=structured_records,
            )
            if temporal_enabled and temporal_analysis.intent != "none":
                final_chunks = select_and_order_temporal_chunks(
                    chunks=final_chunks,
                    query_analysis=temporal_analysis,
                    question=temporal_query_text,
                    top_k=max(top_k, len(final_chunks)) if use_reranker else top_k,
                )

            if use_reranker and self.reranker is not None:
                rerank_query = (
                    validated.normalized_question
                    if effective_strategy == "original_only"
                    else rewritten_text
                )
                final_chunks, rerank_warnings, reranked = rerank_evidence_chunks(
                    query=rerank_query,
                    chunks=final_chunks,
                    reranker=self.reranker,
                    top_k=top_k,
                )
                warnings.extend(rerank_warnings)
                if reranked:
                    reranker_model_id = self.reranker.metadata.model_id

            if contradiction_enabled and final_chunks:
                all_conflicts = detect_bundle_conflicts(
                    chunks=final_chunks,
                    structured_records=structured_records,
                    precedence_mode=precedence_mode,
                )
                relevant_conflicts = filter_relevant_conflicts(
                    conflicts=all_conflicts,
                    question=validated.normalized_question,
                )
                if relevant_conflicts:
                    warnings.append("conflicting_evidence_detected")

        if not structured_records and not final_chunks:
            warnings.append("no_matching_evidence_found")

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        unique_warnings = tuple(dict.fromkeys(warnings))
        metrics_registry.record_rag_retrieval(outcome="success", duration_ms=duration_ms)
        logger.info(
            "Patient-scoped RAG retrieval completed",
            extra={
                "hospital_id": str(hospital_id),
                "task_type": active_plan.task_type,
                "retrieval_strategy": effective_strategy,
                "retrieval_mode": effective_retrieval_mode,
                "reranked": reranked,
                "reranker_model_id": reranker_model_id,
                "rewrite_mode": rewrite_res.rewrite_mode if rewrite_res else "none",
                "chunk_count": len(final_chunks),
                "structured_record_count": len(structured_records),
                "warnings": list(unique_warnings),
                "duration_ms": duration_ms,
            },
        )
        return RetrievalBundle(
            hospital_id=hospital_id,
            patient_id=patient_id,
            plan=active_plan,
            retriever_version=(
                PARENT_CHILD_RETRIEVER_VERSION
                if effective_parent_child and effective_retrieval_mode == "hybrid"
                else RETRIEVER_VERSION
            ),
            structured_records=structured_records,
            evidence_chunks=final_chunks,
            warnings=unique_warnings,
            retrieval_ms=duration_ms,
            rewrite_result=rewrite_res,
            retrieval_strategy=effective_strategy,
            retrieval_mode=effective_retrieval_mode,
            reranked=reranked,
            reranker_model_id=reranker_model_id,
            temporal_intent=temporal_analysis.intent if temporal_enabled else "none",
            detected_conflicts=relevant_conflicts,
        )
