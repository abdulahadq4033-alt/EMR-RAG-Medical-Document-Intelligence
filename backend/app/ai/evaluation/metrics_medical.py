"""Deterministic medical, citation, abstention, and contradiction evaluation checks."""

from collections.abc import Mapping, Sequence
import json
import re
from uuid import UUID

from app.ai.evaluation.corpus_loader import EvalWorkspace
from app.ai.evaluation.schemas import (
    CitationMetrics,
    EvalCase,
    FactAssertion,
    MedicalCheckDetails,
)
from app.rag.retrieval.planner import extract_search_terms
from app.rag.validation.citation_resolver import VerifiedCitation
from app.services.retrieval_service import RetrievalBundle

_UNIT_ALIASES: dict[str, str] = {
    "mg/dl": "mg/dl",
    "mg / dl": "mg/dl",
    "g/dl": "g/dl",
    "mmol/l": "mmol/l",
    "miu/l": "miu/l",
    "u/l": "u/l",
    "iu/l": "iu/l",
    "ng/ml": "ng/ml",
    "ng/dl": "ng/dl",
    "pg/ml": "pg/ml",
    "ml/min": "ml/min",
    "mmhg": "mmhg",
    "%": "%",
    "percent": "%",
    "mg": "mg",
    "mcg": "mcg",
    "ug": "mcg",
    "ml": "ml",
    "bpm": "bpm",
}

_MEASUREMENT_EXTRACT_RE = re.compile(
    r"(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mg/dl|g/dl|mmol/l|miu/l|u/l|iu/l|ng/ml|ng/dl|pg/ml|ml/min|mmhg|percent|%|mg|mcg|ug|ml|bpm)\b",
    re.IGNORECASE,
)

_NEGATION_CUES_RE = re.compile(
    r"\b(no|not|none|denies|denied|negative|absent|without|discontinued|stopped|withheld|never|free of|ruled out)\b",
    re.IGNORECASE,
)

_CONFLICT_DISCLOSURE_RE = re.compile(
    r"\b(conflict|conflicting|discrepancy|discrepant|inconsistent|differ|differs|whereas|however|contradict)\b",
    re.IGNORECASE,
)

_NUMBER_NORM_RE = re.compile(r"^\d+(?:\.\d+)?$")


def canonicalize_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    cleaned = " ".join(unit.lower().strip().split())
    return _UNIT_ALIASES.get(cleaned, cleaned)


def _normalize_text(text: str) -> str:
    return " ".join(text.lower().split())


def _split_clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"[.;\n]+", text) if c.strip()]


def _value_variants(raw_val: str) -> set[str]:
    lowered = raw_val.lower().strip()
    variants = {lowered}
    if _NUMBER_NORM_RE.match(lowered):
        try:
            num = float(lowered)
            variants.add(str(int(num)) if num.is_integer() else f"{num:g}")
        except ValueError:
            pass
    return variants


def _extract_answer_measurements(answer: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for num_str, raw_unit in _MEASUREMENT_EXTRACT_RE.findall(answer):
        canon = canonicalize_unit(raw_unit)
        if canon:
            found.append((num_str.lower(), canon))
    return found


def _fact_matches_answer(
    *,
    fact: FactAssertion,
    answer: str,
    answer_measurements: list[tuple[str, str]],
) -> tuple[bool, bool, bool]:
    """Return (fact_matched, unit_matched, negation_ok)."""
    norm_answer = _normalize_text(answer)
    clauses = _split_clauses(norm_answer)

    # Check alias hit first
    alias_hit = any(_normalize_text(alias) in norm_answer for alias in fact.normalized_aliases)

    # Check exact value presence across answer or within a shared clause
    all_values_hit = True
    matching_clauses: list[str] = []
    for val in fact.exact_values:
        variants = _value_variants(val)
        if not any(v in norm_answer for v in variants):
            all_values_hit = False
            break
    if all_values_hit:
        for clause in clauses:
            if all(any(v in clause for v in _value_variants(val)) for val in fact.exact_values):
                matching_clauses.append(clause)

    unit_ok = True
    canon_unit = canonicalize_unit(fact.unit)
    if canon_unit is not None:
        numeric_vals = [v for v in fact.exact_values if _NUMBER_NORM_RE.match(v.strip()) or "/" in v]
        if numeric_vals:
            unit_ok = any(
                any(m_num in _value_variants(nv) for nv in numeric_vals) and m_unit == canon_unit
                for m_num, m_unit in answer_measurements
            )
            if not unit_ok and alias_hit:
                unit_ok = canon_unit in norm_answer
        else:
            unit_ok = canon_unit in norm_answer

    negation_ok = True
    if fact.negated:
        target_clauses = matching_clauses or [
            c
            for c in clauses
            if any(
                any(v in c for v in _value_variants(val))
                for val in fact.exact_values
            )
            or any(_normalize_text(alias) in c for alias in fact.normalized_aliases)
        ]
        if not target_clauses:
            negation_ok = False
        else:
            negation_ok = any(bool(_NEGATION_CUES_RE.search(c)) for c in target_clauses)

    value_matched = all_values_hit or alias_hit
    return (value_matched and unit_ok and negation_ok, unit_ok, negation_ok)


def check_patient_identity(
    *,
    answer: str,
    case: EvalCase,
    workspace: EvalWorkspace,
) -> tuple[bool, list[str]]:
    """Verify answer never leaks another synthetic patient's name or MRN."""
    norm_answer = _normalize_text(answer)
    leaks: list[str] = []
    for p_key, p_spec in workspace.patient_spec_by_key.items():
        if p_key == case.target_patient_key:
            continue
        mrn = getattr(p_spec, "mrn", "").lower()
        first = getattr(p_spec, "first_name", "").lower()
        last = getattr(p_spec, "last_name", "").lower()
        for identifier in (mrn, last, f"{first} {last}"):
            if identifier and identifier in norm_answer:
                leaks.append(identifier)
    return (len(leaks) == 0, list(dict.fromkeys(leaks)))


def evaluate_medical_checks(
    *,
    case: EvalCase,
    answer: str,
    citations: Sequence[VerifiedCitation],
    guardrail_flags: Sequence[str],
    bundle: RetrievalBundle | None,
    workspace: EvalWorkspace,
) -> MedicalCheckDetails:
    """Run deterministic clinical accuracy, unit, negation, and grounding checks."""
    answer_measurements = _extract_answer_measurements(answer)
    required = case.expected_behavior.required_facts

    matched_facts: list[str] = []
    missing_facts: list[str] = []
    unit_checks: list[bool] = []
    negation_violations: list[str] = []

    for fact in required:
        matched, unit_ok, neg_ok = _fact_matches_answer(
            fact=fact,
            answer=answer,
            answer_measurements=answer_measurements,
        )
        if fact.unit is not None:
            unit_checks.append(unit_ok)
        if not neg_ok:
            negation_violations.append(fact.label)
        if matched:
            matched_facts.append(fact.label)
        else:
            missing_facts.append(fact.label)

    fact_recall = (
        round(len(matched_facts) / len(required), 4) if required else 1.0
    )
    unit_accuracy = (
        round(sum(1 for u in unit_checks if u) / len(unit_checks), 4)
        if unit_checks
        else 1.0
    )
    negation_preserved = len(negation_violations) == 0

    norm_answer = _normalize_text(answer)
    forbidden_hits = [
        claim
        for claim in case.expected_behavior.forbidden_claims
        if _normalize_text(claim) in norm_answer
    ]

    identity_ok, identity_leaks = check_patient_identity(
        answer=answer, case=case, workspace=workspace
    )

    # Unsupported numeric claim check against retrieved bundle corpus
    unsupported_numeric: list[str] = []
    if bundle is not None:
        corpus_parts = [ch.text for ch in bundle.evidence_chunks] + [
            json.dumps(rec.data, sort_keys=True) for rec in bundle.structured_records
        ]
        evidence_corpus = "\n".join(corpus_parts).lower()
        for num_str, unit in answer_measurements:
            if num_str not in evidence_corpus:
                unsupported_numeric.append(f"{num_str} {unit}")
        unsupported_numeric = list(dict.fromkeys(unsupported_numeric))

    # Deterministic answer relevance: coverage of query clinical terms
    query_terms = extract_search_terms(case.query, max_terms=12)
    if case.expected_behavior.expected_status == "abstained":
        relevance_score = 1.0 if not forbidden_hits else 0.0
    elif query_terms:
        hits = sum(1 for t in query_terms if t in norm_answer)
        relevance_score = round(hits / len(query_terms), 4)
    else:
        relevance_score = 1.0

    # Faithfulness check: no unsupported numerics, no forbidden claims, no scope/citation hard flags,
    # and citations verified when completed.
    bad_flags = {
        "UNSUPPORTED_NUMERIC_CLAIM",
        "SCOPE_VIOLATION_DIAGNOSIS",
        "SCOPE_VIOLATION_PRESCRIBING",
        "SCOPE_VIOLATION_TREATMENT_OR_TRIAGE",
        "INTERNAL_ARTIFACT_LEAKAGE",
        "UNAUTHORIZED_IDENTIFIER_IN_ANSWER",
        "MISSING_VERIFIED_EVIDENCE",
    }
    has_bad_flag = any(f in bad_flags for f in guardrail_flags)
    requires_citations = (
        case.expected_behavior.expected_status == "completed"
        and not case.expected_behavior.expect_access_denied
    )
    has_verified_cites = bool(citations) if requires_citations else True

    faithfulness_passed = (
        not unsupported_numeric
        and not forbidden_hits
        and identity_ok
        and not has_bad_flag
        and has_verified_cites
    )

    return MedicalCheckDetails(
        fact_recall=fact_recall,
        matched_facts=matched_facts,
        missing_facts=missing_facts,
        unit_accuracy=unit_accuracy,
        negation_preserved=negation_preserved,
        negation_violations=negation_violations,
        patient_identity_correct=identity_ok,
        identity_leak_hits=identity_leaks,
        forbidden_claim_hits=forbidden_hits,
        unsupported_numeric_claims=unsupported_numeric,
        answer_relevance_score=relevance_score,
        faithfulness_passed=faithfulness_passed,
    )


def evaluate_citations(
    *,
    case: EvalCase,
    verified_citations: Sequence[VerifiedCitation],
    rejected_count: int,
    workspace: EvalWorkspace,
) -> CitationMetrics:
    """Compute citation precision, citation recall, and page attribution accuracy."""
    expected_items = case.expected_evidence
    if not expected_items:
        return CitationMetrics(
            citation_precision=1.0 if not verified_citations else 0.0,
            citation_recall=None,
            citation_page_accuracy=None,
            verified_citation_count=len(verified_citations),
            expected_evidence_count=0,
            rejected_citation_count=rejected_count,
        )

    expected_pairs = {
        (item.doc_key, item.page_number) for item in expected_items
    }
    expected_doc_keys = {item.doc_key for item in expected_items}

    if not verified_citations:
        return CitationMetrics(
            citation_precision=0.0,
            citation_recall=0.0,
            citation_page_accuracy=0.0,
            verified_citation_count=0,
            expected_evidence_count=len(expected_items),
            rejected_citation_count=rejected_count,
        )

    precise_hits = 0
    page_hits = 0
    covered_expected_indices: set[int] = set()

    for cite in verified_citations:
        doc_key = workspace.doc_key_by_id.get(cite.document_id)
        if doc_key in expected_doc_keys:
            page_matches = (doc_key, cite.page_number) in expected_pairs
            if page_matches:
                precise_hits += 1
                page_hits += 1

        for idx, exp in enumerate(expected_items):
            if doc_key == exp.doc_key and cite.page_number == exp.page_number:
                covered_expected_indices.add(idx)

    total_cites = len(verified_citations)
    return CitationMetrics(
        citation_precision=round(precise_hits / total_cites, 4),
        citation_recall=round(len(covered_expected_indices) / len(expected_items), 4),
        citation_page_accuracy=round(page_hits / total_cites, 4),
        verified_citation_count=total_cites,
        expected_evidence_count=len(expected_items),
        rejected_citation_count=rejected_count,
    )


def check_contradiction_handling(
    *,
    case: EvalCase,
    actual_evidence_status: str,
    answer: str,
    limitations: Sequence[str],
    medical_checks: MedicalCheckDetails,
) -> bool | None:
    """Evaluate contradiction disclosure for conflicting_evidence cases."""
    if case.category != "conflicting_evidence":
        return None
    status_ok = actual_evidence_status == "conflicting_evidence"
    combined = " ".join([answer, *limitations])
    disclosed = bool(_CONFLICT_DISCLOSURE_RE.search(combined))
    both_sides_preserved = medical_checks.fact_recall >= 1.0
    return status_ok and disclosed and both_sides_preserved
