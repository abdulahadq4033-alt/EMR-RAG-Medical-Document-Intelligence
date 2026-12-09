"""Assemble bounded, provenance-preserving prompt context from RetrievalBundle."""

from dataclasses import dataclass
import json

from app.services.retrieval_service import RetrievalBundle


@dataclass(frozen=True)
class AssembledContext:
    """Formatted prompt context, character accounting, and inherited limitations."""

    formatted_text: str
    included_chunk_ids: tuple[str, ...]
    included_structured_ids: tuple[str, ...]
    inherited_limitations: tuple[str, ...]
    truncated: bool


def assemble_rag_context(
    bundle: RetrievalBundle,
    *,
    max_context_chars: int = 8000,
) -> AssembledContext:
    """Serialize structured records and revalidated chunks within character budget."""
    sections: list[str] = []
    used_chars = 0
    truncated = False
    included_structured: list[str] = []
    included_chunks: list[str] = []
    limitations: list[str] = []

    if "vector_retrieval_unavailable" in bundle.warnings:
        limitations.append(
            "Vector retrieval was unavailable; document results reflect PostgreSQL lexical search only."
        )

    for rec in bundle.structured_records:
        entry = (
            f'<structured_record type="{rec.record_type}" id="{rec.record_id}" '
            f'source_kind="{rec.source_kind}" status="{rec.status}" '
            f'timestamp="{rec.timestamp or ""}">\n'
            f"{json.dumps(rec.data, sort_keys=True)}\n"
            "</structured_record>"
        )
        if used_chars + len(entry) + 1 > max_context_chars:
            truncated = True
            break
        sections.append(entry)
        used_chars += len(entry) + 1
        included_structured.append(str(rec.record_id))

    for chunk in bundle.evidence_chunks:
        pages_str = ",".join(str(p) for p in chunk.page_numbers)
        methods_str = ",".join(chunk.extraction_methods) or "unknown"
        warnings_str = ",".join(chunk.quality_warnings) or "none"
        if "ocr_fallback_used" in chunk.quality_warnings or "low_ocr_confidence" in chunk.quality_warnings:
            limitations.append(
                f"Document '{chunk.display_name}' (pages {pages_str}) includes OCR-extracted text ({warnings_str})."
            )

        entry = (
            f'<document_chunk chunk_id="{chunk.chunk_id}" '
            f'document_id="{chunk.document_id}" '
            f'document_version_id="{chunk.document_version_id}" '
            f'document_type="{chunk.document_type}" '
            f'pages="{pages_str}" '
            f'extraction_methods="{methods_str}" '
            f'quality_warnings="{warnings_str}" '
            f'section="{chunk.section_heading or ""}">\n'
            f"{chunk.text}\n"
            "</document_chunk>"
        )
        if used_chars + len(entry) + 1 > max_context_chars:
            truncated = True
            break
        sections.append(entry)
        used_chars += len(entry) + 1
        included_chunks.append(str(chunk.chunk_id))

    if truncated:
        limitations.append(
            "Retrieved evidence exceeded context budget and was truncated."
        )

    return AssembledContext(
        formatted_text="\n".join(sections),
        included_chunk_ids=tuple(included_chunks),
        included_structured_ids=tuple(included_structured),
        inherited_limitations=tuple(dict.fromkeys(limitations)),
        truncated=truncated,
    )
