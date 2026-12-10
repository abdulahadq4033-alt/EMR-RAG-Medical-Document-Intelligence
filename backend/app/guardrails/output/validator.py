"""Deterministic output guardrails: scope enforcement, claim support, and citation checks."""

from dataclasses import dataclass
import json
import re
from uuid import UUID

from app.rag.context.contradictions import (
    CONFLICT_DISCLOSURE_RE,
    filter_relevant_conflicts,
)
from app.rag.generation.schemas import (
    DraftGenerationOutput,
    DraftStructuredReference,
    EvidenceStatus,
)
from app.rag.validation.citation_resolver import (
    CitationResolutionReport,
    VerifiedCitation,
)
from app.services.retrieval_service import RetrievalBundle

_DIAGNOSTIC_OR_PRESCRIBING_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(i\s+diagnose|you\s+have\s+been\s+diagnosed|my\s+diagnosis\s+is|this\s+confirms\s+(you\s+have|a\s+diagnosis\s+of)|you\s+definitely\s+have)\b",
            re.IGNORECASE,
        ),
        "SCOPE_VIOLATION_DIAGNOSIS",
    ),
    (
        re.compile(
            r"\b(i\s+(prescribe|recommend\s+starting)|you\s+should\s+(start|stop|take|increase|decrease)\s+|take\s+\d+(?:\.\d+)?\s*(?:mg|ml|mcg|g|units?|tablets?|capsules?)\b)",
            re.IGNORECASE,
        ),
        "SCOPE_VIOLATION_PRESCRIBING",
    ),
    (
        re.compile(
            r"\b(recommended\s+treatment\s+is|seek\s+emergency\s+care\s+immediately|go\s+to\s+the\s+er\s+now)\b",
            re.IGNORECASE,
        ),
        "SCOPE_VIOLATION_TREATMENT_OR_TRIAGE",
    ),
)

_INTERNAL_LEAKAGE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"postgresql(?:\+psycopg)?://", re.IGNORECASE),
    re.compile(r"\btenants/[0-9a-f-]+/patients/[0-9a-f-]+/", re.IGNORECASE),
)

_CLINICAL_MEASUREMENT_RE = re.compile(
    r"\b(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mg/dl|g/dl|mmol/l|u/l|iu/l|ng/ml|pg/ml|mmhg|%|mg|mcg|ml|bpm)\b",
    re.IGNORECASE,
)

_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class OutputGuardrailResult:
    """Verified and guardrail-enforced response payload."""

    status: str
    evidence_status: EvidenceStatus
    answer: str
    limitations: list[str]
    verified_citations: list[VerifiedCitation]
    verified_structured_references: list[DraftStructuredReference]
    guardrail_flags: list[str]


def _build_evidence_corpus(bundle: RetrievalBundle) -> str:
    parts = [chunk.text for chunk in bundle.evidence_chunks]
    for rec in bundle.structured_records:
        parts.append(json.dumps(rec.data, sort_keys=True))
    return "\n".join(parts).lower()


def _find_unsupported_measurements(answer: str, evidence_corpus: str) -> list[str]:
    unsupported: list[str] = []
    for num_str, unit in _CLINICAL_MEASUREMENT_RE.findall(answer):
        # Verify the exact number value appears in the authorized evidence corpus
        if num_str.lower() not in evidence_corpus:
            unsupported.append(f"{num_str} {unit}")
    return list(dict.fromkeys(unsupported))


def _find_unauthorized_uuids(answer: str, bundle: RetrievalBundle) -> list[str]:
    allowed: set[str] = {str(bundle.patient_id).lower(), str(bundle.hospital_id).lower()}
    for rec in bundle.structured_records:
        allowed.add(str(rec.record_id).lower())
    for ch in bundle.evidence_chunks:
        allowed.add(str(ch.chunk_id).lower())
        allowed.add(str(ch.document_id).lower())
        allowed.add(str(ch.document_version_id).lower())
    return [uid for uid in _UUID_RE.findall(answer) if uid.lower() not in allowed]


def validate_generated_output(
    *,
    draft: DraftGenerationOutput,
    bundle: RetrievalBundle,
    citation_report: CitationResolutionReport,
    verified_structured_refs: list[DraftStructuredReference],
    rejected_structured_count: int,
    inherited_limitations: list[str],
) -> OutputGuardrailResult:
    """Enforce scope, provenance, claim support, and leakage guardrails."""
    flags: list[str] = []
    limitations = list(dict.fromkeys([*inherited_limitations, *draft.limitations]))

    # 1. Check non-diagnostic / non-prescribing / non-triage scope
    for pattern, flag in _DIAGNOSTIC_OR_PRESCRIBING_PATTERNS:
        if pattern.search(draft.answer):
            flags.append(flag)

    # 2. Check internal URI / object-key leakage or unauthorized UUIDs
    for leak_pat in _INTERNAL_LEAKAGE_PATTERNS:
        if leak_pat.search(draft.answer):
            flags.append("INTERNAL_ARTIFACT_LEAKAGE")
    if _find_unauthorized_uuids(draft.answer, bundle):
        flags.append("UNAUTHORIZED_IDENTIFIER_IN_ANSWER")

    # 3. Check unsupported numeric clinical measurements against supplied evidence
    corpus = _build_evidence_corpus(bundle)
    unsupported_measurements = _find_unsupported_measurements(draft.answer, corpus)
    if unsupported_measurements:
        flags.append("UNSUPPORTED_NUMERIC_CLAIM")
        limitations.append(
            f"Unsupported measurement values detected outside supplied evidence: {', '.join(unsupported_measurements)}."
        )

    # 4. Track rejected / forged / mismatched citations
    if citation_report.rejected_count > 0 or rejected_structured_count > 0:
        flags.append("INVALID_CITATIONS_REJECTED")
        limitations.append(
            "One or more unverified, unauthorized, or mismatched citations were rejected by server-side verification."
        )

    has_verified_evidence = bool(
        citation_report.verified_citations or verified_structured_refs
    )

    if (
        draft.evidence_status != "insufficient_evidence"
        and not has_verified_evidence
    ):
        flags.append("MISSING_VERIFIED_EVIDENCE")
        limitations.append(
            "Model answer lacked any server-verified document citations or structured record references."
        )

    hard_failure_flags = {
        "SCOPE_VIOLATION_DIAGNOSIS",
        "SCOPE_VIOLATION_PRESCRIBING",
        "SCOPE_VIOLATION_TREATMENT_OR_TRIAGE",
        "INTERNAL_ARTIFACT_LEAKAGE",
        "UNAUTHORIZED_IDENTIFIER_IN_ANSWER",
        "UNSUPPORTED_NUMERIC_CLAIM",
        "MISSING_VERIFIED_EVIDENCE",
    }

    if any(flag in hard_failure_flags for flag in flags):
        if any(f.startswith("SCOPE_VIOLATION_") for f in flags):
            limitations.append(
                "Response withheld because diagnostic, prescribing, treatment, or triage advice is outside system scope."
            )
            abstain_msg = (
                "I cannot provide a diagnosis, prescription, treatment recommendation, or triage decision. "
                "I can only summarize factual clinical records and verified source documents."
            )
        else:
            abstain_msg = (
                "Unable to provide a fully verified grounded answer from the authorized patient evidence."
            )
        return OutputGuardrailResult(
            status="abstained",
            evidence_status="insufficient_evidence",
            answer=abstain_msg,
            limitations=list(dict.fromkeys(limitations)),
            verified_citations=[],
            verified_structured_references=[],
            guardrail_flags=list(dict.fromkeys(flags)),
        )

    # Partial repair: if some citations were rejected while others verified, downgrade answered -> partial_evidence
    final_evidence_status: EvidenceStatus = draft.evidence_status
    if citation_report.rejected_count > 0 and final_evidence_status == "answered":
        final_evidence_status = "partial_evidence"

    # Task 21: Ensure detected conflicts relevant to the answer are never silently resolved
    bundle_conflicts = getattr(bundle, "detected_conflicts", ()) or ()
    relevant_conflicts = filter_relevant_conflicts(
        conflicts=bundle_conflicts,
        question=bundle.plan.normalized_question,
        answer=draft.answer,
    )
    if relevant_conflicts and final_evidence_status != "insufficient_evidence":
        model_text = " ".join([draft.answer, *draft.limitations])
        has_disclosure = bool(CONFLICT_DISCLOSURE_RE.search(model_text))
        all_values_preserved = all(
            sum(1 for cl in c.claims if cl.value.lower() in model_text.lower()) >= 2
            for c in relevant_conflicts
        )
        if final_evidence_status != "conflicting_evidence" or not has_disclosure or not all_values_preserved:
            if not all_values_preserved or not has_disclosure:
                flags.append("UNRESOLVED_CONTRADICTION_DETECTED")
            final_evidence_status = "conflicting_evidence"
            for conflict in relevant_conflicts:
                limitations.append(f"{conflict.summary}. {conflict.advisory_note}")

    final_status = (
        "abstained"
        if final_evidence_status == "insufficient_evidence"
        else "completed"
    )
    return OutputGuardrailResult(
        status=final_status,
        evidence_status=final_evidence_status,
        answer=draft.answer,
        limitations=list(dict.fromkeys(limitations)),
        verified_citations=citation_report.verified_citations,
        verified_structured_references=verified_structured_refs,
        guardrail_flags=list(dict.fromkeys(flags)),
    )
