"""Optional cross-encoder reranking over already-authorized, revalidated evidence."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
import logging
from threading import Lock
from typing import Protocol

from app.core.config import Settings
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk

logger = logging.getLogger(__name__)

_CROSS_ENCODER_CACHE_LOCK = Lock()
_CROSS_ENCODER_CACHE: dict[tuple[str, str, str, bool], object] = {}


class RerankerError(RuntimeError):
    """Base error raised when reranker loading or inference fails."""


class RerankerUnavailableError(RerankerError):
    """Raised when the configured reranker model cannot be loaded or executed."""


@dataclass(frozen=True)
class RerankerMetadata:
    """Explicit reranker model provenance."""

    model_id: str
    model_revision: str
    device: str


class RerankerProtocol(Protocol):
    """Interface for post-validation query-chunk relevance rerankers."""

    @property
    def metadata(self) -> RerankerMetadata: ...

    def score_pairs(self, query: str, passages: Sequence[str]) -> list[float]: ...

    def health_check(self) -> bool: ...


class CrossEncoderReranker:
    """Lazy-loading local SentenceTransformers CrossEncoder reranker (CPU-isolated)."""

    def __init__(
        self,
        *,
        model_id: str = "cross-encoder/ms-marco-MiniLM-L-6-v2",
        model_revision: str = "main",
        device: str = "cpu",
        local_files_only: bool = True,
        batch_size: int = 16,
    ) -> None:
        self._metadata = RerankerMetadata(
            model_id=model_id,
            model_revision=model_revision,
            device=device,
        )
        self._local_files_only = local_files_only
        self._batch_size = batch_size
        self._model: object | None = None

    @property
    def metadata(self) -> RerankerMetadata:
        return self._metadata

    def _load_model(self):
        if self._model is not None:
            return self._model
        cache_key = (
            self._metadata.model_id,
            self._metadata.model_revision,
            self._metadata.device,
            self._local_files_only,
        )
        with _CROSS_ENCODER_CACHE_LOCK:
            cached = _CROSS_ENCODER_CACHE.get(cache_key)
            if cached is not None:
                self._model = cached
                return cached
            try:
                from sentence_transformers import CrossEncoder

                model = CrossEncoder(
                    self._metadata.model_id,
                    revision=self._metadata.model_revision,
                    device=self._metadata.device,
                    local_files_only=self._local_files_only,
                )
                _CROSS_ENCODER_CACHE[cache_key] = model
                self._model = model
                return model
            except Exception as exc:
                raise RerankerUnavailableError(
                    f"Cross-encoder model '{self._metadata.model_id}' is unavailable."
                ) from exc

    def score_pairs(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        model = self._load_model()
        pairs = [(query, text) for text in passages]
        try:
            raw_scores = model.predict(
                pairs,
                batch_size=self._batch_size,
                show_progress_bar=False,
            )
        except Exception as exc:
            raise RerankerUnavailableError("Cross-encoder inference failed.") from exc
        return [float(s) for s in raw_scores]

    def health_check(self) -> bool:
        try:
            self._load_model()
            return True
        except RerankerError:
            return False


class DeterministicTestReranker:
    """Zero-download deterministic reranker scoring query-token overlap for unit tests."""

    def __init__(self, *, model_id: str = "deterministic-test-reranker-v1") -> None:
        self._metadata = RerankerMetadata(
            model_id=model_id,
            model_revision="test",
            device="cpu",
        )

    @property
    def metadata(self) -> RerankerMetadata:
        return self._metadata

    def score_pairs(self, query: str, passages: Sequence[str]) -> list[float]:
        q_terms = {t.lower() for t in query.split() if len(t) >= 2}
        if not q_terms:
            return [0.0 for _ in passages]
        scores: list[float] = []
        for text in passages:
            lowered = text.lower()
            hits = sum(1 for t in q_terms if t in lowered)
            scores.append(round(hits / len(q_terms), 6))
        return scores

    def health_check(self) -> bool:
        return True


def rerank_evidence_chunks(
    *,
    query: str,
    chunks: Sequence[RetrievedEvidenceChunk],
    reranker: RerankerProtocol,
    top_k: int,
) -> tuple[tuple[RetrievedEvidenceChunk, ...], tuple[str, ...], bool]:
    """Rerank already-authorized chunks while preserving all provenance fields."""
    if not chunks or top_k < 1:
        return tuple(chunks[: max(0, top_k)]), (), False

    try:
        scores = reranker.score_pairs(query, [c.text for c in chunks])
        if len(scores) != len(chunks):
            raise RerankerUnavailableError("Reranker score count mismatch.")
    except RerankerError as exc:
        logger.warning(
            "Reranker unavailable; falling back to pre-rerank RRF order",
            extra={
                "model_id": reranker.metadata.model_id,
                "error_type": exc.__class__.__name__,
            },
        )
        return tuple(chunks[:top_k]), ("reranker_unavailable",), False

    scored_items = [
        (float(score), -chunk.chunk_index, replace(chunk, rerank_score=round(float(score), 6)))
        for chunk, score in zip(chunks, scores)
    ]
    scored_items.sort(key=lambda item: (item[0], item[1]), reverse=True)
    reranked = tuple(item[2] for item in scored_items[:top_k])
    return reranked, (), True


def build_reranker(settings: Settings) -> CrossEncoderReranker | None:
    """Construct the configured cross-encoder reranker when enabled."""
    if not settings.RERANKER_ENABLED:
        return None
    return CrossEncoderReranker(
        model_id=settings.RERANKER_MODEL_ID,
        model_revision=settings.RERANKER_MODEL_REVISION,
        device=settings.RERANKER_DEVICE,
        local_files_only=settings.RERANKER_LOCAL_FILES_ONLY,
    )
