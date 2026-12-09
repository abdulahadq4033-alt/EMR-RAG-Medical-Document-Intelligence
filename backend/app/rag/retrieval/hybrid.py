"""Hybrid lexical + vector retrieval with RRF fusion and DB revalidation."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.models.document import Document, DocumentChunk, DocumentVersion
from app.rag.embeddings.adapter import (
    EmbeddingAdapterProtocol,
    EmbeddingError,
)
from app.rag.indexing.chroma_store import VectorIndexUnavailableError
from app.rag.retrieval.planner import QueryPlan
from app.services.vector_index_service import (
    ValidatedChunkCandidate,
    VectorIndexService,
)

RETRIEVER_VERSION = "hybrid-rrf-v1"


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


class HybridRetriever:
    """Combines patient-scoped PostgreSQL lexical search with ChromaDB vector search."""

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
        if not plan.search_terms:
            return []

        self._set_tenant_context(hospital_id)
        term_filters = [
            DocumentChunk.text.ilike(f"%{_escape_like_term(term)}%", escape="\\")
            for term in plan.search_terms
        ]

        stmt = (
            select(DocumentChunk, DocumentVersion, Document)
            .join(
                DocumentVersion,
                (DocumentVersion.hospital_id == DocumentChunk.hospital_id)
                & (DocumentVersion.id == DocumentChunk.document_version_id),
            )
            .join(
                Document,
                (Document.hospital_id == DocumentVersion.hospital_id)
                & (Document.id == DocumentVersion.document_id),
            )
            .options(selectinload(DocumentChunk.page_links))
            .where(
                DocumentChunk.hospital_id == hospital_id,
                Document.hospital_id == hospital_id,
                Document.patient_id == patient_id,
                Document.status == "active",
                DocumentVersion.processing_status.in_(("extracted", "indexed")),
                or_(*term_filters),
            )
            .limit(max(top_k * 4, 25))
        )
        if document_id is not None:
            stmt = stmt.where(Document.id == document_id)

        rows = self.db.execute(stmt).all()
        scored: list[tuple[float, int, ValidatedChunkCandidate]] = []
        total_terms = max(1, len(plan.search_terms))

        for chunk, version, document in rows:
            lowered_text = chunk.text.lower()
            matched_terms = sum(1 for t in plan.search_terms if t in lowered_text)
            if matched_terms == 0:
                continue
            lex_score = matched_terms / total_terms
            if document.document_type in plan.preferred_document_types:
                lex_score += 0.15

            page_nums = tuple(
                sorted({link.page_number for link in chunk.page_links})
                or list(range(chunk.page_start, chunk.page_end + 1))
            )
            candidate = ValidatedChunkCandidate(
                chunk_id=chunk.id,
                hospital_id=document.hospital_id,
                patient_id=document.patient_id,
                document_id=document.id,
                document_version_id=version.id,
                document_type=document.document_type,
                display_name=document.display_name,
                chunk_index=chunk.chunk_index,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_heading=chunk.section_heading,
                text=chunk.text,
                text_sha256=chunk.text_sha256,
                chunker_version=chunk.chunker_version,
                embedding_model_id=chunk.embedding_model_id,
                vector_score=0.0,
                distance=1.0,
                page_numbers=page_nums,
                chunk_metadata=dict(chunk.chunk_metadata or {}),
            )
            scored.append((lex_score, -chunk.chunk_index, candidate))

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [(cand, score) for score, _neg_idx, cand in scored[:top_k]]

    def retrieve(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        plan: QueryPlan,
        top_k: int = 8,
        candidate_k: int = 16,
        document_id: UUID | None = None,
    ) -> HybridRetrievalResult:
        """Execute vector + lexical search, DB revalidation, and RRF fusion."""
        warnings: list[str] = []

        lexical_hits = self._lexical_search(
            hospital_id=hospital_id,
            patient_id=patient_id,
            plan=plan,
            top_k=candidate_k,
            document_id=document_id,
        )

        vector_hits: list[ValidatedChunkCandidate] = []
        if self.vector_index_service is not None and self.embedding_adapter is not None:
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
                )
            )

        merged.sort(key=lambda item: (item.rrf_score, -item.chunk_index), reverse=True)
        return HybridRetrievalResult(
            chunks=tuple(merged[:top_k]),
            warnings=tuple(dict.fromkeys(warnings)),
        )
