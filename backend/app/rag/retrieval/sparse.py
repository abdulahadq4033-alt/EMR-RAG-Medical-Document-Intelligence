"""Local patient-scoped Okapi BM25 sparse retrieval over PostgreSQL canonical chunks."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
import math
import re
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.models.document import Document, DocumentChunk, DocumentVersion
from app.rag.retrieval.planner import QueryPlan
from app.services.vector_index_service import ValidatedChunkCandidate

_SPARSE_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "what",
        "which",
        "who",
        "when",
        "where",
        "how",
        "are",
        "is",
        "was",
        "were",
        "from",
        "this",
        "that",
        "these",
        "those",
        "have",
        "has",
        "had",
        "did",
        "does",
        "do",
        "into",
        "about",
        "patient",
        "patients",
        "records",
        "record",
        "chart",
        "charts",
        "documented",
        "recorded",
        "listed",
        "measured",
        "summarize",
        "summary",
        "list",
        "show",
        "compare",
        "report",
        "reports",
        "value",
        "values",
        "result",
        "results",
    }
)

# Matches clinical identifiers, slash ratios/units (128/78, mg/dl), decimals, and +/- ions (k+)
_SPARSE_TOKEN_RE = re.compile(
    r"[A-Za-z0-9]+(?:[._/^-][A-Za-z0-9]+)*\+?|%"
)
_SUBTOKEN_SPLIT_RE = re.compile(r"[_.-]+")


def tokenize_clinical_sparse(
    text_value: str,
    *,
    remove_stopwords: bool = True,
) -> list[str]:
    """Tokenize clinical text preserving numbers, units, ratios, and document identifiers."""
    if not text_value:
        return []

    tokens: list[str] = []
    for raw in _SPARSE_TOKEN_RE.findall(text_value.lower()):
        cleaned = raw.strip("._-/")
        if not cleaned:
            continue
        if remove_stopwords and cleaned in _SPARSE_STOPWORDS:
            continue
        if len(cleaned) == 1 and cleaned not in {"%"} and not cleaned.isdigit():
            continue
        tokens.append(cleaned)

        # Also index sub-tokens for underscore/dot/hyphen identifiers (e.g., filenames/dates)
        if any(sep in cleaned for sep in ("_", "-", ".")):
            for part in _SUBTOKEN_SPLIT_RE.split(cleaned):
                if not part or (remove_stopwords and part in _SPARSE_STOPWORDS):
                    continue
                if len(part) >= 2 or part.isdigit():
                    tokens.append(part)
    return tokens


@dataclass(frozen=True)
class SparseDocumentEntry:
    """Weighted sparse token representation of a single authorized DocumentChunk."""

    candidate: ValidatedChunkCandidate
    term_freqs: Counter[str]
    doc_length: int
    document_type: str


class BM25Scorer:
    """In-memory Okapi BM25 scorer over a patient-scoped authorized chunk collection."""

    def __init__(
        self,
        documents: Sequence[SparseDocumentEntry],
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.documents = list(documents)
        self.k1 = k1
        self.b = b
        self.num_docs = len(self.documents)
        self.avg_doc_len = (
            sum(d.doc_length for d in self.documents) / self.num_docs
            if self.num_docs > 0
            else 0.0
        )
        self.doc_freqs: Counter[str] = Counter()
        for doc in self.documents:
            for term in doc.term_freqs.keys():
                self.doc_freqs[term] += 1

    def idf(self, term: str) -> float:
        """Compute strictly non-negative Robertson-Sparck Jones IDF."""
        if self.num_docs == 0:
            return 0.0
        df = self.doc_freqs.get(term, 0)
        return math.log(1.0 + (self.num_docs - df + 0.5) / (df + 0.5))

    def score_query(
        self,
        query_tokens: Sequence[str],
        *,
        preferred_document_types: Sequence[str] = (),
    ) -> list[tuple[ValidatedChunkCandidate, float]]:
        """Score and rank authorized documents for the given sparse query tokens."""
        if not self.documents or not query_tokens:
            return []

        unique_query_terms = list(dict.fromkeys(query_tokens))
        avg_dl = self.avg_doc_len if self.avg_doc_len > 0 else 1.0
        scored: list[tuple[float, int, ValidatedChunkCandidate]] = []

        for entry in self.documents:
            score = 0.0
            for term in unique_query_terms:
                tf = entry.term_freqs.get(term, 0)
                if tf <= 0:
                    continue
                idf_val = self.idf(term)
                denom = tf + self.k1 * (1.0 - self.b + self.b * (entry.doc_length / avg_dl))
                score += idf_val * ((tf * (self.k1 + 1.0)) / denom)

            if score <= 0.0:
                continue

            if entry.document_type in preferred_document_types:
                score *= 1.1

            scored.append((round(score, 6), -entry.candidate.chunk_index, entry.candidate))

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [(cand, score) for score, _neg_idx, cand in scored]


class SparseBM25Retriever:
    """Patient- and tenant-scoped BM25 sparse retriever backed by PostgreSQL canonical chunks."""

    def __init__(
        self,
        db: Session,
        *,
        k1: float = 1.5,
        b: float = 0.75,
        max_patient_chunks: int = 500,
    ) -> None:
        self.db = db
        self.k1 = k1
        self.b = b
        self.max_patient_chunks = max_patient_chunks

    def _set_tenant_context(self, hospital_id: UUID) -> None:
        self.db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hospital_id)},
        )

    def retrieve(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        plan: QueryPlan,
        top_k: int,
        document_id: UUID | None = None,
    ) -> list[tuple[ValidatedChunkCandidate, float]]:
        """Fetch authorized active chunks for the patient and rank them with Okapi BM25."""
        query_tokens = tokenize_clinical_sparse(plan.normalized_question)
        for term in plan.search_terms:
            lowered = term.lower().strip()
            if lowered and lowered not in query_tokens and lowered not in _SPARSE_STOPWORDS:
                query_tokens.append(lowered)

        if not query_tokens or top_k < 1:
            return []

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
            return []

        entries: list[SparseDocumentEntry] = []
        for chunk, version, document in rows:
            body_tokens = tokenize_clinical_sparse(chunk.text)
            heading_tokens = tokenize_clinical_sparse(chunk.section_heading or "")
            doc_id_tokens = tokenize_clinical_sparse(
                f"{document.display_name} {document.document_type}"
            )

            # Weight section headings (2x) and document identifiers/types (2x) for exact matching
            weighted_tokens = [*body_tokens, *heading_tokens, *heading_tokens, *doc_id_tokens, *doc_id_tokens]
            tf_counter = Counter(weighted_tokens)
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
            entries.append(
                SparseDocumentEntry(
                    candidate=candidate,
                    term_freqs=tf_counter,
                    doc_length=max(1, len(weighted_tokens)),
                    document_type=document.document_type,
                )
            )

        scorer = BM25Scorer(entries, k1=self.k1, b=self.b)
        ranked = scorer.score_query(
            query_tokens,
            preferred_document_types=plan.preferred_document_types,
        )
        return ranked[:top_k]
