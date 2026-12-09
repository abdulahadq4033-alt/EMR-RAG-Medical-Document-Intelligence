"""Configurable structure-aware document chunking."""

from app.processing.chunking.chunker import (
    ChunkPageSpan,
    PageTextInput,
    StructureAwareChunker,
    StructuredChunk,
)

__all__ = [
    "ChunkPageSpan",
    "PageTextInput",
    "StructureAwareChunker",
    "StructuredChunk",
]
