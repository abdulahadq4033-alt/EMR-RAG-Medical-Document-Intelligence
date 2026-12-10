"""Deterministic temporal query analysis, date-type provenance, and evidence ordering."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
import re
from typing import Literal
from uuid import UUID

from app.processing.chunking.metadata_extractor import extract_typed_clinical_dates
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk
from app.rag.retrieval.planner import extract_search_terms
from app.rag.retrieval.structured import StructuredRecordItem

TemporalIntent = Literal["none", "latest", "previous", "trend", "point_in_time"]

_LATEST_RE = re.compile(
    r"\b(latest|most\s+recent|newest|last\s+(?:available|recorded|documented))\b",
    re.IGNORECASE,
)
_PREVIOUS_RE = re.compile(
    r"\b(previous|earlier\s+(?:measurement|lab|result|test|report|visit|encounter|medication|dose)|"
    r"prior\s+(?:measurement|lab|result|test|glucose|hba1c|potassium|report)|"
    r"preceding\s+(?:measurement|lab|result|report))\b",
    re.IGNORECASE,
)
_TREND_RE = re.compile(
    r"\b(changed|change\s+(?:in|over)|trend|over\s+time|trajectory|progression)\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_MONTH_YEAR_RE = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+(20\d{2})\b",
    re.IGNORECASE,
)

_MONTH_NUM = {
    "january": "01",
    "february": "02",
    "march": "03",
    "april": "04",
    "may": "05",
    "june": "06",
    "july": "07",
    "august": "08",
    "september": "09",
    "october": "10",
    "november": "11",
    "december": "12",
}


@dataclass(frozen=True)
class TemporalQueryAnalysis:
    """Structured temporal intent and explicit date targets parsed from a query."""

    intent: TemporalIntent
    target_dates: tuple[str, ...]
    target_year_months: tuple[str, ...]
    comparative_terms: tuple[str, ...]


def analyze_temporal_query(question: str) -> TemporalQueryAnalysis:
    """Deterministically detect temporal retrieval intent without guessing dates."""
    if not question:
        return TemporalQueryAnalysis(
            intent="none",
            target_dates=(),
            target_year_months=(),
            comparative_terms=(),
        )

    iso_dates = tuple(dict.fromkeys(_ISO_DATE_RE.findall(question)))
    ym_hits: list[str] = []
    for month_name, year in _MONTH_YEAR_RE.findall(question):
        mm = _MONTH_NUM.get(month_name.lower())
        if mm:
            ym_hits.append(f"{year}-{mm}")
    target_ym = tuple(dict.fromkeys(ym_hits))

    is_trend = bool(_TREND_RE.search(question)) or (
        len(iso_dates) + len(target_ym) >= 2
    )
    is_latest = bool(_LATEST_RE.search(question))
    is_previous = bool(_PREVIOUS_RE.search(question))

    if is_trend:
        intent: TemporalIntent = "trend"
    elif is_previous:
        intent = "previous"
    elif is_latest:
        intent = "latest"
    elif iso_dates or target_ym:
        intent = "point_in_time"
    else:
        intent = "none"

    comp_terms: list[str] = []
    for pat in (_TREND_RE, _LATEST_RE, _PREVIOUS_RE):
        comp_terms.extend(m.group(0).lower() for m in pat.finditer(question))

    return TemporalQueryAnalysis(
        intent=intent,
        target_dates=iso_dates,
        target_year_months=target_ym,
        comparative_terms=tuple(dict.fromkeys(comp_terms)),
    )


def _norm_iso_prefix(ts: str | None) -> str | None:
    if not ts:
        return None
    m = re.match(r"^\s*(\d{4}-\d{2}-\d{2})", ts)
    return m.group(1) if m else None


def annotate_temporal_chunks(
    *,
    chunks: Sequence[RetrievedEvidenceChunk],
    structured_records: Sequence[StructuredRecordItem] = (),
) -> tuple[RetrievedEvidenceChunk, ...]:
    """Attach strictly source-backed document, encounter, measurement, and medication dates."""
    doc_created_by_id: dict[UUID, str] = {}
    encounter_dates: list[str] = []

    for rec in structured_records:
        if rec.record_type == "document_metadata" and rec.timestamp:
            iso = _norm_iso_prefix(rec.timestamp)
            if iso:
                doc_created_by_id[rec.record_id] = iso
        elif rec.record_type == "encounter":
            iso = _norm_iso_prefix(rec.timestamp)
            if iso:
                encounter_dates.append(iso)

    annotated: list[RetrievedEvidenceChunk] = []
    for chunk in chunks:
        typed = extract_typed_clinical_dates(
            f"{chunk.section_heading or ''}\n{chunk.text}",
            fallback_date=chunk.report_date,
        )
        doc_created = (
            getattr(chunk, "document_created_at", None)
            or doc_created_by_id.get(chunk.document_id)
        )
        measurement_date = (
            getattr(chunk, "measurement_date", None)
            or typed["measurement_date"]
            or (
                chunk.report_date
                if chunk.document_type in ("lab_report", "imaging_report")
                else None
            )
        )
        encounter_date = (
            getattr(chunk, "encounter_date", None)
            or typed["encounter_date"]
            or (
                chunk.report_date
                if chunk.document_type in ("progress_note", "discharge_summary")
                else None
            )
        )
        med_start = getattr(chunk, "medication_start_date", None) or typed["medication_start_date"]
        med_end = getattr(chunk, "medication_end_date", None) or typed["medication_end_date"]
        effective_report_date = (
            chunk.report_date
            or measurement_date
            or encounter_date
            or med_start
            or med_end
        )

        annotated.append(
            replace(
                chunk,
                report_date=effective_report_date,
                document_created_at=doc_created,
                encounter_date=encounter_date,
                measurement_date=measurement_date,
                medication_start_date=med_start,
                medication_end_date=med_end,
            )
        )
    return tuple(annotated)


def effective_clinical_date(chunk: RetrievedEvidenceChunk) -> str | None:
    """Return the most specific explicitly clinical date for ordering (never document upload alone)."""
    return (
        getattr(chunk, "measurement_date", None)
        or getattr(chunk, "encounter_date", None)
        or getattr(chunk, "medication_end_date", None)
        or getattr(chunk, "medication_start_date", None)
        or chunk.report_date
    )


def select_and_order_temporal_chunks(
    *,
    chunks: Sequence[RetrievedEvidenceChunk],
    query_analysis: TemporalQueryAnalysis,
    question: str,
    top_k: int,
) -> tuple[RetrievedEvidenceChunk, ...]:
    """Select and preserve relevant dated spans for temporal queries without sacrificing RRF relevance."""
    if not chunks or query_analysis.intent == "none" or top_k < 1:
        return tuple(chunks[:top_k])

    q_terms = set(extract_search_terms(question, max_terms=10))
    candidates = list(chunks)
    max_rrf = max((c.rrf_score for c in candidates), default=0.0)
    min_rel_floor = max_rrf * 0.45

    def _matches_target_date(ch: RetrievedEvidenceChunk) -> bool:
        c_date = effective_clinical_date(ch)
        all_text_dates = set(_ISO_DATE_RE.findall(ch.text))
        if c_date:
            all_text_dates.add(c_date)
        for td in query_analysis.target_dates:
            if td in all_text_dates:
                return True
        for ym in query_analysis.target_year_months:
            if any(d.startswith(ym) for d in all_text_dates):
                return True
        return False

    def _relevance_overlap(ch: RetrievedEvidenceChunk) -> int:
        if not q_terms:
            return 0
        lowered = f"{ch.section_heading or ''} {ch.text}".lower()
        return sum(1 for t in q_terms if t in lowered)

    if query_analysis.intent == "point_in_time":
        def _pit_score(ch: RetrievedEvidenceChunk) -> float:
            bonus = (
                0.004
                if (_matches_target_date(ch) and _relevance_overlap(ch) >= 1 and ch.rrf_score >= min_rel_floor)
                else 0.0
            )
            return ch.rrf_score + bonus

        ranked = sorted(candidates, key=_pit_score, reverse=True)
        return tuple(ranked[:top_k])

    if query_analysis.intent == "latest":
        strong_floor = max_rrf * 0.70
        strong = [c for c in candidates if c.rrf_score >= strong_floor and _relevance_overlap(c) > 0 and effective_clinical_date(c)]
        if len(strong) >= 2:
            strong.sort(key=lambda ch: (effective_clinical_date(ch) or "", ch.rrf_score), reverse=True)
            seen_ids = {c.chunk_id for c in strong}
            rest = [c for c in candidates if c.chunk_id not in seen_ids]
            return tuple([*strong, *rest][:top_k])
        return tuple(candidates[:top_k])

    if query_analysis.intent in ("trend", "previous"):
        selected: list[RetrievedEvidenceChunk] = []
        seen_ids: set[UUID] = set()
        seen_dates: set[str] = set()

        # Pass 1: preserve one strong representative per distinct explicit clinical date
        prev_floor = max_rrf * 0.55 if query_analysis.intent == "previous" else min_rel_floor
        for ch in candidates:
            c_date = effective_clinical_date(ch)
            if (
                c_date
                and c_date not in seen_dates
                and ch.rrf_score >= prev_floor
                and _relevance_overlap(ch) > 0
            ):
                selected.append(ch)
                seen_ids.add(ch.chunk_id)
                seen_dates.add(c_date)
                if len(selected) >= top_k:
                    break

        if query_analysis.intent == "previous" and len(selected) >= 2:
            selected.sort(
                key=lambda ch: (
                    effective_clinical_date(ch) or "9999-99-99",
                    -ch.rrf_score,
                )
            )

        # Pass 2: fill remaining slots in strict RRF order (preserves same-date conflict/amended reports)
        for ch in candidates:
            if len(selected) >= top_k:
                break
            if ch.chunk_id not in seen_ids:
                selected.append(ch)
                seen_ids.add(ch.chunk_id)

        return tuple(selected[:top_k])

    return tuple(candidates[:top_k])
