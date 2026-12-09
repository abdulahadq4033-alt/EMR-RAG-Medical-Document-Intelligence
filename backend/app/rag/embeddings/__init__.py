"""Separate embedding model adapters independent from generation models."""

from app.rag.embeddings.adapter import (
    DeterministicHashEmbeddingAdapter,
    EmbeddingAdapterProtocol,
    EmbeddingError,
    EmbeddingMetadata,
    EmbeddingResult,
    EmbeddingUnavailableError,
    SentenceTransformerEmbeddingAdapter,
    build_embedding_adapter,
    preprocess_for_embedding,
)

__all__ = [
    "DeterministicHashEmbeddingAdapter",
    "EmbeddingAdapterProtocol",
    "EmbeddingError",
    "EmbeddingMetadata",
    "EmbeddingResult",
    "EmbeddingUnavailableError",
    "SentenceTransformerEmbeddingAdapter",
    "build_embedding_adapter",
    "preprocess_for_embedding",
]
