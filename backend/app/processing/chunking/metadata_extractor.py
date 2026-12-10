"""Deterministic extraction of clinical dates and medical entities for chunks."""

import re

from app.rag.context.table_parser import parse_clinical_tables
from app.rag.retrieval.rewriter import extract_medical_entities

_LABELED_DATE_RE = re.compile(
    r"\b(?:Report\s+Date|Visit\s+Date|Discharge\s+Date|Admission\s+Date|"
    r"Prescription\s+Date|Collection\s+Date|Exam\s+Date|Date)\s*:\s*"
    r"(\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)


def extract_explicit_report_date(text: str) -> str | None:
    """Extract an explicitly labeled ISO report/visit/discharge date from text."""
    if not text:
        return None
    matches = _LABELED_DATE_RE.findall(text)
    if not matches:
        return None
    # Prefer the first explicit header date in the block (Report/Discharge/Visit Date)
    return matches[0]


def extract_chunk_contextual_metadata(
    *,
    text: str,
    section_heading: str | None = None,
    document_type: str | None = None,
    document_id: str | None = None,
    document_version_id: str | None = None,
    page_numbers: tuple[int, ...] | list[int] = (),
    fallback_date: str | None = None,
    encounter_id: str | None = None,
) -> dict[str, object]:
    """Deterministically extract traceable clinical metadata for a chunk."""
    combined = f"{section_heading or ''}\n{text}"
    report_date = extract_explicit_report_date(combined) or fallback_date
    entities_list = list(extract_medical_entities(combined))
    seen_entities = {e.lower() for e in entities_list}
    for row in parse_clinical_tables(text):
        label = row.test_name.strip()
        if label and label.lower() not in seen_entities:
            seen_entities.add(label.lower())
            entities_list.append(label)

    meta: dict[str, object] = {
        "medical_entities": tuple(entities_list),
    }
    if report_date:
        meta["report_date"] = report_date
    if document_type:
        meta["document_type"] = document_type
    if document_id:
        meta["parent_document_id"] = document_id
    if document_version_id:
        meta["document_version_id"] = document_version_id
    if page_numbers:
        meta["page_numbers"] = [int(p) for p in page_numbers]
    if section_heading:
        meta["section_heading"] = section_heading
    if encounter_id:
        meta["encounter_id"] = encounter_id
    return meta
