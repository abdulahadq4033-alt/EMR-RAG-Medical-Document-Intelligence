"""Assemble bounded, provenance-preserving prompt context from RetrievalBundle."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import TYPE_CHECKING

from app.rag.context.table_parser import validate_table_row_completeness

if TYPE_CHECKING:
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

    def _append_structured(rec) -> bool:
        nonlocal used_chars, truncated
        entry = (
            f'<structured_record type="{rec.record_type}" id="{rec.record_id}" '
            f'source_kind="{rec.source_kind}" status="{rec.status}" '
            f'timestamp="{rec.timestamp or ""}">\n'
            f"{json.dumps(rec.data, sort_keys=True)}\n"
            "</structured_record>"
        )
        if used_chars + len(entry) + 1 > max_context_chars:
            truncated = True
            return False
        sections.append(entry)
        used_chars += len(entry) + 1
        included_structured.append(str(rec.record_id))
        return True

    def _append_chunk(chunk) -> bool:
        nonlocal used_chars, truncated
        pages_str = ",".join(str(p) for p in chunk.page_numbers)
        methods_str = ",".join(chunk.extraction_methods) or "unknown"
        warnings_str = ",".join(chunk.quality_warnings) or "none"
        if "ocr_fallback_used" in chunk.quality_warnings or "low_ocr_confidence" in chunk.quality_warnings:
            limitations.append(
                f"Document '{chunk.display_name}' (pages {pages_str}) includes OCR-extracted text ({warnings_str})."
            )
        table_check = validate_table_row_completeness(
            chunk.text,
            date_context=getattr(chunk, "report_date", None),
        )
        if table_check.has_table and not table_check.is_complete:
            limitations.append(
                f"Document '{chunk.display_name}' (pages {pages_str}) contains a table fragment without complete row labels or units."
            )

        report_date = getattr(chunk, "report_date", None) or ""
        doc_created = getattr(chunk, "document_created_at", None) or ""
        encounter_date = getattr(chunk, "encounter_date", None) or ""
        measurement_date = getattr(chunk, "measurement_date", None) or ""
        med_start = getattr(chunk, "medication_start_date", None) or ""
        med_end = getattr(chunk, "medication_end_date", None) or ""
        entities_str = ",".join(getattr(chunk, "medical_entities", ()) or ())
        entry = (
            f'<document_chunk chunk_id="{chunk.chunk_id}" '
            f'document_id="{chunk.document_id}" '
            f'document_version_id="{chunk.document_version_id}" '
            f'document_type="{chunk.document_type}" '
            f'pages="{pages_str}" '
            f'report_date="{report_date}" '
            f'document_created_at="{doc_created}" '
            f'encounter_date="{encounter_date}" '
            f'measurement_date="{measurement_date}" '
            f'med_start_date="{med_start}" '
            f'med_end_date="{med_end}" '
            f'entities="{entities_str}" '
            f'extraction_methods="{methods_str}" '
            f'quality_warnings="{warnings_str}" '
            f'section="{chunk.section_heading or ""}">\n'
            f"{chunk.text}\n"
            "</document_chunk>"
        )
        if used_chars + len(entry) + 1 > max_context_chars:
            truncated = True
            return False
        sections.append(entry)
        used_chars += len(entry) + 1
        included_chunks.append(str(chunk.chunk_id))
        return True

    doc_priority_tasks = {
        "lab_result_summary",
        "medication_lookup",
        "document_lookup",
        "cross_document_comparison",
    }
    if bundle.plan.task_type in doc_priority_tasks and bundle.evidence_chunks:
        primary_structured = [r for r in bundle.structured_records if r.record_type == "patient"]
        secondary_structured = [r for r in bundle.structured_records if r.record_type != "patient"]
        for rec in primary_structured:
            if not _append_structured(rec):
                break
        for chunk in bundle.evidence_chunks:
            if not _append_chunk(chunk):
                break
        if not truncated:
            for rec in secondary_structured:
                if not _append_structured(rec):
                    break
    else:
        for rec in bundle.structured_records:
            if not _append_structured(rec):
                break
        for chunk in bundle.evidence_chunks:
            if not _append_chunk(chunk):
                break

    for conflict in getattr(bundle, "detected_conflicts", ()) or ():
        limitations.append(f"{conflict.summary}. {conflict.advisory_note}")
        conflict_entry = (
            f'<detected_conflict type="{conflict.conflict_type}" '
            f'subject="{conflict.subject}" '
            f'precedence_mode="{conflict.precedence_mode}" '
            f'precedence_status="{conflict.precedence_status}">\n'
            f"{conflict.summary}\n"
            f"Note: {conflict.advisory_note}\n"
            "</detected_conflict>"
        )
        if used_chars + len(conflict_entry) + 1 <= max_context_chars:
            sections.append(conflict_entry)
            used_chars += len(conflict_entry) + 1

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
