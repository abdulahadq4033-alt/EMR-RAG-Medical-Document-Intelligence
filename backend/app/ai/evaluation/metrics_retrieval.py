"""Deterministic information-retrieval metrics for RAG evaluation."""

from collections.abc import Mapping, Sequence
import math
from uuid import UUID

from app.ai.evaluation.schemas import RetrievalCaseMetrics


def compute_recall_at_k(
    retrieved_ids: Sequence[UUID],
    relevant_ids: set[UUID],
    k: int,
) -> float | None:
    """Compute Recall@K; returns None when there are no expected relevant chunks."""
    if not relevant_ids:
        return None
    top = set(retrieved_ids[:k])
    return round(len(top & relevant_ids) / len(relevant_ids), 4)


def compute_precision_at_k(
    retrieved_ids: Sequence[UUID],
    relevant_ids: set[UUID],
    k: int,
) -> float | None:
    """Compute Precision@K; returns None when there are no expected relevant chunks."""
    if not relevant_ids:
        return None
    top = list(retrieved_ids[:k])
    if not top:
        return 0.0
    hits = sum(1 for cid in top if cid in relevant_ids)
    return round(hits / len(top), 4)


def compute_hit_rate_at_k(
    retrieved_ids: Sequence[UUID],
    relevant_ids: set[UUID],
    k: int,
) -> float | None:
    """Return 1.0 if at least one relevant chunk appears in top-K, else 0.0."""
    if not relevant_ids:
        return None
    top = set(retrieved_ids[:k])
    return 1.0 if (top & relevant_ids) else 0.0


def compute_mrr(
    retrieved_ids: Sequence[UUID],
    relevant_ids: set[UUID],
    k: int | None = None,
) -> float | None:
    """Compute Reciprocal Rank of the first relevant chunk (within top-K if given)."""
    if not relevant_ids:
        return None
    window = retrieved_ids[:k] if k is not None else retrieved_ids
    for rank, cid in enumerate(window, start=1):
        if cid in relevant_ids:
            return round(1.0 / rank, 4)
    return 0.0


def compute_ndcg_at_k(
    retrieved_ids: Sequence[UUID],
    relevance_grades: Mapping[UUID, int],
    k: int,
) -> float | None:
    """Compute Normalized Discounted Cumulative Gain at K using graded relevance."""
    positive_grades = sorted(
        (g for g in relevance_grades.values() if g > 0), reverse=True
    )
    if not positive_grades:
        return None

    dcg = 0.0
    for idx, cid in enumerate(retrieved_ids[:k], start=1):
        rel = int(relevance_grades.get(cid, 0))
        if rel > 0:
            dcg += ((2**rel) - 1) / math.log2(idx + 1)

    idcg = 0.0
    for idx, rel in enumerate(positive_grades[:k], start=1):
        idcg += ((2**rel) - 1) / math.log2(idx + 1)

    if idcg == 0.0:
        return 0.0
    return round(dcg / idcg, 4)


def score_retrieval_case(
    *,
    retrieved_ids: Sequence[UUID],
    relevance_grades: Mapping[UUID, int],
    k: int,
    isolation_passed: bool = True,
    leakage_count: int = 0,
) -> RetrievalCaseMetrics:
    """Compute all deterministic retrieval metrics for a single evaluation case."""
    relevant_ids = {cid for cid, grade in relevance_grades.items() if grade > 0}
    top = list(retrieved_ids[:k])
    relevant_hits = len(set(top) & relevant_ids)

    return RetrievalCaseMetrics(
        recall_at_k=compute_recall_at_k(retrieved_ids, relevant_ids, k),
        precision_at_k=compute_precision_at_k(retrieved_ids, relevant_ids, k),
        hit_rate_at_k=compute_hit_rate_at_k(retrieved_ids, relevant_ids, k),
        mrr=compute_mrr(retrieved_ids, relevant_ids, k),
        ndcg_at_k=compute_ndcg_at_k(retrieved_ids, relevance_grades, k),
        retrieved_count=len(top),
        relevant_retrieved_count=relevant_hits,
        expected_relevant_count=len(relevant_ids),
        isolation_passed=isolation_passed,
        leakage_count=leakage_count,
    )
