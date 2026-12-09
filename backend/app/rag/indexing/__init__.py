"""ChromaDB vector indexing adapters and rebuild tooling."""

from app.rag.indexing.chroma_store import (
    ChromaVectorIndex,
    VectorCandidate,
    VectorIndexError,
    VectorIndexProtocol,
    VectorIndexUnavailableError,
    VectorRecordInput,
    build_chroma_collection_name,
    build_chroma_index,
)

__all__ = [
    "ChromaVectorIndex",
    "VectorCandidate",
    "VectorIndexError",
    "VectorIndexProtocol",
    "VectorIndexUnavailableError",
    "VectorRecordInput",
    "build_chroma_collection_name",
    "build_chroma_index",
]
