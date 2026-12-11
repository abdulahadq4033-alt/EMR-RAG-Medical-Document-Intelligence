"""Deterministic patient-scoped query planner for structured and vector retrieval."""

from dataclasses import dataclass
import re
from typing import Literal

QueryTaskType = Literal[
    "demographic_lookup",
    "document_lookup",
    "timeline_summary",
    "lab_result_summary",
    "medication_lookup",
    "encounter_summary",
    "cross_document_comparison",
    "general_record_summary",
]

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "what",
        "are",
        "was",
        "were",
        "from",
        "this",
        "that",
        "have",
        "has",
        "had",
        "into",
        "about",
        "patient",
        "records",
        "record",
        "summarize",
        "summary",
        "list",
        "show",
    }
)

_TASK_RULES: tuple[tuple[QueryTaskType, tuple[str, ...]], ...] = (
    ("cross_document_comparison", ("compare", "comparison", "conflict", "discrepancy", "differ", "between documents")),
    ("lab_result_summary", ("lab", "laboratory", "glucose", "hba1c", "hemoglobin", "sodium", "potassium", "creatinine", "panel", "test result")),
    ("medication_lookup", ("medication", "medications", "prescription", "prescribed", "dose", "dosage", "drug", "mg", "tablet")),
    ("encounter_summary", ("encounter", "visit", "chief complaint", "assessment", "discharge", "admission", "progress note", "soap", "subjective", "objective", "plan", "vitals")),
    ("timeline_summary", ("timeline", "history", "chronological", "recent", "appointments", "over time")),
    ("document_lookup", ("document", "pdf", "report", "upload", "page", "scan")),
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{1,40}")
_DEMOGRAPHIC_RE = re.compile(
    r"\b(age|how\s+old|years\s+old|date\s+of\s+birth|dob|birth\s*date|birthday|"
    r"sex|gender|mrn|medical\s+record\s+number|full\s+name|patient(?:'s)?\s+name|"
    r"demographics?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class QueryPlan:
    """Execution plan guiding structured PostgreSQL and hybrid chunk retrieval."""

    task_type: QueryTaskType
    normalized_question: str
    search_terms: tuple[str, ...]
    retrieve_structured: bool
    retrieve_unstructured: bool
    preferred_document_types: tuple[str, ...]


def extract_search_terms(question: str, *, max_terms: int = 10) -> tuple[str, ...]:
    """Extract deterministic lexical search tokens excluding common stopwords."""
    seen: list[str] = []
    for match in _TOKEN_RE.findall(question):
        lowered = match.lower()
        if lowered in _STOPWORDS or len(lowered) < 2:
            continue
        if lowered not in seen:
            seen.append(lowered)
        if len(seen) >= max_terms:
            break
    return tuple(seen)


def plan_patient_query(
    *,
    normalized_question: str,
    include_structured_records: bool = True,
) -> QueryPlan:
    """Classify supported information-retrieval tasks and retrieval targets."""
    lowered = normalized_question.lower()
    task_type: QueryTaskType = "general_record_summary"
    for candidate_task, keywords in _TASK_RULES:
        if any(kw in lowered for kw in keywords):
            task_type = candidate_task
            break

    if task_type == "general_record_summary" and _DEMOGRAPHIC_RE.search(normalized_question):
        task_type = "demographic_lookup"

    preferred_doc_types: list[str] = []
    if task_type == "lab_result_summary":
        preferred_doc_types.append("lab_report")
    elif task_type == "medication_lookup":
        preferred_doc_types.append("prescription")
    elif task_type == "encounter_summary":
        preferred_doc_types.extend(["discharge_summary", "progress_note"])

    return QueryPlan(
        task_type=task_type,
        normalized_question=normalized_question,
        search_terms=extract_search_terms(normalized_question),
        retrieve_structured=include_structured_records,
        retrieve_unstructured=(task_type != "demographic_lookup"),
        preferred_document_types=tuple(preferred_doc_types),
    )
