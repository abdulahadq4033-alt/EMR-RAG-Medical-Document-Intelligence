"""Deterministic clinical contradiction detection and configurable precedence policy."""

from collections.abc import Sequence
from dataclasses import dataclass
import re
from typing import Literal
from uuid import UUID

from app.rag.context.table_parser import parse_clinical_tables
from app.rag.context.temporal import effective_clinical_date
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk
from app.rag.retrieval.structured import StructuredRecordItem

PrecedenceMode = Literal[
    "neutral_preserve_both",
    "structured_over_unstructured",
    "newer_report_advisory",
]

ConflictType = Literal[
    "medication_dosage_conflict",
    "lab_value_conflict",
    "clinical_assertion_conflict",
    "superseded_report_conflict",
]

_MED_DOSE_RE = re.compile(
    r"\b(metformin|lisinopril|atorvastatin|amlodipine|insulin\s+glargine|insulin|"
    r"warfarin|apixaban|aspirin|furosemide|levothyroxine|losartan|omeprazole|"
    r"amoxicillin|prednisone|gabapentin|cholecalciferol|clopidogrel|rosuvastatin)\b"
    r"[^.\n;]{0,36}?\b(\d+(?:\.\d+)?)\s*(mg|mcg|g|units?|iu|ml)\b",
    re.IGNORECASE,
)

_INLINE_LAB_RE = re.compile(
    r"\b(hba1c|hemoglobin\s+a1c|fasting\s+glucose|glucose|serum\s+potassium|potassium|"
    r"sodium|creatinine|egfr|ferritin|vitamin\s+d|tsh|ldl|hdl|triglycerides|"
    r"troponin(?:\s*i|\s*t)?|inr|alt|ast|hemoglobin|platelets|wbc)\b"
    r"\s*(?:was|is|:|=|\bof\b)?\s*(\d+(?:\.\d+)?)\s*"
    r"(%|mg/dl|g/dl|mmol/l|miu/l|u/l|iu/l|ng/ml|ng/l|pg/ml|ml/min|mmhg)?",
    re.IGNORECASE,
)

_NEGATION_FINDING_PATTERNS: tuple[tuple[str, re.Pattern[str], re.Pattern[str]], ...] = (
    (
        "penicillin_allergy",
        re.compile(r"\b(?:penicillin\s+allergy|allergic\s+to\s+penicillin)\b", re.IGNORECASE),
        re.compile(r"\b(?:no\s+known\s+(?:drug\s+)?allergies|nkda|no\s+penicillin\s+allergy|denies\s+penicillin\s+allergy)\b", re.IGNORECASE),
    ),
    (
        "atrial_fibrillation",
        re.compile(r"\b(?:confirmed|documented|active|persistent|paroxysmal)\s+atrial\s+fibrillation\b", re.IGNORECASE),
        re.compile(r"\b(?:zero\s+episodes\s+of\s+atrial\s+fibrillation|no\s+atrial\s+fibrillation|negative\s+for\s+atrial\s+fibrillation)\b", re.IGNORECASE),
    ),
    (
        "chest_pain",
        re.compile(r"\b(?:reports|active|acute|presenting\s+with)\s+chest\s+pain\b", re.IGNORECASE),
        re.compile(r"\b(?:no\s+chest\s+pain|without\s+(?:acute\s+)?chest\s+pain|denies\s+chest\s+pain)\b", re.IGNORECASE),
    ),
)

_SUPERSEDED_RE = re.compile(
    r"\b(addendum|amended\s+report|corrected\s+report|superseded|supersedes|revised\s+report)\b",
    re.IGNORECASE,
)

CONFLICT_DISCLOSURE_RE = re.compile(
    r"\b(conflict|conflicting|discrepancy|discrepancies|discrepant|differ|differs|differing|"
    r"inconsistent|contradict|contradicting|mismatch|reconcile|both\s+sources|whereas|however|while\s+the)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ConflictClaim:
    """Single source-backed claim participating in a clinical contradiction."""

    value: str
    unit: str | None
    document_id: UUID
    document_version_id: UUID
    display_name: str
    document_type: str
    page_numbers: tuple[int, ...]
    clinical_date: str | None
    document_created_at: str | None
    extraction_methods: tuple[str, ...]
    stopped_or_superseded: bool = False


@dataclass(frozen=True)
class DetectedConflict:
    """Deterministic clinical conflict paired with non-silent precedence guidance."""

    conflict_type: ConflictType
    subject: str
    claims: tuple[ConflictClaim, ...]
    precedence_mode: PrecedenceMode
    precedence_status: Literal["unresolved_preserve_both", "advisory_preference_preserve_both"]
    advisory_note: str
    summary: str


def _normalize_subject(raw: str) -> str:
    lowered = " ".join(raw.lower().split())
    if lowered == "hemoglobin a1c":
        return "hba1c"
    if lowered == "serum potassium":
        return "potassium"
    if lowered == "fasting glucose":
        return "glucose"
    if lowered.startswith("vitamin d"):
        return "vitamin d"
    return lowered


def _claim_from_chunk(
    *,
    chunk: RetrievedEvidenceChunk,
    value: str,
    unit: str | None,
    stopped_or_superseded: bool = False,
) -> ConflictClaim:
    return ConflictClaim(
        value=value,
        unit=unit,
        document_id=chunk.document_id,
        document_version_id=chunk.document_version_id,
        display_name=chunk.display_name,
        document_type=chunk.document_type,
        page_numbers=chunk.page_numbers,
        clinical_date=effective_clinical_date(chunk),
        document_created_at=getattr(chunk, "document_created_at", None),
        extraction_methods=chunk.extraction_methods,
        stopped_or_superseded=stopped_or_superseded,
    )


def _apply_precedence_policy(
    *,
    claims: Sequence[ConflictClaim],
    conflict_type: ConflictType,
    subject: str,
    precedence_mode: PrecedenceMode,
    structured_records: Sequence[StructuredRecordItem] = (),
) -> tuple[Literal["unresolved_preserve_both", "advisory_preference_preserve_both"], str]:
    """Resolve configurable precedence metadata while always preserving both conflicting sources."""
    if precedence_mode == "neutral_preserve_both":
        return (
            "unresolved_preserve_both",
            (
                f"Precedence cannot be assumed automatically for {subject}; "
                "all conflicting sources and dates are preserved for clinical reconciliation."
            ),
        )

    if precedence_mode == "structured_over_unstructured":
        has_structured_anchor = any(
            rec.record_type in ("encounter", "document_metadata") for rec in structured_records
        )
        rx_or_lab = [
            c for c in claims if c.document_type in ("prescription", "lab_report")
        ]
        if len(rx_or_lab) == 1 and has_structured_anchor:
            pref = rx_or_lab[0]
            return (
                "advisory_preference_preserve_both",
                (
                    f"Advisory preference ({precedence_mode}): structured/primary {pref.document_type} "
                    f"'{pref.display_name}' ({pref.clinical_date or 'undated'}) is highlighted, "
                    "but conflicting sources remain preserved."
                ),
            )
        return (
            "unresolved_preserve_both",
            (
                f"Both sources for {subject} carry comparable authority under {precedence_mode}; "
                "conflict cannot be safely resolved silently."
            ),
        )

    # newer_report_advisory: explicitly avoid assuming newest is always right if OCR/unverified/undated
    dated_claims = [c for c in claims if c.clinical_date]
    if len(dated_claims) == len(claims) and len({c.clinical_date for c in dated_claims}) > 1:
        newest = max(dated_claims, key=lambda c: c.clinical_date or "")
        is_ocr_newest = "ocr" in newest.extraction_methods
        if is_ocr_newest:
            return (
                "unresolved_preserve_both",
                (
                    f"Newer record '{newest.display_name}' ({newest.clinical_date}) used OCR extraction; "
                    "do not assume newer overrides prior record—preserving both sources."
                ),
            )
        return (
            "advisory_preference_preserve_both",
            (
                f"Advisory note ({precedence_mode}): '{newest.display_name}' has a later clinical date "
                f"({newest.clinical_date}), though newer documents are not assumed unconditionally correct; "
                "all conflicting values remain preserved."
            ),
        )

    return (
        "unresolved_preserve_both",
        (
            f"Dates are missing or identical for {conflict_type} on {subject}; "
            "precedence cannot be established and both sources remain preserved."
        ),
    )


def _format_claim_brief(c: ConflictClaim) -> str:
    pages = ",".join(str(p) for p in c.page_numbers) or "?"
    date_part = c.clinical_date or "undated"
    unit_part = f" {c.unit}" if c.unit else ""
    return f"{c.value}{unit_part} ({c.display_name}, p.{pages}, {date_part})"


def detect_bundle_conflicts(
    *,
    chunks: Sequence[RetrievedEvidenceChunk],
    structured_records: Sequence[StructuredRecordItem] = (),
    precedence_mode: PrecedenceMode = "neutral_preserve_both",
) -> tuple[DetectedConflict, ...]:
    """Deterministically detect medication, lab, assertion, and superseded-version conflicts."""
    if len(chunks) < 2:
        return ()

    conflicts: list[DetectedConflict] = []

    # 1. Medication dosage conflicts across distinct records
    med_claims_by_drug: dict[str, list[ConflictClaim]] = {}
    for ch in chunks:
        lowered = ch.text.lower()
        has_stop = bool(getattr(ch, "medication_end_date", None)) or "discontinued" in lowered or "stopped" in lowered
        for drug, val, unit in _MED_DOSE_RE.findall(ch.text):
            norm_drug = _normalize_subject(drug)
            med_claims_by_drug.setdefault(norm_drug, []).append(
                _claim_from_chunk(
                    chunk=ch,
                    value=val,
                    unit=unit.lower(),
                    stopped_or_superseded=has_stop,
                )
            )

    for drug, raw_claims in sorted(med_claims_by_drug.items()):
        deduped: list[ConflictClaim] = []
        seen_keys: set[tuple[UUID, str, str | None]] = set()
        for cl in raw_claims:
            key = (cl.document_id, cl.value, cl.unit)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(cl)
        distinct_doses = {(c.value, c.unit) for c in deduped if not c.stopped_or_superseded}
        # Only raise conflict when active/non-stopped records disagree OR active vs differing dose lacks clear stop date
        all_distinct_doses = {(c.value, c.unit) for c in deduped}
        if len(all_distinct_doses) >= 2 and (len(distinct_doses) >= 2 or all(c.clinical_date is None for c in deduped)):
            p_status, p_note = _apply_precedence_policy(
                claims=deduped,
                conflict_type="medication_dosage_conflict",
                subject=drug,
                precedence_mode=precedence_mode,
                structured_records=structured_records,
            )
            summary = f"Conflicting {drug} dosing: " + " vs ".join(
                _format_claim_brief(c) for c in deduped[:4]
            )
            conflicts.append(
                DetectedConflict(
                    conflict_type="medication_dosage_conflict",
                    subject=drug,
                    claims=tuple(deduped),
                    precedence_mode=precedence_mode,
                    precedence_status=p_status,
                    advisory_note=p_note,
                    summary=summary,
                )
            )

    # 2. Same-period or undated lab/vital value conflicts (do NOT flag genuine longitudinal changes across distinct dates!)
    lab_claims_by_name: dict[str, list[ConflictClaim]] = {}
    for ch in chunks:
        ch_date = effective_clinical_date(ch)
        for row in parse_clinical_tables(ch.text, date_context=ch_date):
            if not row.test_name or not row.value:
                continue
            num_m = re.search(r"\d+(?:\.\d+)?", row.value)
            if not num_m:
                continue
            norm_test = _normalize_subject(row.test_name)
            row_date = row.date_context if (row.date_context and re.match(r"^\d{4}-\d{2}-\d{2}$", row.date_context)) else ch_date
            claim = ConflictClaim(
                value=num_m.group(0),
                unit=row.unit or None,
                document_id=ch.document_id,
                document_version_id=ch.document_version_id,
                display_name=ch.display_name,
                document_type=ch.document_type,
                page_numbers=ch.page_numbers,
                clinical_date=row_date,
                document_created_at=getattr(ch, "document_created_at", None),
                extraction_methods=ch.extraction_methods,
                stopped_or_superseded=bool(_SUPERSEDED_RE.search(ch.text)),
            )
            lab_claims_by_name.setdefault(norm_test, []).append(claim)

        for analyte, val, unit in _INLINE_LAB_RE.findall(ch.text):
            norm_test = _normalize_subject(analyte)
            lab_claims_by_name.setdefault(norm_test, []).append(
                _claim_from_chunk(
                    chunk=ch,
                    value=val,
                    unit=unit or None,
                    stopped_or_superseded=bool(_SUPERSEDED_RE.search(ch.text)),
                )
            )

    for analyte, raw_claims in sorted(lab_claims_by_name.items()):
        by_doc: dict[tuple[UUID, str, str | None], ConflictClaim] = {}
        for cl in raw_claims:
            by_doc[(cl.document_id, cl.value, cl.clinical_date)] = cl
        unique_claims = list(by_doc.values())
        if len(unique_claims) < 2:
            continue

        # Check conflicts within the same clinical_date OR involving undated records OR superseded/corrected reports
        by_period: dict[str, list[ConflictClaim]] = {}
        for cl in unique_claims:
            period_key = cl.clinical_date or "undated"
            by_period.setdefault(period_key, []).append(cl)

        conflicting_subset: list[ConflictClaim] = []
        for _period, p_claims in by_period.items():
            if len({c.value for c in p_claims}) >= 2:
                conflicting_subset.extend(p_claims)

        is_superseded_pair = (
            any(c.stopped_or_superseded for c in unique_claims)
            and len({c.value for c in unique_claims}) >= 2
        )
        if not conflicting_subset and is_superseded_pair:
            conflicting_subset = unique_claims

        if conflicting_subset:
            c_type: ConflictType = (
                "superseded_report_conflict" if is_superseded_pair else "lab_value_conflict"
            )
            p_status, p_note = _apply_precedence_policy(
                claims=conflicting_subset,
                conflict_type=c_type,
                subject=analyte,
                precedence_mode=precedence_mode,
                structured_records=structured_records,
            )
            summary = f"Conflicting {analyte} measurements: " + " vs ".join(
                _format_claim_brief(c) for c in conflicting_subset[:4]
            )
            conflicts.append(
                DetectedConflict(
                    conflict_type=c_type,
                    subject=analyte,
                    claims=tuple(conflicting_subset),
                    precedence_mode=precedence_mode,
                    precedence_status=p_status,
                    advisory_note=p_note,
                    summary=summary,
                )
            )

    # 3. Positive vs negated clinical assertion conflicts on overlapping/undated records
    for subj, pos_pat, neg_pat in _NEGATION_FINDING_PATTERNS:
        pos_claims: list[ConflictClaim] = []
        neg_claims: list[ConflictClaim] = []
        for ch in chunks:
            if pos_pat.search(ch.text):
                pos_claims.append(_claim_from_chunk(chunk=ch, value="documented", unit=None))
            if neg_pat.search(ch.text):
                neg_claims.append(_claim_from_chunk(chunk=ch, value="absent/negated", unit=None))
        if pos_claims and neg_claims:
            # Only treat as conflict when dates overlap or any record is undated
            combined = [*pos_claims, *neg_claims]
            dates = {c.clinical_date for c in combined}
            if len(dates) == 1 or None in dates:
                p_status, p_note = _apply_precedence_policy(
                    claims=combined,
                    conflict_type="clinical_assertion_conflict",
                    subject=subj,
                    precedence_mode=precedence_mode,
                    structured_records=structured_records,
                )
                summary = f"Conflicting {subj} status: " + " vs ".join(
                    _format_claim_brief(c) for c in combined[:4]
                )
                conflicts.append(
                    DetectedConflict(
                        conflict_type="clinical_assertion_conflict",
                        subject=subj,
                        claims=tuple(combined),
                        precedence_mode=precedence_mode,
                        precedence_status=p_status,
                        advisory_note=p_note,
                        summary=summary,
                    )
                )

    return tuple(conflicts)


def filter_relevant_conflicts(
    *,
    conflicts: Sequence[DetectedConflict],
    question: str,
    answer: str = "",
) -> tuple[DetectedConflict, ...]:
    """Return conflicts relevant to the query/answer or explicit conflict inquiries."""
    if not conflicts:
        return ()
    q_low = question.lower()
    a_low = answer.lower()
    if any(kw in q_low for kw in ("conflict", "discrepanc", "contradict", "mismatch", "reconcile")):
        return tuple(conflicts)
    relevant: list[DetectedConflict] = []
    for c in conflicts:
        subj = c.subject.lower()
        subj_tokens = [t for t in subj.replace("_", " ").split() if len(t) >= 3]
        if any(tok in q_low or tok in a_low for tok in subj_tokens):
            relevant.append(c)
    return tuple(relevant)
