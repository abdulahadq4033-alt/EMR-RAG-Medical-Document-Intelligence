"""Deterministic extraction of clinical dates and medical entities for chunks."""

import re

from app.rag.context.table_parser import parse_clinical_tables
from app.rag.retrieval.rewriter import extract_medical_entities

_LABELED_DATE_RE = re.compile(
    r"\b(?:Report\s+Date|Visit\s+Date|Encounter\s+Date|Consult\s+Date|Consultation\s+Date|"
    r"Discharge\s+Date|Admission\s+Date|Prescription\s+Date|Collection\s+Date|"
    r"Specimen\s+Date|Measurement\s+Date|Exam\s+Date|Lab\s+Date|Date)\s*:\s*"
    r"(\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)

_ENCOUNTER_DATE_RE = re.compile(
    r"\b(?:Encounter\s+Date|Visit\s+Date|Consult\s+Date|Consultation\s+Date|"
    r"Admission\s+Date|Discharge\s+Date)\s*:\s*(\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)

_MEASUREMENT_DATE_RE = re.compile(
    r"\b(?:Measurement\s+Date|Collection\s+Date|Specimen\s+Date|"
    r"Lab\s+Date|Exam\s+Date|Report\s+Date|Imaging\s+Date)\s*:\s*(\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)

_MED_START_DATE_RE = re.compile(
    r"\b(?:Medication\s+Start\s+Date|Start\s+Date|Started|Initiated)\s*(?::|on)?\s*(\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)

_MED_END_DATE_RE = re.compile(
    r"\b(?:Medication\s+End\s+Date|End\s+Date|Stop\s+Date|Stopped|Discontinued|Completed)\s*(?::|on)?\s*(\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)

_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def extract_explicit_report_date(text: str) -> str | None:
    """Extract an explicitly labeled ISO report/visit/discharge date from text."""
    if not text:
        return None
    matches = _LABELED_DATE_RE.findall(text)
    if not matches:
        return None
    # Prefer the first explicit header date in the block (Report/Discharge/Visit Date)
    return matches[0]


def extract_typed_clinical_dates(
    text: str,
    *,
    fallback_date: str | None = None,
) -> dict[str, str | None]:
    """Extract strictly sourced encounter, measurement, and medication dates without guessing."""
    encounter_match = _ENCOUNTER_DATE_RE.search(text) if text else None
    measurement_match = _MEASUREMENT_DATE_RE.search(text) if text else None
    med_start_match = _MED_START_DATE_RE.search(text) if text else None
    med_end_match = _MED_END_DATE_RE.search(text) if text else None

    table_dates: list[str] = []
    if text:
        for row in parse_clinical_tables(text):
            if row.date_context and _ISO_DATE_RE.search(row.date_context):
                table_dates.append(_ISO_DATE_RE.search(row.date_context).group(1))  # type: ignore[union-attr]

    measurement_date = (
        measurement_match.group(1)
        if measurement_match
        else (table_dates[0] if table_dates else None)
    )
    encounter_date = encounter_match.group(1) if encounter_match else None
    report_date = (
        extract_explicit_report_date(text)
        or measurement_date
        or encounter_date
        or fallback_date
    )

    return {
        "report_date": report_date,
        "encounter_date": encounter_date,
        "measurement_date": measurement_date,
        "medication_start_date": med_start_match.group(1) if med_start_match else None,
        "medication_end_date": med_end_match.group(1) if med_end_match else None,
    }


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
    typed_dates = extract_typed_clinical_dates(combined, fallback_date=fallback_date)
    report_date = typed_dates["report_date"]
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
    if typed_dates["encounter_date"]:
        meta["encounter_date"] = typed_dates["encounter_date"]
    if typed_dates["measurement_date"]:
        meta["measurement_date"] = typed_dates["measurement_date"]
    if typed_dates["medication_start_date"]:
        meta["medication_start_date"] = typed_dates["medication_start_date"]
    if typed_dates["medication_end_date"]:
        meta["medication_end_date"] = typed_dates["medication_end_date"]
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
