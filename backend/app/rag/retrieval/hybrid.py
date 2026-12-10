"""Hybrid lexical + vector retrieval with RRF fusion and DB revalidation."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.rag.embeddings.adapter import (
    EmbeddingAdapterProtocol,
    EmbeddingError,
)
from app.rag.indexing.chroma_store import VectorIndexUnavailableError
from app.rag.retrieval.planner import QueryPlan
from app.rag.retrieval.sparse import SparseBM25Retriever
from app.services.vector_index_service import (
    ValidatedChunkCandidate,
    VectorIndexService,
)

RETRIEVER_VERSION = "hybrid-bm25-rrf-v2"
RetrievalMode = Literal["hybrid", "dense_only", "sparse_only"]


@dataclass(frozen=True)
class RetrievedEvidenceChunk:
    """Authorized, revalidated canonical chunk evidence for RAG context assembly."""

    chunk_id: UUID
    document_id: UUID
    document_version_id: UUID
    document_type: str
    display_name: str
    chunk_index: int
    page_start: int
    page_end: int
    page_numbers: tuple[int, ...]
    section_heading: str | None
    text: str
    text_sha256: str
    chunker_version: str
    embedding_model_id: str | None
    vector_score: float | None
    lexical_score: float | None
    rrf_score: float
    retrieval_sources: tuple[str, ...]
    extraction_methods: tuple[str, ...]
    quality_warnings: tuple[str, ...]
    rerank_score: float | None = None
    report_date: str | None = None
    medical_entities: tuple[str, ...] = ()
    document_created_at: str | None = None
    encounter_date: str | None = None
    measurement_date: str | None = None
    medication_start_date: str | None = None
    medication_end_date: str | None = None


@dataclass(frozen=True)
class HybridRetrievalResult:
    """Merged, deduplicated, and revalidated evidence chunks plus operational warnings."""

    chunks: tuple[RetrievedEvidenceChunk, ...]
    warnings: tuple[str, ...]


def _escape_like_term(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def compute_rrf_score(ranks: Sequence[int], *, k: int = 60) -> float:
    """Compute Reciprocal Rank Fusion score from 1-based retrieval ranks."""
    return sum(1.0 / (k + max(1, rank)) for rank in ranks)


def merge_hybrid_results_rrf(
    *,
    primary: HybridRetrievalResult,
    secondary: HybridRetrievalResult,
    top_k: int,
    rrf_k: int = 60,
) -> HybridRetrievalResult:
    """Fuse two ranked HybridRetrievalResult lists using Reciprocal Rank Fusion."""
    by_id: dict[UUID, RetrievedEvidenceChunk] = {}
    ranks_by_id: dict[UUID, list[int]] = {}
    sources_by_id: dict[UUID, list[str]] = {}

    for rank_idx, chunk in enumerate(primary.chunks, start=1):
        by_id[chunk.chunk_id] = chunk
        ranks_by_id.setdefault(chunk.chunk_id, []).append(rank_idx)
        sources_by_id.setdefault(chunk.chunk_id, []).extend(chunk.retrieval_sources)

    for rank_idx, chunk in enumerate(secondary.chunks, start=1):
        existing = by_id.get(chunk.chunk_id)
        if existing is None:
            by_id[chunk.chunk_id] = chunk
        else:
            # Keep the higher observed vector/lexical score across query variants
            best_vec = max(
                [s for s in (existing.vector_score, chunk.vector_score) if s is not None],
                default=None,
            )
            best_lex = max(
                [s for s in (existing.lexical_score, chunk.lexical_score) if s is not None],
                default=None,
            )
            by_id[chunk.chunk_id] = RetrievedEvidenceChunk(
                chunk_id=existing.chunk_id,
                document_id=existing.document_id,
                document_version_id=existing.document_version_id,
                document_type=existing.document_type,
                display_name=existing.display_name,
                chunk_index=existing.chunk_index,
                page_start=existing.page_start,
                page_end=existing.page_end,
                page_numbers=existing.page_numbers,
                section_heading=existing.section_heading,
                text=existing.text,
                text_sha256=existing.text_sha256,
                chunker_version=existing.chunker_version,
                embedding_model_id=existing.embedding_model_id,
                vector_score=best_vec,
                lexical_score=best_lex,
                rrf_score=existing.rrf_score,
                retrieval_sources=existing.retrieval_sources,
                extraction_methods=existing.extraction_methods,
                quality_warnings=existing.quality_warnings,
            )
        ranks_by_id.setdefault(chunk.chunk_id, []).append(rank_idx)
        sources_by_id.setdefault(chunk.chunk_id, []).extend(chunk.retrieval_sources)

    merged: list[RetrievedEvidenceChunk] = []
    for chunk_id, chunk in by_id.items():
        fused_score = round(compute_rrf_score(ranks_by_id[chunk_id], k=rrf_k), 6)
        merged.append(
            RetrievedEvidenceChunk(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                document_version_id=chunk.document_version_id,
                document_type=chunk.document_type,
                display_name=chunk.display_name,
                chunk_index=chunk.chunk_index,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                page_numbers=chunk.page_numbers,
                section_heading=chunk.section_heading,
                text=chunk.text,
                text_sha256=chunk.text_sha256,
                chunker_version=chunk.chunker_version,
                embedding_model_id=chunk.embedding_model_id,
                vector_score=chunk.vector_score,
                lexical_score=chunk.lexical_score,
                rrf_score=fused_score,
                retrieval_sources=tuple(dict.fromkeys(sources_by_id[chunk_id])),
                extraction_methods=chunk.extraction_methods,
                quality_warnings=chunk.quality_warnings,
            )
        )

    merged.sort(key=lambda item: (item.rrf_score, -item.chunk_index), reverse=True)
    combined_warnings = tuple(dict.fromkeys([*primary.warnings, *secondary.warnings]))
    return HybridRetrievalResult(
        chunks=tuple(merged[:top_k]),
        warnings=combined_warnings,
    )


class HybridRetriever:
    """Combines patient-scoped PostgreSQL BM25 sparse search with ChromaDB dense search."""

    def __init__(
        self,
        *,
        db: Session,
        vector_index_service: VectorIndexService | None = None,
        embedding_adapter: EmbeddingAdapterProtocol | None = None,
        rrf_k: int = 60,
    ) -> None:
        self.db = db
        self.vector_index_service = vector_index_service
        self.embedding_adapter = embedding_adapter
        self.rrf_k = rrf_k
        self.sparse = SparseBM25Retriever(db)

    def _set_tenant_context(self, hospital_id: UUID) -> None:
        self.db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hospital_id)},
        )

    def _lexical_search(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        plan: QueryPlan,
        top_k: int,
        document_id: UUID | None = None,
    ) -> list[tuple[ValidatedChunkCandidate, float]]:
        return self.sparse.retrieve(
            hospital_id=hospital_id,
            patient_id=patient_id,
            plan=plan,
            top_k=top_k,
            document_id=document_id,
        )

    def retrieve(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        plan: QueryPlan,
        top_k: int = 8,
        candidate_k: int = 16,
        document_id: UUID | None = None,
        retrieval_mode: RetrievalMode = "hybrid",
    ) -> HybridRetrievalResult:
        """Execute dense vector and/or sparse BM25 search, DB revalidation, and RRF fusion."""
        warnings: list[str] = []

        lexical_hits: list[tuple[ValidatedChunkCandidate, float]] = []
        if retrieval_mode in ("hybrid", "sparse_only"):
            lexical_hits = self._lexical_search(
                hospital_id=hospital_id,
                patient_id=patient_id,
                plan=plan,
                top_k=candidate_k,
                document_id=document_id,
            )

        vector_hits: list[ValidatedChunkCandidate] = []
        if (
            retrieval_mode in ("hybrid", "dense_only")
            and self.vector_index_service is not None
            and self.embedding_adapter is not None
        ):
            try:
                query_vec = self.embedding_adapter.embed_query(plan.normalized_question)
                vector_hits = self.vector_index_service.query_and_revalidate(
                    hospital_id=hospital_id,
                    patient_id=patient_id,
                    query_embedding=query_vec,
                    top_k=candidate_k,
                    document_id=document_id,
                )
            except (EmbeddingError, VectorIndexUnavailableError):
                warnings.append("vector_retrieval_unavailable")

        # Merge using Reciprocal Rank Fusion keyed by stable chunk_id
        by_chunk_id: dict[UUID, ValidatedChunkCandidate] = {}
        ranks_by_id: dict[UUID, list[int]] = {}
        sources_by_id: dict[UUID, list[str]] = {}
        vec_score_by_id: dict[UUID, float] = {}
        lex_score_by_id: dict[UUID, float] = {}

        for rank_idx, cand in enumerate(vector_hits, start=1):
            by_chunk_id[cand.chunk_id] = cand
            ranks_by_id.setdefault(cand.chunk_id, []).append(rank_idx)
            sources_by_id.setdefault(cand.chunk_id, []).append("vector")
            vec_score_by_id[cand.chunk_id] = cand.vector_score

        for rank_idx, (cand, lex_score) in enumerate(lexical_hits, start=1):
            by_chunk_id.setdefault(cand.chunk_id, cand)
            ranks_by_id.setdefault(cand.chunk_id, []).append(rank_idx)
            sources_by_id.setdefault(cand.chunk_id, []).append("lexical")
            lex_score_by_id[cand.chunk_id] = lex_score

        merged: list[RetrievedEvidenceChunk] = []
        for chunk_id, cand in by_chunk_id.items():
            meta = cand.chunk_metadata or {}
            methods = tuple(str(m) for m in (meta.get("extraction_methods") or ()))
            q_warnings = tuple(str(w) for w in (meta.get("quality_warnings") or ()))
            report_date = str(meta["report_date"]) if meta.get("report_date") else None
            entities = tuple(str(e) for e in (meta.get("medical_entities") or ()))
            enc_date = str(meta["encounter_date"]) if meta.get("encounter_date") else None
            meas_date = str(meta["measurement_date"]) if meta.get("measurement_date") else None
            med_start = (
                str(meta["medication_start_date"])
                if meta.get("medication_start_date")
                else None
            )
            med_end = (
                str(meta["medication_end_date"])
                if meta.get("medication_end_date")
                else None
            )
            rrf = compute_rrf_score(ranks_by_id[chunk_id], k=self.rrf_k)
            merged.append(
                RetrievedEvidenceChunk(
                    chunk_id=chunk_id,
                    document_id=cand.document_id,
                    document_version_id=cand.document_version_id,
                    document_type=cand.document_type,
                    display_name=cand.display_name,
                    chunk_index=cand.chunk_index,
                    page_start=cand.page_start,
                    page_end=cand.page_end,
                    page_numbers=cand.page_numbers,
                    section_heading=cand.section_heading,
                    text=cand.text,
                    text_sha256=cand.text_sha256,
                    chunker_version=cand.chunker_version,
                    embedding_model_id=cand.embedding_model_id,
                    vector_score=vec_score_by_id.get(chunk_id),
                    lexical_score=lex_score_by_id.get(chunk_id),
                    rrf_score=round(rrf, 6),
                    retrieval_sources=tuple(sources_by_id[chunk_id]),
                    extraction_methods=methods,
                    quality_warnings=q_warnings,
                    report_date=report_date,
                    medical_entities=entities,
                    encounter_date=enc_date,
                    measurement_date=meas_date,
                    medication_start_date=med_start,
                    medication_end_date=med_end,
                )
            )

        merged.sort(key=lambda item: (item.rrf_score, -item.chunk_index), reverse=True)
        return HybridRetrievalResult(
            chunks=tuple(merged[:top_k]),
            warnings=tuple(dict.fromkeys(warnings)),
        )
