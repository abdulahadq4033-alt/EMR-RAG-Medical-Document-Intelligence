"""Parent-child chunk expansion and context-aware dense+BM25 child retrieval."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from threading import Lock
from uuid import UUID, uuid5

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.models.document import Document, DocumentChunk, DocumentVersion
from app.processing.chunking.chunker import (
    _is_table_line,
    _split_oversized_text,
    _split_table_preserving_header,
)
from app.rag.embeddings.adapter import EmbeddingAdapterProtocol, EmbeddingError
from app.rag.retrieval.hybrid import (
    HybridRetrievalResult,
    RetrievedEvidenceChunk,
    compute_rrf_score,
)
from app.rag.retrieval.planner import QueryPlan
from app.rag.retrieval.sparse import BM25Scorer, SparseDocumentEntry, tokenize_clinical_sparse
from app.services.vector_index_service import ValidatedChunkCandidate

PARENT_CHILD_RETRIEVER_VERSION = "parent-child-hybrid-rrf-v1"
_CHILD_UUID_NAMESPACE = UUID("7d41e9a0-3c1b-4d2e-9a88-112233445566")

_CHILD_VEC_CACHE_LOCK = Lock()
_CHILD_VEC_CACHE: dict[tuple[str, str, int], list[float]] = {}


def child_span_uuid(parent_chunk_id: UUID, child_index: int) -> UUID:
    """Derive a deterministic UUIDv5 traceable to a parent DocumentChunk."""
    return uuid5(_CHILD_UUID_NAMESPACE, f"{parent_chunk_id}:{child_index}")


def _cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    return float(sum(a * b for a, b in zip(vec_a, vec_b)))


def split_parent_text_into_child_texts(
    text_value: str,
    *,
    section_heading: str | None = None,
    report_date: str | None = None,
    child_max_chars: int = 420,
    child_overlap_chars: int = 60,
) -> list[str]:
    """Split a parent chunk into smaller child spans preserving table headers and context."""
    cleaned = text_value.strip()
    if not cleaned:
        return []
    if len(cleaned) <= child_max_chars:
        return [cleaned]

    context_prefix_parts: list[str] = []
    if section_heading:
        context_prefix_parts.append(section_heading)
    if report_date and f"Date: {report_date}" not in cleaned and report_date not in cleaned:
        context_prefix_parts.append(f"Report Date: {report_date}")
    context_prefix = "\n".join(context_prefix_parts).strip()

    blocks = [b.strip() for b in cleaned.split("\n\n") if b.strip()]
    raw_pieces: list[str] = []

    for block in blocks:
        lines = block.splitlines()
        is_table_block = len(lines) >= 2 and sum(1 for ln in lines if _is_table_line(ln)) >= 2
        if is_table_block:
            table_pieces = _split_table_preserving_header(block, max_chars=child_max_chars)
            for piece_text, _s, _e in table_pieces:
                if context_prefix and section_heading and section_heading not in piece_text:
                    raw_pieces.append(f"{context_prefix}\n{piece_text}")
                else:
                    raw_pieces.append(piece_text)
        elif len(block) > child_max_chars:
            para_pieces = _split_oversized_text(
                block,
                max_chars=child_max_chars,
                overlap_chars=child_overlap_chars,
            )
            for piece_text, _s, _e in para_pieces:
                raw_pieces.append(piece_text)
        else:
            raw_pieces.append(block)

    # Merge short adjacent non-table blocks up to child_max_chars
    merged: list[str] = []
    buf = ""
    for piece in raw_pieces:
        if not buf:
            buf = piece
        elif len(buf) + 2 + len(piece) <= child_max_chars:
            buf = f"{buf}\n\n{piece}"
        else:
            merged.append(buf)
            buf = piece
    if buf:
        merged.append(buf)
    return merged or [cleaned]


@dataclass(frozen=True)
class ChildChunkSpan:
    """Traceable child evidence span mapped to an authorized parent DocumentChunk."""

    child_id: UUID
    parent_chunk_id: UUID
    hospital_id: UUID
    patient_id: UUID
    document_id: UUID
    document_version_id: UUID
    document_type: str
    display_name: str
    child_index: int
    page_numbers: tuple[int, ...]
    section_heading: str | None
    text: str
    report_date: str | None


class ParentChildRetriever:
    """Indexes/searches smaller child spans and expands hits to authorized parent chunks."""

    def __init__(
        self,
        *,
        db: Session,
        embedding_adapter: EmbeddingAdapterProtocol | None = None,
        child_max_chars: int = 420,
        child_overlap_chars: int = 60,
        rrf_k: int = 60,
        max_patient_chunks: int = 500,
    ) -> None:
        self.db = db
        self.embedding_adapter = embedding_adapter
        self.child_max_chars = child_max_chars
        self.child_overlap_chars = child_overlap_chars
        self.rrf_k = rrf_k
        self.max_patient_chunks = max_patient_chunks

    def _set_tenant_context(self, hospital_id: UUID) -> None:
        self.db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hospital_id)},
        )

    def _get_child_vectors(self, children: Sequence[ChildChunkSpan]) -> list[list[float]]:
        if self.embedding_adapter is None or not children:
            return []
        model_id = self.embedding_adapter.metadata.model_id
        missing_indices: list[int] = []
        missing_texts: list[str] = []
        vectors: list[list[float] | None] = [None] * len(children)

        with _CHILD_VEC_CACHE_LOCK:
            for idx, child in enumerate(children):
                key = (model_id, str(child.child_id), len(child.text))
                cached = _CHILD_VEC_CACHE.get(key)
                if cached is not None:
                    vectors[idx] = cached
                else:
                    missing_indices.append(idx)
                    missing_texts.append(child.text)

        if missing_texts:
            computed = self.embedding_adapter.embed_texts(missing_texts).vectors
            with _CHILD_VEC_CACHE_LOCK:
                for idx, vec in zip(missing_indices, computed):
                    child = children[idx]
                    key = (model_id, str(child.child_id), len(child.text))
                    _CHILD_VEC_CACHE[key] = vec
                    vectors[idx] = vec

        return [v for v in vectors if v is not None]

    def retrieve(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        plan: QueryPlan,
        top_k: int = 8,
        document_id: UUID | None = None,
    ) -> HybridRetrievalResult:
        """Search child chunks via dense+BM25 RRF and return deduplicated parent chunks."""
        if top_k < 1:
            return HybridRetrievalResult(chunks=(), warnings=())

        self._set_tenant_context(hospital_id)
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
            )
            .order_by(DocumentChunk.chunk_index.asc())
            .limit(self.max_patient_chunks)
        )
        if document_id is not None:
            stmt = stmt.where(Document.id == document_id)

        rows = self.db.execute(stmt).all()
        if not rows:
            return HybridRetrievalResult(chunks=(), warnings=())

        parents_by_id: dict[UUID, tuple[DocumentChunk, DocumentVersion, Document, tuple[int, ...]]] = {}
        children: list[ChildChunkSpan] = []

        for chunk, version, document in rows:
            page_nums = tuple(
                sorted({link.page_number for link in chunk.page_links})
                or list(range(chunk.page_start, chunk.page_end + 1))
            )
            parents_by_id[chunk.id] = (chunk, version, document, page_nums)
            meta = chunk.chunk_metadata or {}
            report_date = str(meta["report_date"]) if meta.get("report_date") else None
            child_texts = split_parent_text_into_child_texts(
                chunk.text,
                section_heading=chunk.section_heading,
                report_date=report_date,
                child_max_chars=self.child_max_chars,
                child_overlap_chars=self.child_overlap_chars,
            )
            for c_idx, c_text in enumerate(child_texts):
                children.append(
                    ChildChunkSpan(
                        child_id=child_span_uuid(chunk.id, c_idx),
                        parent_chunk_id=chunk.id,
                        hospital_id=document.hospital_id,
                        patient_id=document.patient_id,
                        document_id=document.id,
                        document_version_id=version.id,
                        document_type=document.document_type,
                        display_name=document.display_name,
                        child_index=c_idx,
                        page_numbers=page_nums,
                        section_heading=chunk.section_heading,
                        text=c_text,
                        report_date=report_date,
                    )
                )

        if not children:
            return HybridRetrievalResult(chunks=(), warnings=())

        # 1. Sparse BM25 scoring over child spans
        sparse_entries: list[SparseDocumentEntry] = []
        child_by_id = {c.child_id: c for c in children}
        for child in children:
            body_tokens = tokenize_clinical_sparse(child.text)
            head_tokens = tokenize_clinical_sparse(child.section_heading or "")
            doc_tokens = tokenize_clinical_sparse(f"{child.display_name} {child.document_type}")
            weighted = [*body_tokens, *head_tokens, *head_tokens, *doc_tokens, *doc_tokens]
            cand = ValidatedChunkCandidate(
                chunk_id=child.child_id,
                hospital_id=child.hospital_id,
                patient_id=child.patient_id,
                document_id=child.document_id,
                document_version_id=child.document_version_id,
                document_type=child.document_type,
                display_name=child.display_name,
                chunk_index=child.child_index,
                page_start=child.page_numbers[0],
                page_end=child.page_numbers[-1],
                section_heading=child.section_heading,
                text=child.text,
                text_sha256="",
                chunker_version="child",
                embedding_model_id=None,
                vector_score=0.0,
                distance=1.0,
                page_numbers=child.page_numbers,
                chunk_metadata={},
            )
            sparse_entries.append(
                SparseDocumentEntry(
                    candidate=cand,
                    term_freqs=Counter(weighted),
                    doc_length=max(1, len(weighted)),
                    document_type=child.document_type,
                )
            )

        query_tokens = tokenize_clinical_sparse(plan.normalized_question)
        for t in plan.search_terms:
            tl = t.lower().strip()
            if tl and tl not in query_tokens:
                query_tokens.append(tl)

        bm25_hits = BM25Scorer(sparse_entries).score_query(
            query_tokens,
            preferred_document_types=plan.preferred_document_types,
        )

        # 2. Dense similarity scoring over child spans
        warnings: list[str] = []
        dense_hits: list[tuple[ChildChunkSpan, float]] = []
        if self.embedding_adapter is not None:
            try:
                q_vec = self.embedding_adapter.embed_query(plan.normalized_question)
                c_vecs = self._get_child_vectors(children)
                scored_dense = [
                    (child, max(0.0, _cosine_similarity(q_vec, c_vec)))
                    for child, c_vec in zip(children, c_vecs)
                ]
                scored_dense.sort(key=lambda item: item[1], reverse=True)
                dense_hits = scored_dense[: max(top_k * 3, 20)]
            except EmbeddingError:
                warnings.append("vector_retrieval_unavailable")

        # 3. RRF over child rankings, then roll up cleanly to authorized parent chunks
        child_ranks: dict[UUID, list[int]] = {}
        child_vec_score: dict[UUID, float] = {}
        child_lex_score: dict[UUID, float] = {}
        child_sources: dict[UUID, list[str]] = {}

        for rank_idx, (child, v_score) in enumerate(dense_hits, start=1):
            child_ranks.setdefault(child.child_id, []).append(rank_idx)
            child_vec_score[child.child_id] = round(v_score, 6)
            child_sources.setdefault(child.child_id, []).append("vector")

        for rank_idx, (cand, l_score) in enumerate(bm25_hits[: max(top_k * 3, 20)], start=1):
            child_ranks.setdefault(cand.chunk_id, []).append(rank_idx)
            child_lex_score[cand.chunk_id] = round(l_score, 6)
            child_sources.setdefault(cand.chunk_id, []).append("lexical")

        parent_best: dict[UUID, tuple[float, ChildChunkSpan]] = {}
        for cid, ranks in child_ranks.items():
            child = child_by_id[cid]
            rrf = compute_rrf_score(ranks, k=self.rrf_k)
            existing = parent_best.get(child.parent_chunk_id)
            if existing is None or rrf > existing[0]:
                parent_best[child.parent_chunk_id] = (rrf, child)

        # Expand matched children to their authorized parent DocumentChunks
        parent_results: list[RetrievedEvidenceChunk] = []
        for parent_id, (rrf, best_child) in parent_best.items():
            chunk, version, document, page_nums = parents_by_id[parent_id]
            meta = chunk.chunk_metadata or {}
            methods = tuple(str(m) for m in (meta.get("extraction_methods") or ()))
            q_warnings = tuple(str(w) for w in (meta.get("quality_warnings") or ()))
            report_date = str(meta["report_date"]) if meta.get("report_date") else None
            entities = tuple(str(e) for e in (meta.get("medical_entities") or ()))
            doc_created = document.created_at.date().isoformat() if document.created_at else None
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
            parent_results.append(
                RetrievedEvidenceChunk(
                    chunk_id=chunk.id,
                    document_id=document.id,
                    document_version_id=version.id,
                    document_type=document.document_type,
                    display_name=document.display_name,
                    chunk_index=chunk.chunk_index,
                    page_start=chunk.page_start,
                    page_end=chunk.page_end,
                    page_numbers=page_nums,
                    section_heading=chunk.section_heading,
                    text=chunk.text,
                    text_sha256=chunk.text_sha256,
                    chunker_version=chunk.chunker_version,
                    embedding_model_id=chunk.embedding_model_id,
                    vector_score=child_vec_score.get(best_child.child_id),
                    lexical_score=child_lex_score.get(best_child.child_id),
                    rrf_score=round(rrf, 6),
                    retrieval_sources=tuple(dict.fromkeys([*child_sources[best_child.child_id], "parent_child"])),
                    extraction_methods=methods,
                    quality_warnings=q_warnings,
                    report_date=report_date,
                    medical_entities=entities,
                    document_created_at=doc_created,
                    encounter_date=enc_date,
                    measurement_date=meas_date,
                    medication_start_date=med_start,
                    medication_end_date=med_end,
                )
            )

        parent_results.sort(key=lambda item: (item.rrf_score, -item.chunk_index), reverse=True)
        return HybridRetrievalResult(
            chunks=tuple(parent_results[:top_k]),
            warnings=tuple(dict.fromkeys(warnings)),
        )
