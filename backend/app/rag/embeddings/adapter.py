"""Provider-isolated embedding adapters with version and dimension validation."""

from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
import math
import struct
from threading import Lock
from typing import Protocol

from app.core.config import Settings

_EMBEDDING_CACHE_LOCK = Lock()
_EMBEDDING_MODEL_CACHE: dict[tuple[str, str, bool], object] = {}


class EmbeddingError(RuntimeError):
    """Base error raised when embedding generation or validation fails."""


class EmbeddingUnavailableError(EmbeddingError):
    """Raised when the configured embedding model cannot be loaded or executed."""


@dataclass(frozen=True)
class EmbeddingMetadata:
    """Explicit embedding model and preprocessing provenance."""

    model_id: str
    model_revision: str
    dimension: int
    preprocessing_version: str


@dataclass(frozen=True)
class EmbeddingResult:
    """Batch embedding output paired with model provenance metadata."""

    vectors: list[list[float]]
    metadata: EmbeddingMetadata


class EmbeddingAdapterProtocol(Protocol):
    """Separate embedding capability interface (never coupled to LLM generation)."""

    @property
    def metadata(self) -> EmbeddingMetadata: ...

    def embed_texts(self, texts: Sequence[str]) -> EmbeddingResult: ...

    def embed_query(self, query: str) -> list[float]: ...

    def health_check(self) -> bool: ...


def preprocess_for_embedding(text: str) -> str:
    """Deterministic whitespace normalization prior to embedding."""
    return " ".join(text.split())


class SentenceTransformerEmbeddingAdapter:
    """Local SentenceTransformer embedding adapter with lazy loading."""

    def __init__(
        self,
        *,
        model_id: str,
        model_revision: str = "main",
        expected_dimension: int = 384,
        preprocessing_version: str = "v1",
        batch_size: int = 32,
        local_files_only: bool = True,
    ) -> None:
        self._metadata = EmbeddingMetadata(
            model_id=model_id,
            model_revision=model_revision,
            dimension=expected_dimension,
            preprocessing_version=preprocessing_version,
        )
        self._batch_size = batch_size
        self._local_files_only = local_files_only
        self._model = None

    @property
    def metadata(self) -> EmbeddingMetadata:
        return self._metadata

    def _load_model(self):
        if self._model is not None:
            return self._model
        cache_key = (
            self._metadata.model_id,
            self._metadata.model_revision,
            self._local_files_only,
        )
        with _EMBEDDING_CACHE_LOCK:
            cached = _EMBEDDING_MODEL_CACHE.get(cache_key)
            if cached is not None:
                self._model = cached
                return cached
            try:
                from sentence_transformers import SentenceTransformer

                model = SentenceTransformer(
                    self._metadata.model_id,
                    revision=self._metadata.model_revision,
                    local_files_only=self._local_files_only,
                )
                _EMBEDDING_MODEL_CACHE[cache_key] = model
                self._model = model
                return model
            except Exception as exc:
                raise EmbeddingUnavailableError(
                    f"Embedding model '{self._metadata.model_id}' is unavailable."
                ) from exc

    def embed_texts(self, texts: Sequence[str]) -> EmbeddingResult:
        if not texts:
            return EmbeddingResult(vectors=[], metadata=self._metadata)

        cleaned = [preprocess_for_embedding(item) for item in texts]
        model = self._load_model()

        try:
            raw = model.encode(
                cleaned,
                batch_size=self._batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        except Exception as exc:
            raise EmbeddingUnavailableError("Failed to compute text embeddings.") from exc

        vectors = [[float(v) for v in row] for row in raw]
        for vec in vectors:
            if len(vec) != self._metadata.dimension:
                raise EmbeddingError(
                    f"Embedding dimension mismatch: expected {self._metadata.dimension}, got {len(vec)}."
                )

        return EmbeddingResult(vectors=vectors, metadata=self._metadata)

    def embed_query(self, query: str) -> list[float]:
        result = self.embed_texts([query])
        return result.vectors[0]

    def health_check(self) -> bool:
        try:
            self._load_model()
            return True
        except EmbeddingError:
            return False


class DeterministicHashEmbeddingAdapter:
    """Offline deterministic unit-vector embedding adapter for reproducible tests."""

    def __init__(
        self,
        *,
        model_id: str = "deterministic-hash-v1",
        model_revision: str = "test",
        dimension: int = 384,
        preprocessing_version: str = "v1",
    ) -> None:
        if dimension < 16:
            raise ValueError("Embedding dimension must be at least 16.")
        self._metadata = EmbeddingMetadata(
            model_id=model_id,
            model_revision=model_revision,
            dimension=dimension,
            preprocessing_version=preprocessing_version,
        )

    @property
    def metadata(self) -> EmbeddingMetadata:
        return self._metadata

    def _vectorize(self, text: str) -> list[float]:
        normalized = preprocess_for_embedding(text).encode("utf-8")
        values: list[float] = []
        counter = 0
        while len(values) < self._metadata.dimension:
            digest = hashlib.sha256(
                normalized + counter.to_bytes(4, "big")
            ).digest()
            for offset in range(0, len(digest), 4):
                if len(values) >= self._metadata.dimension:
                    break
                raw_int = struct.unpack(">i", digest[offset : offset + 4])[0]
                values.append(raw_int / 2147483648.0)
            counter += 1

        norm = math.sqrt(sum(v * v for v in values)) or 1.0
        return [v / norm for v in values]

    def embed_texts(self, texts: Sequence[str]) -> EmbeddingResult:
        if not texts:
            return EmbeddingResult(vectors=[], metadata=self._metadata)
        return EmbeddingResult(
            vectors=[self._vectorize(item) for item in texts],
            metadata=self._metadata,
        )

    def embed_query(self, query: str) -> list[float]:
        return self._vectorize(query)

    def health_check(self) -> bool:
        return True


def build_embedding_adapter(settings: Settings) -> SentenceTransformerEmbeddingAdapter:
    """Construct the configured production embedding adapter from Settings."""
    return SentenceTransformerEmbeddingAdapter(
        model_id=settings.EMBEDDING_MODEL_ID,
        model_revision=settings.EMBEDDING_MODEL_REVISION,
        expected_dimension=settings.EMBEDDING_DIMENSION,
        preprocessing_version=settings.EMBEDDING_PREPROCESSING_VERSION,
        batch_size=settings.EMBEDDING_BATCH_SIZE,
        local_files_only=settings.EMBEDDING_LOCAL_FILES_ONLY,
    )
