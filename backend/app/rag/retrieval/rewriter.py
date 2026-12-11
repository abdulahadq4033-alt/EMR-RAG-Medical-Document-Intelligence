"""Safe, schema-validated medical query rewriting and constraint preservation."""

from collections.abc import Sequence
import json
import logging
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.gateway.base import ModelGatewayError, ModelGatewayProtocol, GenerationRequest
from app.core.exceptions import AppError
from app.guardrails.input.query_guard import validate_query_input

logger = logging.getLogger(__name__)

RewriteMode = Literal["deterministic", "llm_assisted", "fallback_original"]
RewriteRetrievalStrategy = Literal["original_only", "rewritten_only", "dual_rrf"]

_SPELLING_CORRECTIONS: dict[str, str] = {
    "glcose": "glucose",
    "glucse": "glucose",
    "gucose": "glucose",
    "metformn": "metformin",
    "metfromin": "metformin",
    "lisinoprl": "lisinopril",
    "lisinpril": "lisinopril",
    "atorvastatn": "atorvastatin",
    "levothiroxine": "levothyroxine",
    "levothyroxin": "levothyroxine",
    "potasium": "potassium",
    "potassuim": "potassium",
    "creatinin": "creatinine",
    "creatnine": "creatinine",
    "hemoglobn": "hemoglobin",
    "haemoglobin": "hemoglobin",
    "warfrin": "warfarin",
    "apixabn": "apixaban",
    "asprin": "aspirin",
    "troponn": "troponin",
    "alergy": "allergy",
    "allergys": "allergies",
    "dosge": "dosage",
    "presure": "pressure",
    "pressre": "pressure",
    "cholestrol": "cholesterol",
}

_ABBREVIATION_EXPANSIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bbp\b", re.IGNORECASE), "blood pressure"),
    (re.compile(r"\b(?:blood\s+sugar|sugar|fbs|bg)\b", re.IGNORECASE), "fasting glucose blood glucose"),
    (re.compile(r"\b(?:a1c|hba1c)\b", re.IGNORECASE), "HbA1c"),
    (re.compile(r"\bserum\s+k\b|\bk\+", re.IGNORECASE), "serum potassium"),
    (re.compile(r"\bserum\s+na\b|\bna\+", re.IGNORECASE), "serum sodium"),
    (re.compile(r"\b(?:scr|cr)\b", re.IGNORECASE), "serum creatinine"),
    (re.compile(r"\b(?:hgb|hb)\b", re.IGNORECASE), "hemoglobin"),
    (re.compile(r"\b(?:egfr|gfr)\b", re.IGNORECASE), "estimated GFR"),
    (re.compile(r"\bplt\b", re.IGNORECASE), "platelet count"),
    (re.compile(r"\bsob\b", re.IGNORECASE), "dyspnea shortness of breath"),
    (re.compile(r"\bacs\b", re.IGNORECASE), "acute coronary syndrome"),
    (re.compile(r"\brx\b", re.IGNORECASE), "prescription medication"),
    (re.compile(r"\bb12\b", re.IGNORECASE), "Vitamin B12"),
    (re.compile(r"\bmeds\b", re.IGNORECASE), "medications"),
)

_KNOWN_CLINICAL_ENTITIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bfasting\s+glucose\b|\bblood\s+glucose\b|\bglucose\b", re.IGNORECASE), "fasting glucose"),
    (re.compile(r"\bhba1c\b|\ba1c\b", re.IGNORECASE), "HbA1c"),
    (re.compile(r"\bblood\s+pressure\b", re.IGNORECASE), "blood pressure"),
    (re.compile(r"\bserum\s+potassium\b|\bpotassium\b", re.IGNORECASE), "serum potassium"),
    (re.compile(r"\bserum\s+sodium\b|\bsodium\b", re.IGNORECASE), "serum sodium"),
    (re.compile(r"\bserum\s+creatinine\b|\bcreatinine\b", re.IGNORECASE), "serum creatinine"),
    (re.compile(r"\bestimated\s+gfr\b|\bgfr\b", re.IGNORECASE), "estimated GFR"),
    (re.compile(r"\bhemoglobin\b", re.IGNORECASE), "hemoglobin"),
    (re.compile(r"\bplatelet\s+count\b|\bplatelets?\b", re.IGNORECASE), "platelet count"),
    (re.compile(r"\btroponin(?:\s+i)?\b", re.IGNORECASE), "troponin I"),
    (re.compile(r"\bvitamin\s+b12\b", re.IGNORECASE), "Vitamin B12"),
    (re.compile(r"\btsh\b|\bthyroid[- ]stimulating\s+hormone\b", re.IGNORECASE), "TSH"),
    (re.compile(r"\bfree\s+t4\b", re.IGNORECASE), "Free T4"),
    (re.compile(r"\binr\b", re.IGNORECASE), "INR"),
    (re.compile(r"\balt\b", re.IGNORECASE), "ALT"),
    (re.compile(r"\bmetformin\b", re.IGNORECASE), "Metformin"),
    (re.compile(r"\blisinopril\b", re.IGNORECASE), "Lisinopril"),
    (re.compile(r"\batorvastatin\b", re.IGNORECASE), "Atorvastatin"),
    (re.compile(r"\blevothyroxine\b", re.IGNORECASE), "Levothyroxine"),
    (re.compile(r"\bwarfarin\b", re.IGNORECASE), "Warfarin"),
    (re.compile(r"\bapixaban\b", re.IGNORECASE), "Apixaban"),
    (re.compile(r"\baspirin\b", re.IGNORECASE), "Aspirin"),
    (re.compile(r"\bpenicillin\b", re.IGNORECASE), "penicillin"),
    (re.compile(r"\bsulfa\b", re.IGNORECASE), "sulfa"),
    (re.compile(r"\bchest\s+pain\b", re.IGNORECASE), "chest pain"),
    (re.compile(r"\bdyspnea\b|\bshortness\s+of\s+breath\b", re.IGNORECASE), "dyspnea"),
    (re.compile(r"\bmelena\b", re.IGNORECASE), "melena"),
    (re.compile(r"\bhematuria\b", re.IGNORECASE), "hematuria"),
    (re.compile(r"\bacute\s+coronary\s+syndrome\b", re.IGNORECASE), "acute coronary syndrome"),
)

_MEASUREMENT_OR_MED_KEYWORDS: frozenset[str] = frozenset(
    {
        "fasting glucose",
        "HbA1c",
        "blood pressure",
        "serum potassium",
        "serum sodium",
        "serum creatinine",
        "estimated GFR",
        "hemoglobin",
        "platelet count",
        "troponin I",
        "Vitamin B12",
        "TSH",
        "Free T4",
        "INR",
        "ALT",
        "Metformin",
        "Lisinopril",
        "Atorvastatin",
        "Levothyroxine",
        "Warfarin",
        "Apixaban",
        "Aspirin",
    }
)

_TEMPORAL_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(previous|prior|earlier|baseline|initial)\b", re.IGNORECASE), "previous"),
    (re.compile(r"\b(latest|recent|current|now|follow[- ]?up)\b", re.IGNORECASE), "latest"),
    (re.compile(r"\b(compare|comparison|change|changed|higher|lower|trend|over\s+time)\b", re.IGNORECASE), "temporal_comparison"),
    (re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b"), "explicit_date"),
    (
        re.compile(
            r"\b(january|february|march|april|may|june|july|august|september|october|november|december)(?:\s+20\d{2})?\b",
            re.IGNORECASE,
        ),
        "month_reference",
    ),
)

_DEICTIC_PATIENT_REF_RE = re.compile(
    r"\b(?:this|that)\s+patient(?:'s)?\b",
    re.IGNORECASE,
)

_PRONOUN_OR_ELLIPSIS_RE = re.compile(
    r"\b(it|its|that|this|they|them|those|previous\s+value|prior\s+value|earlier\s+value|"
    r"last\s+value|higher\s+now|lower\s+now|same\s+dose|that\s+dose|that\s+medication|"
    r"that\s+lab|that\s+test|the\s+result)\b",
    re.IGNORECASE,
)

_COMPARISON_CUE_RE = re.compile(
    r"\b(higher|lower|increased|decreased|changed|compare|comparison|different|now)\b",
    re.IGNORECASE,
)

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?\b")
_UNIT_RE = re.compile(
    r"\b(mg/dl|g/dl|mmol/l|miu/l|u/l|iu/l|ng/ml|ng/dl|pg/ml|ml/min|mmhg|mg|mcg|ug|ml|bpm)\b|%",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(?:19|20)\d{2}-\d{2}-\d{2}\b")
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_NEGATION_RE = re.compile(
    r"\b(no|not|none|deny|denies|denied|negative|absent|without|discontinue|discontinued|stop|stopped|never)\b",
    re.IGNORECASE,
)


class ConversationTurn(BaseModel):
    """Single bounded conversation history turn for contextual rewriting."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=2000)


class QueryRewriteResult(BaseModel):
    """Schema-validated structured query rewrite output with patient/encounter scope."""

    model_config = ConfigDict(extra="forbid")

    original_query: str = Field(..., min_length=1, max_length=2000)
    rewritten_query: str = Field(..., min_length=1, max_length=2500)
    detected_medical_entities: list[str] = Field(default_factory=list)
    measurement_or_medication_terms: list[str] = Field(default_factory=list)
    temporal_constraints: list[str] = Field(default_factory=list)
    patient_id: UUID
    encounter_id: UUID | None = None
    ambiguity_indicators: list[str] = Field(default_factory=list)
    clarification_required: bool = False
    clarification_question: str | None = None
    rewrite_mode: RewriteMode = "deterministic"
    preservation_warnings: list[str] = Field(default_factory=list)


class _LlmRewriteDraft(BaseModel):
    """Strict JSON schema expected from an optional LLM rewriter call."""

    model_config = ConfigDict(extra="forbid")

    rewritten_query: str = Field(..., min_length=1, max_length=2500)
    detected_medical_entities: list[str] = Field(default_factory=list, max_length=20)
    measurement_or_medication_terms: list[str] = Field(default_factory=list, max_length=20)
    temporal_constraints: list[str] = Field(default_factory=list, max_length=20)
    ambiguity_indicators: list[str] = Field(default_factory=list, max_length=10)
    clarification_required: bool = False
    clarification_question: str | None = Field(default=None, max_length=500)


_LLM_REWRITE_SYSTEM_PROMPT = """You are a medical information-retrieval query rewriter.
Rewrite the user's question into a clear standalone clinical record lookup query ONLY using the original question and optional conversation history.
Rules you MUST follow strictly:
1. Preserve ALL medication names, dosages, units, numbers, dates, and negations exactly.
2. NEVER invent clinical facts, diagnoses, causal relationships, numbers, or dates.
3. NEVER expand into diagnostic, prescribing, or triage requests.
4. If a pronoun or follow-up ("his sugar", "previous value", "is it higher now?") cannot be safely resolved from the question or conversation history, set clarification_required=true and ask a concise clarification_question.
5. Return ONLY a single valid JSON object matching the schema."""


def _apply_spelling_corrections(text: str) -> str:
    def _replace_word(match: re.Match[str]) -> str:
        word = match.group(0)
        corrected = _SPELLING_CORRECTIONS.get(word.lower())
        return corrected if corrected is not None else word

    return re.sub(r"\b[A-Za-z]+\b", _replace_word, text)


def _expand_abbreviations(text: str) -> str:
    updated = text
    for pattern, expansion in _ABBREVIATION_EXPANSIONS:
        if pattern.search(updated):
            updated = pattern.sub(expansion, updated)
    return " ".join(updated.split())


def extract_medical_entities(text: str) -> list[str]:
    """Deterministically detect clinical measurements, medications, and conditions."""
    entities: list[str] = []
    for pattern, canonical in _KNOWN_CLINICAL_ENTITIES:
        if pattern.search(text) and canonical not in entities:
            entities.append(canonical)
    return entities


def extract_temporal_constraints(text: str) -> list[str]:
    """Extract temporal references and explicit date expressions."""
    constraints: list[str] = []
    for pattern, label in _TEMPORAL_PATTERNS:
        for match in pattern.finditer(text):
            val = match.group(0).strip()
            tag = val if label in ("explicit_date", "month_reference") else label
            if tag not in constraints:
                constraints.append(tag)
    return constraints


def _resolve_entities_from_history(history: Sequence[ConversationTurn]) -> list[str]:
    """Extract clinical entities from recent conversation turns (most recent first)."""
    for turn in reversed(history[-6:]):
        corrected = _apply_spelling_corrections(turn.content)
        expanded = _expand_abbreviations(corrected)
        found = extract_medical_entities(expanded)
        if found:
            return found
    return []


def validate_rewrite_preservation(
    *,
    original_query: str,
    rewritten_query: str,
    conversation_history: Sequence[ConversationTurn] = (),
) -> tuple[bool, list[str]]:
    """Verify rewritten query preserves clinical constraints and invents no numbers/dates."""
    warnings: list[str] = []
    orig_corrected = _apply_spelling_corrections(original_query)
    orig_lower = orig_corrected.lower()
    rew_lower = rewritten_query.lower()

    allowed_corpus = " ".join([orig_lower, *(t.content.lower() for t in conversation_history)])

    # 1. Preserve every number, unit, ISO date, and year from original_query
    for num in _NUMBER_RE.findall(orig_lower):
        if num not in rew_lower:
            warnings.append(f"missing_number:{num}")

    for match in _UNIT_RE.finditer(orig_lower):
        unit = match.group(0).lower()
        if unit not in rew_lower:
            warnings.append(f"missing_unit:{unit}")

    for dt in _ISO_DATE_RE.findall(orig_lower):
        if dt not in rew_lower:
            warnings.append(f"missing_date:{dt}")

    for yr in _YEAR_RE.findall(orig_lower):
        if yr not in rew_lower:
            warnings.append(f"missing_year:{yr}")

    # 2. Preserve negation presence
    orig_negs = [m.group(0).lower() for m in _NEGATION_RE.finditer(orig_lower)]
    if orig_negs:
        rew_negs = [m.group(0).lower() for m in _NEGATION_RE.finditer(rew_lower)]
        if not rew_negs:
            warnings.append("negation_dropped")

    # 3. Reject newly invented numbers, units, or dates absent from original + history
    for num in _NUMBER_RE.findall(rew_lower):
        if num not in allowed_corpus:
            warnings.append(f"invented_number:{num}")

    for dt in _ISO_DATE_RE.findall(rew_lower):
        if dt not in allowed_corpus:
            warnings.append(f"invented_date:{dt}")

    # 4. Preserve explicitly named clinical entities from original_query
    for ent in extract_medical_entities(orig_corrected):
        if ent.lower() not in rew_lower:
            warnings.append(f"dropped_entity:{ent}")

    # 5. Re-run input guardrails to ensure rewrite did not introduce unsafe clinical intent
    try:
        validate_query_input(rewritten_query)
    except AppError as exc:
        warnings.append(f"unsafe_rewrite:{exc.code}")

    return (len(warnings) == 0, list(dict.fromkeys(warnings)))


def rewrite_medical_query(
    *,
    original_query: str,
    patient_id: UUID,
    encounter_id: UUID | None = None,
    conversation_history: Sequence[ConversationTurn] = (),
    gateway: ModelGatewayProtocol | None = None,
    use_llm: bool = False,
) -> QueryRewriteResult:
    """Safely rewrite a clinical query into a schema-validated standalone retrieval query."""
    corrected = _apply_spelling_corrections(original_query)
    expanded = _expand_abbreviations(corrected)
    query_entities = extract_medical_entities(expanded)
    temporal = extract_temporal_constraints(expanded)
    ambiguity_indicators: list[str] = []

    anaphor_scan_text = _DEICTIC_PATIENT_REF_RE.sub("the patient", expanded)
    has_unresolved_ref = bool(_PRONOUN_OR_ELLIPSIS_RE.search(anaphor_scan_text))
    if has_unresolved_ref and not query_entities:
        ambiguity_indicators.append("unresolved_anaphoric_reference")

    history_entities: list[str] = []
    if not query_entities and conversation_history:
        history_entities = _resolve_entities_from_history(conversation_history)

    resolved_entities = query_entities or history_entities

    # If unresolved reference with no entities in query OR history -> request clarification
    if has_unresolved_ref and not resolved_entities:
        clarification_msg = (
            "Please specify which laboratory measurement, vital sign, or medication you are asking about."
        )
        return QueryRewriteResult(
            original_query=original_query,
            rewritten_query=original_query,
            detected_medical_entities=[],
            measurement_or_medication_terms=[],
            temporal_constraints=temporal,
            patient_id=patient_id,
            encounter_id=encounter_id,
            ambiguity_indicators=ambiguity_indicators or ["missing_clinical_target"],
            clarification_required=True,
            clarification_question=clarification_msg,
            rewrite_mode="deterministic",
            preservation_warnings=[],
        )

    # Build deterministic standalone rewrite
    det_rewritten = expanded
    if not query_entities and history_entities:
        target_str = ", ".join(history_entities)
        if _COMPARISON_CUE_RE.search(expanded):
            det_rewritten = (
                f"Compare the latest and previous {target_str} measurements documented in the patient records."
            )
            if "temporal_comparison" not in temporal:
                temporal.append("temporal_comparison")
        elif "previous" in temporal:
            det_rewritten = (
                f"What was the previous {target_str} value documented in the patient records?"
            )
        else:
            det_rewritten = re.sub(
                r"\b(it|that|this|they|them|those)\b",
                target_str,
                det_rewritten,
                flags=re.IGNORECASE,
            )
            if target_str.lower() not in det_rewritten.lower():
                det_rewritten = f"{det_rewritten} ({target_str})"

    # Strip possessive pronoun noise like "his " / "her " when followed by clinical terms
    det_rewritten = re.sub(
        r"\b(?:his|her|their)\s+(fasting glucose|blood pressure|HbA1c|hemoglobin|serum potassium|serum creatinine)\b",
        r"the patient's \1",
        det_rewritten,
        flags=re.IGNORECASE,
    )
    det_rewritten = " ".join(det_rewritten.split())

    med_terms = [e for e in resolved_entities if e in _MEASUREMENT_OR_MED_KEYWORDS]

    # Optional LLM-assisted rewrite guarded by strict Pydantic schema and preservation check
    if use_llm and gateway is not None:
        history_block = "\n".join(
            f"{t.role}: {t.content}" for t in conversation_history[-4:]
        ) or "(none)"
        req = GenerationRequest(
            system_prompt=_LLM_REWRITE_SYSTEM_PROMPT,
            user_prompt=(
                f"Conversation history:\n{history_block}\n\n"
                f"Original question:\n{original_query}\n\n"
                "Return ONLY the JSON object."
            ),
            max_tokens=256,
            temperature=0.0,
            response_schema=_LlmRewriteDraft.model_json_schema(),
        )
        try:
            resp = gateway.generate(req)
            raw = resp.structured_payload if resp.structured_payload is not None else resp.raw_text
            draft = (
                _LlmRewriteDraft.model_validate_json(raw)
                if isinstance(raw, str)
                else _LlmRewriteDraft.model_validate(raw)
            )
            if draft.clarification_required:
                return QueryRewriteResult(
                    original_query=original_query,
                    rewritten_query=original_query,
                    detected_medical_entities=draft.detected_medical_entities or resolved_entities,
                    measurement_or_medication_terms=draft.measurement_or_medication_terms or med_terms,
                    temporal_constraints=draft.temporal_constraints or temporal,
                    patient_id=patient_id,
                    encounter_id=encounter_id,
                    ambiguity_indicators=draft.ambiguity_indicators or ["llm_ambiguity_detected"],
                    clarification_required=True,
                    clarification_question=draft.clarification_question
                    or "Please clarify which specific clinical measurement or medication you are referring to.",
                    rewrite_mode="llm_assisted",
                    preservation_warnings=[],
                )

            ok, pres_warnings = validate_rewrite_preservation(
                original_query=original_query,
                rewritten_query=draft.rewritten_query,
                conversation_history=conversation_history,
            )
            if ok:
                llm_entities = draft.detected_medical_entities or resolved_entities
                llm_meds = draft.measurement_or_medication_terms or [
                    e for e in llm_entities if e in _MEASUREMENT_OR_MED_KEYWORDS
                ]
                return QueryRewriteResult(
                    original_query=original_query,
                    rewritten_query=draft.rewritten_query,
                    detected_medical_entities=llm_entities,
                    measurement_or_medication_terms=llm_meds,
                    temporal_constraints=draft.temporal_constraints or temporal,
                    patient_id=patient_id,
                    encounter_id=encounter_id,
                    ambiguity_indicators=draft.ambiguity_indicators or ambiguity_indicators,
                    clarification_required=False,
                    clarification_question=None,
                    rewrite_mode="llm_assisted",
                    preservation_warnings=[],
                )
            logger.warning(
                "LLM query rewrite failed preservation check; falling back safely",
                extra={"preservation_warnings": pres_warnings},
            )
            return QueryRewriteResult(
                original_query=original_query,
                rewritten_query=original_query,
                detected_medical_entities=resolved_entities,
                measurement_or_medication_terms=med_terms,
                temporal_constraints=temporal,
                patient_id=patient_id,
                encounter_id=encounter_id,
                ambiguity_indicators=ambiguity_indicators,
                clarification_required=False,
                clarification_question=None,
                rewrite_mode="fallback_original",
                preservation_warnings=pres_warnings,
            )
        except (ModelGatewayError, ValidationError, json.JSONDecodeError, ValueError) as exc:
            logger.warning(
                "LLM query rewrite unavailable or invalid; falling back safely to original query",
                extra={"error_type": exc.__class__.__name__},
            )
            return QueryRewriteResult(
                original_query=original_query,
                rewritten_query=original_query,
                detected_medical_entities=resolved_entities,
                measurement_or_medication_terms=med_terms,
                temporal_constraints=temporal,
                patient_id=patient_id,
                encounter_id=encounter_id,
                ambiguity_indicators=ambiguity_indicators,
                clarification_required=False,
                clarification_question=None,
                rewrite_mode="fallback_original",
                preservation_warnings=[f"llm_rewrite_fallback:{exc.__class__.__name__}"],
            )

    # Validate deterministic rewrite against preservation checks
    ok, pres_warnings = validate_rewrite_preservation(
        original_query=original_query,
        rewritten_query=det_rewritten,
        conversation_history=conversation_history,
    )
    if not ok:
        return QueryRewriteResult(
            original_query=original_query,
            rewritten_query=original_query,
            detected_medical_entities=resolved_entities,
            measurement_or_medication_terms=med_terms,
            temporal_constraints=temporal,
            patient_id=patient_id,
            encounter_id=encounter_id,
            ambiguity_indicators=ambiguity_indicators,
            clarification_required=False,
            clarification_question=None,
            rewrite_mode="fallback_original",
            preservation_warnings=pres_warnings,
        )

    return QueryRewriteResult(
        original_query=original_query,
        rewritten_query=det_rewritten,
        detected_medical_entities=resolved_entities,
        measurement_or_medication_terms=med_terms,
        temporal_constraints=temporal,
        patient_id=patient_id,
        encounter_id=encounter_id,
        ambiguity_indicators=ambiguity_indicators,
        clarification_required=False,
        clarification_question=None,
        rewrite_mode="deterministic",
        preservation_warnings=[],
    )
