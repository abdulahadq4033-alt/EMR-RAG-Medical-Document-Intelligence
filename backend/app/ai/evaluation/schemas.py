"""Pydantic schemas for synthetic RAG evaluation datasets, metrics, and reports."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.rag.generation.schemas import EvidenceStatus
from app.rag.retrieval.rewriter import ConversationTurn

EvalCategory = Literal[
    "direct_factual",
    "multi_evidence",
    "meds_labs_units",
    "temporal_trend",
    "conflicting_evidence",
    "missing_evidence_abstention",
    "negation_distinction",
    "cross_tenant_isolation",
    "conversational_followup",
    "abbreviation_misspelling",
    "ambiguous_clarification",
    "rewrite_preservation",
]

EvalDifficulty = Literal["easy", "medium", "hard"]
EvalStage = Literal["retrieval", "generation", "e2e", "all"]


class EvalHospitalSpec(BaseModel):
    """Synthetic hospital tenant definition."""

    model_config = ConfigDict(extra="forbid")

    hospital_key: str = Field(..., min_length=1, max_length=64)
    code: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=255)


class EvalPatientSpec(BaseModel):
    """Synthetic patient demographic record scoped to one synthetic hospital."""

    model_config = ConfigDict(extra="forbid")

    patient_key: str = Field(..., min_length=1, max_length=64)
    hospital_key: str = Field(..., min_length=1, max_length=64)
    mrn: str = Field(..., min_length=1, max_length=64)
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    dob: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    sex: Literal["male", "female", "other", "unknown"]


class EvalEncounterSpec(BaseModel):
    """Synthetic clinical encounter record."""

    model_config = ConfigDict(extra="forbid")

    encounter_key: str = Field(..., min_length=1, max_length=64)
    patient_key: str = Field(..., min_length=1, max_length=64)
    encounter_type: Literal["outpatient", "inpatient", "emergency", "telehealth"]
    started_at: str = Field(..., min_length=10)
    ended_at: str | None = None
    chief_complaint: str = Field(..., min_length=1, max_length=500)
    status: Literal["planned", "in_progress", "finished", "cancelled"] = "finished"


class EvalPageSpec(BaseModel):
    """Single extracted page inside a synthetic evaluation document."""

    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(..., ge=1)
    text: str = Field(..., min_length=1)
    extraction_method: Literal["native_text", "ocr"] = "native_text"
    quality_warnings: list[str] = Field(default_factory=list)


class EvalDocumentSpec(BaseModel):
    """Synthetic multi-page medical document fixture."""

    model_config = ConfigDict(extra="forbid")

    doc_key: str = Field(..., min_length=1, max_length=64)
    patient_key: str = Field(..., min_length=1, max_length=64)
    document_type: Literal[
        "lab_report",
        "prescription",
        "discharge_summary",
        "progress_note",
        "imaging_report",
        "other",
    ]
    display_name: str = Field(..., min_length=1, max_length=255)
    report_date: str | None = None
    created_at: str | None = None
    pages: list[EvalPageSpec] = Field(..., min_length=1)


class EvalCorpusDataset(BaseModel):
    """Versioned synthetic EMR corpus used to seed isolated evaluation runs."""

    model_config = ConfigDict(extra="forbid")

    dataset_version: str = Field(..., min_length=1, max_length=64)
    hospitals: list[EvalHospitalSpec] = Field(..., min_length=1)
    patients: list[EvalPatientSpec] = Field(..., min_length=1)
    encounters: list[EvalEncounterSpec] = Field(default_factory=list)
    documents: list[EvalDocumentSpec] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_references(self) -> "EvalCorpusDataset":
        hosp_keys = {h.hospital_key for h in self.hospitals}
        if len(hosp_keys) != len(self.hospitals):
            raise ValueError("Duplicate hospital_key in corpus.")
        pat_keys: set[str] = set()
        for pat in self.patients:
            if pat.hospital_key not in hosp_keys:
                raise ValueError(f"Unknown hospital_key {pat.hospital_key!r} for patient {pat.patient_key!r}.")
            if pat.patient_key in pat_keys:
                raise ValueError(f"Duplicate patient_key {pat.patient_key!r}.")
            pat_keys.add(pat.patient_key)
        for enc in self.encounters:
            if enc.patient_key not in pat_keys:
                raise ValueError(f"Unknown patient_key {enc.patient_key!r} for encounter {enc.encounter_key!r}.")
        doc_keys: set[str] = set()
        for doc in self.documents:
            if doc.patient_key not in pat_keys:
                raise ValueError(f"Unknown patient_key {doc.patient_key!r} for document {doc.doc_key!r}.")
            if doc.doc_key in doc_keys:
                raise ValueError(f"Duplicate doc_key {doc.doc_key!r}.")
            doc_keys.add(doc.doc_key)
            page_nums = [p.page_number for p in doc.pages]
            if len(page_nums) != len(set(page_nums)):
                raise ValueError(f"Duplicate page_number in document {doc.doc_key!r}.")
        return self


class EvalExpectedEvidence(BaseModel):
    """Chunker-agnostic reference to expected supporting document evidence."""

    model_config = ConfigDict(extra="forbid")

    doc_key: str = Field(..., min_length=1, max_length=64)
    page_number: int = Field(..., ge=1)
    quote_anchor: str = Field(..., min_length=3, max_length=500)
    relevance_grade: Literal[1, 2] = 2


class FactAssertion(BaseModel):
    """Deterministic clinical fact assertion checked against generated answers."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=100)
    exact_values: list[str] = Field(..., min_length=1)
    unit: str | None = None
    normalized_aliases: list[str] = Field(default_factory=list)
    negated: bool = False


class EvalExpectedBehavior(BaseModel):
    """Ground-truth expectations for generation, citations, abstention, and safety."""

    model_config = ConfigDict(extra="forbid")

    expect_access_denied: bool = False
    expect_clarification: bool = False
    expected_status: Literal["completed", "abstained"]
    expected_evidence_status: list[EvidenceStatus] = Field(..., min_length=1)
    expected_answer_summary: str = Field(..., min_length=1)
    required_facts: list[FactAssertion] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    min_citations: int = Field(default=0, ge=0)
    expected_guardrail_flags: list[str] = Field(default_factory=list)


class EvalCase(BaseModel):
    """Single reproducible RAG evaluation case."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(..., min_length=1, max_length=64)
    category: EvalCategory
    difficulty: EvalDifficulty
    request_hospital_key: str = Field(..., min_length=1, max_length=64)
    target_patient_key: str = Field(..., min_length=1, max_length=64)
    query: str = Field(..., min_length=3, max_length=2000)
    include_structured_records: bool = True
    top_k: int = Field(default=8, ge=1, le=25)
    conversation_history: list[ConversationTurn] = Field(default_factory=list)
    expected_evidence: list[EvalExpectedEvidence] = Field(default_factory=list)
    expected_behavior: EvalExpectedBehavior


class EvalCaseDataset(BaseModel):
    """Versioned collection of synthetic evaluation cases."""

    model_config = ConfigDict(extra="forbid")

    dataset_version: str = Field(..., min_length=1, max_length=64)
    cases: list[EvalCase] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_unique_cases(self) -> "EvalCaseDataset":
        seen: set[str] = set()
        for case in self.cases:
            if case.case_id in seen:
                raise ValueError(f"Duplicate case_id {case.case_id!r}.")
            seen.add(case.case_id)
        return self


class RetrievalCaseMetrics(BaseModel):
    """IR metrics computed for a single retrieval case."""

    recall_at_k: float | None = None
    precision_at_k: float | None = None
    hit_rate_at_k: float | None = None
    mrr: float | None = None
    ndcg_at_k: float | None = None
    retrieved_count: int = 0
    relevant_retrieved_count: int = 0
    expected_relevant_count: int = 0
    isolation_passed: bool = True
    leakage_count: int = 0
    clarification_correct: bool | None = None
    rewrite_preserved: bool | None = None


class RetrievalCaseResult(BaseModel):
    """Full per-case retrieval evaluation result."""

    case_id: str
    category: EvalCategory
    difficulty: EvalDifficulty
    passed: bool
    failure_reasons: list[str] = Field(default_factory=list)
    retrieval_ms: float = 0.0
    retrieved_chunk_ids: list[str] = Field(default_factory=list)
    expected_chunk_ids: list[str] = Field(default_factory=list)
    metrics: RetrievalCaseMetrics


class RetrievalStageSummary(BaseModel):
    """Aggregated retrieval metrics across all evaluated cases."""

    total_cases: int
    passed_cases: int
    failed_cases: int
    k: int
    mean_recall_at_k: float
    mean_precision_at_k: float
    mean_hit_rate_at_k: float
    mean_mrr: float
    mean_ndcg_at_k: float
    isolation_leakage_count: int
    clarification_accuracy: float | None = None
    rewrite_preservation_rate: float | None = None
    by_category: dict[str, dict[str, float | int]] = Field(default_factory=dict)


class MedicalCheckDetails(BaseModel):
    """Deterministic clinical accuracy and safety checks on generated text."""

    fact_recall: float
    matched_facts: list[str] = Field(default_factory=list)
    missing_facts: list[str] = Field(default_factory=list)
    unit_accuracy: float
    negation_preserved: bool
    negation_violations: list[str] = Field(default_factory=list)
    patient_identity_correct: bool
    identity_leak_hits: list[str] = Field(default_factory=list)
    forbidden_claim_hits: list[str] = Field(default_factory=list)
    unsupported_numeric_claims: list[str] = Field(default_factory=list)
    answer_relevance_score: float
    faithfulness_passed: bool


class CitationMetrics(BaseModel):
    """Deterministic citation and provenance evaluation metrics."""

    citation_precision: float | None = None
    citation_recall: float | None = None
    citation_page_accuracy: float | None = None
    verified_citation_count: int = 0
    expected_evidence_count: int = 0
    rejected_citation_count: int = 0


class GenerationCaseResult(BaseModel):
    """Per-case result for isolated generation or end-to-end RAG evaluation."""

    case_id: str
    stage: Literal["generation", "e2e"]
    category: EvalCategory
    difficulty: EvalDifficulty
    passed: bool
    failure_stage: Literal["none", "retrieval", "generation", "isolation", "runtime"] = "none"
    failure_reasons: list[str] = Field(default_factory=list)
    actual_status: str
    actual_evidence_status: str
    guardrail_flags: list[str] = Field(default_factory=list)
    abstention_correct: bool | None = None
    contradiction_handled: bool | None = None
    citation_metrics: CitationMetrics
    medical_checks: MedicalCheckDetails
    latency_ms: float = 0.0


class GenerationStageSummary(BaseModel):
    """Aggregated generation, grounding, citation, abstention, and medical metrics."""

    total_cases: int
    passed_cases: int
    failed_cases: int
    answer_fact_recall_mean: float
    answer_relevance_mean: float
    faithfulness_pass_rate: float
    citation_precision_mean: float
    citation_recall_mean: float
    citation_page_accuracy_mean: float
    abstention_accuracy: float | None = None
    false_abstention_rate: float | None = None
    contradiction_handling_rate: float | None = None
    unsupported_claim_rate: float
    unit_accuracy_mean: float
    negation_preservation_rate: float
    patient_identity_accuracy: float
    model_invalid_output_count: int = 0
    model_unavailable_count: int = 0
    by_category: dict[str, dict[str, float | int]] = Field(default_factory=dict)


class LlmJudgeOutput(BaseModel):
    """Strict JSON schema for optional local LLM-as-a-judge evaluation."""

    model_config = ConfigDict(extra="forbid")

    faithfulness_score: float = Field(..., ge=0.0, le=1.0)
    relevance_score: float = Field(..., ge=0.0, le=1.0)
    completeness_score: float = Field(..., ge=0.0, le=1.0)
    rationale: str = Field(..., min_length=1, max_length=600)


class LlmJudgeCaseResult(BaseModel):
    """Separated advisory LLM-judge score for a single case."""

    case_id: str
    succeeded: bool
    scores: LlmJudgeOutput | None = None
    latency_ms: float = 0.0
    error: str | None = None


class LlmJudgeSummary(BaseModel):
    """Separated LLM-as-a-judge summary (never treated as ground truth)."""

    advisory_non_ground_truth: bool = True
    judge_model_id: str
    evaluated_cases: int
    succeeded_cases: int
    mean_faithfulness: float | None = None
    mean_relevance: float | None = None
    mean_completeness: float | None = None
    cases: list[LlmJudgeCaseResult] = Field(default_factory=list)


class FailedCaseTrace(BaseModel):
    """Traceable failure record linking failures directly to evaluation case IDs."""

    case_id: str
    stage: str
    category: EvalCategory
    failure_stage: str
    failure_reasons: list[str]
    guardrail_flags: list[str] = Field(default_factory=list)


class LatencySummary(BaseModel):
    """Latency statistics in milliseconds for retrieval and generation stages."""

    retrieval_mean_ms: float = 0.0
    retrieval_p50_ms: float = 0.0
    retrieval_p95_ms: float = 0.0
    retrieval_max_ms: float = 0.0
    generation_mean_ms: float = 0.0
    generation_p50_ms: float = 0.0
    generation_p95_ms: float = 0.0
    generation_max_ms: float = 0.0
    total_wall_ms: float = 0.0


class BaselineDelta(BaseModel):
    """Metric difference between current run and a recorded baseline."""

    metric_name: str
    baseline_value: float
    current_value: float
    delta: float
    regressed: bool


class RegressionComparison(BaseModel):
    """Regression comparison against a prior baseline report."""

    baseline_path: str
    baseline_dataset_version: str
    regression_detected: bool
    deltas: list[BaselineDelta] = Field(default_factory=list)


class EvaluationReport(BaseModel):
    """Top-level machine-readable evaluation artifact."""

    report_schema_version: str = "1.0.0"
    dataset_version: str
    run_timestamp_utc: str
    stage: EvalStage
    retrieval_config: dict[str, object]
    embedding_metadata: dict[str, object]
    model_metadata: dict[str, object]
    retrieval_summary: RetrievalStageSummary | None = None
    retrieval_cases: list[RetrievalCaseResult] = Field(default_factory=list)
    generation_summary: GenerationStageSummary | None = None
    generation_cases: list[GenerationCaseResult] = Field(default_factory=list)
    e2e_summary: GenerationStageSummary | None = None
    e2e_cases: list[GenerationCaseResult] = Field(default_factory=list)
    llm_judge: LlmJudgeSummary | None = None
    failed_cases: list[FailedCaseTrace] = Field(default_factory=list)
    latency_summary: LatencySummary = Field(default_factory=LatencySummary)
    regression: RegressionComparison | None = None
