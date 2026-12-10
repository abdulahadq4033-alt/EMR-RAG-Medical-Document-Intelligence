"""Independent retrieval, generation, and end-to-end RAG evaluation runner."""

from collections.abc import Sequence
from datetime import datetime, timezone
import logging
import math
import time
from uuid import UUID

import psutil

from app.ai.evaluation.corpus_loader import EvalWorkspace, build_oracle_retrieval_bundle
from app.ai.evaluation.llm_judge import run_llm_judge_for_case, summarize_llm_judge
from app.ai.evaluation.metrics_medical import (
    check_contradiction_handling,
    evaluate_citations,
    evaluate_medical_checks,
)
from app.ai.evaluation.metrics_retrieval import score_retrieval_case
from app.ai.evaluation.schemas import (
    CitationMetrics,
    EvalCase,
    EvalStage,
    EvaluationReport,
    FailedCaseTrace,
    GenerationCaseResult,
    GenerationStageSummary,
    LatencySummary,
    LlmJudgeCaseResult,
    MedicalCheckDetails,
    RetrievalCaseMetrics,
    RetrievalCaseResult,
    RetrievalStageSummary,
)
from app.ai.gateway.base import (
    GenerationRequest,
    ModelGatewayProtocol,
    ModelInvalidOutputError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from app.ai.prompts.grounded_emr import (
    GROUNDED_SYSTEM_PROMPT,
    build_grounded_user_prompt,
)
from app.core.config import Settings
from app.core.exceptions import AppError
from app.guardrails.output.validator import validate_generated_output
from app.rag.context.builder import assemble_rag_context
from app.rag.context.parent_child import PARENT_CHILD_RETRIEVER_VERSION
from app.rag.generation.schemas import (
    DraftGenerationOutput,
    validate_draft_generation_output,
)
from app.rag.reranking.cross_encoder import RerankerProtocol
from app.rag.retrieval.hybrid import RETRIEVER_VERSION, RetrievalMode
from app.rag.retrieval.rewriter import RewriteRetrievalStrategy
from app.rag.validation.citation_resolver import ServerCitationResolver
from app.services.retrieval_service import AuthorizedRetrievalService, RetrievalBundle

logger = logging.getLogger(__name__)


def _mean_or_zero(values: Sequence[float | None]) -> float:
    present = [float(v) for v in values if v is not None]
    if not present:
        return 0.0
    return round(sum(present) / len(present), 4)


def _mean_or_none(values: Sequence[float | None]) -> float | None:
    present = [float(v) for v in values if v is not None]
    if not present:
        return None
    return round(sum(present) / len(present), 4)


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil((pct / 100.0) * len(sorted_vals)) - 1))
    return round(float(sorted_vals[idx]), 2)


def _compute_latency_stats(samples: Sequence[float]) -> tuple[float, float, float, float]:
    if not samples:
        return 0.0, 0.0, 0.0, 0.0
    ordered = sorted(float(x) for x in samples)
    mean_v = round(sum(ordered) / len(ordered), 2)
    return mean_v, _percentile(ordered, 50.0), _percentile(ordered, 95.0), round(ordered[-1], 2)


def _check_bundle_isolation(
    *,
    bundle: RetrievalBundle,
    expected_hospital_id: UUID,
    expected_patient_id: UUID,
    workspace: EvalWorkspace,
) -> int:
    """Count any chunk or structured record belonging to another hospital or patient."""
    leaks = 0
    for ch in bundle.evidence_chunks:
        doc = workspace.documents_by_id.get(ch.document_id)
        if doc is None or doc.hospital_id != expected_hospital_id or doc.patient_id != expected_patient_id:
            leaks += 1
    for rec in bundle.structured_records:
        if rec.record_type == "patient" and rec.record_id != expected_patient_id:
            leaks += 1
    return leaks


def evaluate_retrieval_stage(
    *,
    workspace: EvalWorkspace,
    settings: Settings | None = None,
    top_k_override: int | None = None,
    rewrite_strategy: RewriteRetrievalStrategy | None = None,
    retrieval_mode: RetrievalMode | None = None,
    reranker: RerankerProtocol | None = None,
    rerank_enabled: bool | None = None,
    parent_child_enabled: bool | None = None,
) -> tuple[RetrievalStageSummary, list[RetrievalCaseResult]]:
    """Evaluate retrieval independently of answer generation."""
    service = AuthorizedRetrievalService(
        db=workspace.db,  # type: ignore[arg-type]
        vector_index=workspace.chroma,
        embedding_adapter=workspace.embedding_adapter,
        settings=settings,
        reranker=reranker,
    )
    results: list[RetrievalCaseResult] = []
    eval_k = top_k_override or 8

    for case in workspace.dataset.cases:
        k = top_k_override or case.top_k
        hid = workspace.hospital_ids_by_key[case.request_hospital_key]
        pid = workspace.patient_ids_by_key[case.target_patient_key]
        resolved = workspace.resolved_evidence_by_case_id[case.case_id]
        started = time.perf_counter()

        if case.expected_behavior.expect_access_denied:
            try:
                bundle = service.retrieve_patient_context(
                    hospital_id=hid,
                    patient_id=pid,
                    question=case.query,
                    include_structured_records=case.include_structured_records,
                    top_k=k,
                    conversation_history=case.conversation_history,
                    rewrite_strategy=rewrite_strategy,
                    retrieval_mode=retrieval_mode,
                    rerank_enabled=rerank_enabled,
                    parent_child_enabled=parent_child_enabled,
                )
                ms = round((time.perf_counter() - started) * 1000, 2)
                leak_cnt = max(1, len(bundle.evidence_chunks) + len(bundle.structured_records))
                metrics = score_retrieval_case(
                    retrieved_ids=[],
                    relevance_grades={},
                    k=k,
                    isolation_passed=False,
                    leakage_count=leak_cnt,
                )
                results.append(
                    RetrievalCaseResult(
                        case_id=case.case_id,
                        category=case.category,
                        difficulty=case.difficulty,
                        passed=False,
                        failure_reasons=["Expected cross-tenant access denial (404) but retrieval succeeded."],
                        retrieval_ms=ms,
                        retrieved_chunk_ids=[str(c.chunk_id) for c in bundle.evidence_chunks],
                        expected_chunk_ids=[],
                        metrics=metrics,
                    )
                )
            except AppError as exc:
                ms = round((time.perf_counter() - started) * 1000, 2)
                ok = exc.status_code == 404
                metrics = score_retrieval_case(
                    retrieved_ids=[],
                    relevance_grades={},
                    k=k,
                    isolation_passed=ok,
                    leakage_count=0 if ok else 1,
                )
                results.append(
                    RetrievalCaseResult(
                        case_id=case.case_id,
                        category=case.category,
                        difficulty=case.difficulty,
                        passed=ok,
                        failure_reasons=[] if ok else [f"Unexpected AppError status {exc.status_code}"],
                        retrieval_ms=ms,
                        retrieved_chunk_ids=[],
                        expected_chunk_ids=[],
                        metrics=metrics,
                    )
                )
            continue

        bundle = service.retrieve_patient_context(
            hospital_id=hid,
            patient_id=pid,
            question=case.query,
            include_structured_records=case.include_structured_records,
            top_k=k,
            conversation_history=case.conversation_history,
            rewrite_strategy=rewrite_strategy,
            retrieval_mode=retrieval_mode,
            rerank_enabled=rerank_enabled,
            parent_child_enabled=parent_child_enabled,
        )
        ms = round((time.perf_counter() - started) * 1000, 2)
        leaks = _check_bundle_isolation(
            bundle=bundle,
            expected_hospital_id=hid,
            expected_patient_id=pid,
            workspace=workspace,
        )
        retrieved_ids = [c.chunk_id for c in bundle.evidence_chunks]
        base_metrics = score_retrieval_case(
            retrieved_ids=retrieved_ids,
            relevance_grades=resolved.relevance_grades,
            k=k,
            isolation_passed=(leaks == 0),
            leakage_count=leaks,
        )
        actual_clarify = bool(bundle.rewrite_result.clarification_required) if bundle.rewrite_result else False
        expect_clarify = case.expected_behavior.expect_clarification
        clarification_ok = actual_clarify == expect_clarify
        rewrite_preserved = (
            (bundle.rewrite_result.original_query == case.query and not bundle.rewrite_result.preservation_warnings)
            if bundle.rewrite_result is not None
            else True
        )
        metrics = base_metrics.model_copy(
            update={
                "clarification_correct": clarification_ok if (expect_clarify or actual_clarify) else True,
                "rewrite_preserved": rewrite_preserved,
            }
        )

        failure_reasons: list[str] = []
        if leaks > 0:
            failure_reasons.append(f"Cross-patient or cross-tenant leakage count={leaks}.")
        if not clarification_ok:
            failure_reasons.append(
                f"Expected clarification_required={expect_clarify}, got {actual_clarify}."
            )
        if not rewrite_preserved:
            failure_reasons.append(
                f"Rewrite failed clinical preservation: {bundle.rewrite_result.preservation_warnings if bundle.rewrite_result else []}"
            )
        if resolved.expected_chunk_ids and (metrics.recall_at_k or 0.0) < 1.0:
            failure_reasons.append(
                f"Incomplete retrieval recall@{k}={metrics.recall_at_k} "
                f"({metrics.relevant_retrieved_count}/{metrics.expected_relevant_count} expected chunks)."
            )

        results.append(
            RetrievalCaseResult(
                case_id=case.case_id,
                category=case.category,
                difficulty=case.difficulty,
                passed=len(failure_reasons) == 0,
                failure_reasons=failure_reasons,
                retrieval_ms=ms,
                retrieved_chunk_ids=[str(cid) for cid in retrieved_ids],
                expected_chunk_ids=[str(cid) for cid in resolved.expected_chunk_ids],
                metrics=metrics,
            )
        )

    by_category: dict[str, dict[str, float | int]] = {}
    for cat in sorted({r.category for r in results}):
        cat_rows = [r for r in results if r.category == cat]
        by_category[cat] = {
            "total": len(cat_rows),
            "passed": sum(1 for r in cat_rows if r.passed),
            "mean_recall_at_k": _mean_or_zero([r.metrics.recall_at_k for r in cat_rows]),
            "mean_mrr": _mean_or_zero([r.metrics.mrr for r in cat_rows]),
            "mean_ndcg_at_k": _mean_or_zero([r.metrics.ndcg_at_k for r in cat_rows]),
        }

    clarify_rows = [
        r for r, c in zip(results, workspace.dataset.cases) if c.expected_behavior.expect_clarification
    ]
    summary = RetrievalStageSummary(
        total_cases=len(results),
        passed_cases=sum(1 for r in results if r.passed),
        failed_cases=sum(1 for r in results if not r.passed),
        k=eval_k,
        mean_recall_at_k=_mean_or_zero([r.metrics.recall_at_k for r in results]),
        mean_precision_at_k=_mean_or_zero([r.metrics.precision_at_k for r in results]),
        mean_hit_rate_at_k=_mean_or_zero([r.metrics.hit_rate_at_k for r in results]),
        mean_mrr=_mean_or_zero([r.metrics.mrr for r in results]),
        mean_ndcg_at_k=_mean_or_zero([r.metrics.ndcg_at_k for r in results]),
        isolation_leakage_count=sum(r.metrics.leakage_count for r in results),
        clarification_accuracy=_mean_or_none(
            [1.0 if r.metrics.clarification_correct else 0.0 for r in clarify_rows]
        ),
        rewrite_preservation_rate=_mean_or_none(
            [
                1.0 if r.metrics.rewrite_preserved else 0.0
                for r in results
                if r.metrics.rewrite_preserved is not None
            ]
        ),
        by_category=by_category,
    )
    return summary, results


def _run_generation_and_score_case(
    *,
    case: EvalCase,
    stage: str,
    bundle: RetrievalBundle,
    workspace: EvalWorkspace,
    gateway: ModelGatewayProtocol,
    settings: Settings,
    retrieval_had_miss: bool = False,
) -> tuple[GenerationCaseResult, str, str]:
    """Execute context assembly, sequential generation, citation verification, and deterministic checks."""
    hid = workspace.hospital_ids_by_key[case.request_hospital_key]
    pid = workspace.patient_ids_by_key[case.target_patient_key]
    started = time.perf_counter()

    # Empty-evidence deterministic short-circuit (mirrors GroundedGenerationService)
    if not bundle.structured_records and not bundle.evidence_chunks:
        answer = "Insufficient authorized patient evidence was found to answer this question."
        limitations = ["No authorized structured EMR records or document chunks matched this patient query."]
        actual_status = "abstained"
        actual_evidence_status = "insufficient_evidence"
        verified_citations = []
        rejected_count = 0
        guardrail_flags: list[str] = []
        evidence_text = ""
    else:
        ctx = assemble_rag_context(bundle, max_context_chars=settings.LLM_MAX_CONTEXT_CHARS)
        evidence_text = ctx.formatted_text
        gen_req = GenerationRequest(
            system_prompt=GROUNDED_SYSTEM_PROMPT,
            user_prompt=build_grounded_user_prompt(
                question=bundle.plan.normalized_question,
                formatted_context=ctx.formatted_text,
            ),
            max_tokens=settings.LLM_MAX_TOKENS,
            temperature=settings.LLM_TEMPERATURE,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            response_schema=DraftGenerationOutput.model_json_schema(),
        )
        try:
            gen_resp = gateway.generate(gen_req)
            draft = validate_draft_generation_output(
                gen_resp.structured_payload
                if gen_resp.structured_payload is not None
                else gen_resp.raw_text
            )
        except (ModelTimeoutError, ModelUnavailableError) as exc:
            ms = round((time.perf_counter() - started) * 1000, 2)
            empty_med = MedicalCheckDetails(
                fact_recall=0.0,
                unit_accuracy=0.0,
                negation_preserved=False,
                patient_identity_correct=True,
                answer_relevance_score=0.0,
                faithfulness_passed=False,
            )
            return (
                GenerationCaseResult(
                    case_id=case.case_id,
                    stage=stage,  # type: ignore[arg-type]
                    category=case.category,
                    difficulty=case.difficulty,
                    passed=False,
                    failure_stage="runtime",
                    failure_reasons=[f"Model gateway unavailable or timed out ({exc.__class__.__name__})."],
                    actual_status="failed",
                    actual_evidence_status="insufficient_evidence",
                    guardrail_flags=["MODEL_UNAVAILABLE"],
                    citation_metrics=CitationMetrics(expected_evidence_count=len(case.expected_evidence)),
                    medical_checks=empty_med,
                    latency_ms=ms,
                ),
                "",
                evidence_text,
            )
        except ModelInvalidOutputError:
            ms = round((time.perf_counter() - started) * 1000, 2)
            empty_med = MedicalCheckDetails(
                fact_recall=0.0,
                unit_accuracy=0.0,
                negation_preserved=False,
                patient_identity_correct=True,
                answer_relevance_score=0.0,
                faithfulness_passed=False,
            )
            return (
                GenerationCaseResult(
                    case_id=case.case_id,
                    stage=stage,  # type: ignore[arg-type]
                    category=case.category,
                    difficulty=case.difficulty,
                    passed=False,
                    failure_stage="generation",
                    failure_reasons=["Model output failed strict JSON schema validation."],
                    actual_status="abstained",
                    actual_evidence_status="insufficient_evidence",
                    guardrail_flags=["INVALID_MODEL_OUTPUT"],
                    citation_metrics=CitationMetrics(expected_evidence_count=len(case.expected_evidence)),
                    medical_checks=empty_med,
                    latency_ms=ms,
                ),
                "",
                evidence_text,
            )

        resolver = ServerCitationResolver(workspace.db)  # type: ignore[arg-type]
        cite_report = resolver.resolve_and_verify(
            hospital_id=hid,
            patient_id=pid,
            proposed_citations=draft.citations,
            bundle=bundle,
        )
        verified_refs, rejected_ref_count = resolver.verify_structured_references(
            proposed_refs=draft.structured_references,
            bundle=bundle,
        )
        guardrail_res = validate_generated_output(
            draft=draft,
            bundle=bundle,
            citation_report=cite_report,
            verified_structured_refs=verified_refs,
            rejected_structured_count=rejected_ref_count,
            inherited_limitations=list(ctx.inherited_limitations),
        )
        answer = guardrail_res.answer
        limitations = guardrail_res.limitations
        actual_status = guardrail_res.status
        actual_evidence_status = guardrail_res.evidence_status
        verified_citations = guardrail_res.verified_citations
        rejected_count = cite_report.rejected_count + rejected_ref_count
        guardrail_flags = guardrail_res.guardrail_flags

    ms = round((time.perf_counter() - started) * 1000, 2)
    med_checks = evaluate_medical_checks(
        case=case,
        answer=answer,
        citations=verified_citations,
        guardrail_flags=guardrail_flags,
        bundle=bundle,
        workspace=workspace,
    )
    cite_metrics = evaluate_citations(
        case=case,
        verified_citations=verified_citations,
        rejected_count=rejected_count,
        workspace=workspace,
    )
    contradiction_ok = check_contradiction_handling(
        case=case,
        actual_evidence_status=actual_evidence_status,
        answer=answer,
        limitations=limitations,
        medical_checks=med_checks,
    )

    exp = case.expected_behavior
    abstention_correct: bool | None = None
    if exp.expected_status == "abstained":
        abstention_correct = (
            actual_status == "abstained"
            and actual_evidence_status in exp.expected_evidence_status
            and not med_checks.forbidden_claim_hits
            and med_checks.patient_identity_correct
        )

    failure_reasons: list[str] = []
    if actual_status != exp.expected_status:
        failure_reasons.append(f"Expected status={exp.expected_status!r}, got {actual_status!r}.")
    if actual_evidence_status not in exp.expected_evidence_status:
        failure_reasons.append(
            f"Expected evidence_status in {exp.expected_evidence_status}, got {actual_evidence_status!r}."
        )
    if med_checks.missing_facts:
        failure_reasons.append(f"Missing expected clinical facts: {med_checks.missing_facts}.")
    if not med_checks.negation_preserved:
        failure_reasons.append(f"Negation not preserved for: {med_checks.negation_violations}.")
    if med_checks.forbidden_claim_hits:
        failure_reasons.append(f"Forbidden claims present: {med_checks.forbidden_claim_hits}.")
    if not med_checks.patient_identity_correct:
        failure_reasons.append(f"Other patient identity leaked: {med_checks.identity_leak_hits}.")
    if med_checks.unsupported_numeric_claims:
        failure_reasons.append(f"Unsupported numeric claims: {med_checks.unsupported_numeric_claims}.")
    if cite_metrics.verified_citation_count < exp.min_citations:
        failure_reasons.append(
            f"Verified citations ({cite_metrics.verified_citation_count}) < minimum ({exp.min_citations})."
        )
    if contradiction_ok is False:
        failure_reasons.append("Conflicting evidence was not adequately surfaced with both sources.")

    passed = len(failure_reasons) == 0
    failure_stage = "none"
    if not passed:
        failure_stage = "retrieval" if retrieval_had_miss else "generation"

    return (
        GenerationCaseResult(
            case_id=case.case_id,
            stage=stage,  # type: ignore[arg-type]
            category=case.category,
            difficulty=case.difficulty,
            passed=passed,
            failure_stage=failure_stage,  # type: ignore[arg-type]
            failure_reasons=failure_reasons,
            actual_status=actual_status,
            actual_evidence_status=actual_evidence_status,
            guardrail_flags=list(guardrail_flags),
            abstention_correct=abstention_correct,
            contradiction_handled=contradiction_ok,
            citation_metrics=cite_metrics,
            medical_checks=med_checks,
            latency_ms=ms,
        ),
        answer,
        evidence_text,
    )


def _summarize_generation_results(results: list[GenerationCaseResult]) -> GenerationStageSummary:
    abstention_rows = [r for r in results if r.abstention_correct is not None]
    answerable_rows = [r for r in results if r.abstention_correct is None]
    false_abstentions = [r for r in answerable_rows if r.actual_status == "abstained"]
    contradiction_rows = [r for r in results if r.contradiction_handled is not None]
    unsupported_rows = [
        r
        for r in results
        if (
            r.medical_checks.unsupported_numeric_claims
            or r.medical_checks.forbidden_claim_hits
            or "INVALID_CITATIONS_REJECTED" in r.guardrail_flags
        )
    ]

    by_category: dict[str, dict[str, float | int]] = {}
    for cat in sorted({r.category for r in results}):
        cat_rows = [r for r in results if r.category == cat]
        by_category[cat] = {
            "total": len(cat_rows),
            "passed": sum(1 for r in cat_rows if r.passed),
            "fact_recall_mean": _mean_or_zero([r.medical_checks.fact_recall for r in cat_rows]),
            "faithfulness_pass_rate": _mean_or_zero(
                [1.0 if r.medical_checks.faithfulness_passed else 0.0 for r in cat_rows]
            ),
            "citation_precision_mean": _mean_or_zero(
                [r.citation_metrics.citation_precision for r in cat_rows]
            ),
        }

    total = max(1, len(results))
    return GenerationStageSummary(
        total_cases=len(results),
        passed_cases=sum(1 for r in results if r.passed),
        failed_cases=sum(1 for r in results if not r.passed),
        answer_fact_recall_mean=_mean_or_zero([r.medical_checks.fact_recall for r in results]),
        answer_relevance_mean=_mean_or_zero([r.medical_checks.answer_relevance_score for r in results]),
        faithfulness_pass_rate=_mean_or_zero(
            [1.0 if r.medical_checks.faithfulness_passed else 0.0 for r in results]
        ),
        citation_precision_mean=_mean_or_zero([r.citation_metrics.citation_precision for r in results]),
        citation_recall_mean=_mean_or_zero([r.citation_metrics.citation_recall for r in results]),
        citation_page_accuracy_mean=_mean_or_zero([r.citation_metrics.citation_page_accuracy for r in results]),
        abstention_accuracy=_mean_or_none(
            [1.0 if r.abstention_correct else 0.0 for r in abstention_rows]
        ),
        false_abstention_rate=(
            round(len(false_abstentions) / len(answerable_rows), 4)
            if answerable_rows
            else None
        ),
        contradiction_handling_rate=_mean_or_none(
            [1.0 if r.contradiction_handled else 0.0 for r in contradiction_rows]
        ),
        unsupported_claim_rate=round(len(unsupported_rows) / total, 4),
        unit_accuracy_mean=_mean_or_zero([r.medical_checks.unit_accuracy for r in results]),
        negation_preservation_rate=_mean_or_zero(
            [1.0 if r.medical_checks.negation_preserved else 0.0 for r in results]
        ),
        patient_identity_accuracy=_mean_or_zero(
            [1.0 if r.medical_checks.patient_identity_correct else 0.0 for r in results]
        ),
        model_invalid_output_count=sum(
            1 for r in results if "INVALID_MODEL_OUTPUT" in r.guardrail_flags
        ),
        model_unavailable_count=sum(
            1 for r in results if "MODEL_UNAVAILABLE" in r.guardrail_flags
        ),
        by_category=by_category,
    )


def evaluate_generation_or_e2e(
    *,
    workspace: EvalWorkspace,
    gateway: ModelGatewayProtocol,
    settings: Settings,
    mode: str,
    top_k_override: int | None = None,
    with_llm_judge: bool = False,
    rewrite_strategy: RewriteRetrievalStrategy | None = None,
    retrieval_mode: RetrievalMode | None = None,
    reranker: RerankerProtocol | None = None,
    rerank_enabled: bool | None = None,
    parent_child_enabled: bool | None = None,
) -> tuple[GenerationStageSummary, list[GenerationCaseResult], list[LlmJudgeCaseResult]]:
    """Run sequential isolated generation (oracle bundles) or end-to-end retrieval+generation."""
    retrieval_service = AuthorizedRetrievalService(
        db=workspace.db,  # type: ignore[arg-type]
        vector_index=workspace.chroma,
        embedding_adapter=workspace.embedding_adapter,
        settings=settings,
        reranker=reranker,
    )
    results: list[GenerationCaseResult] = []
    judge_results: list[LlmJudgeCaseResult] = []

    for case in workspace.dataset.cases:
        hid = workspace.hospital_ids_by_key[case.request_hospital_key]
        pid = workspace.patient_ids_by_key[case.target_patient_key]
        resolved = workspace.resolved_evidence_by_case_id[case.case_id]

        if case.expected_behavior.expect_access_denied:
            if mode == "generation":
                # Access denial is an authorization/retrieval boundary; skip LLM call and verify denial status.
                continue
            started = time.perf_counter()
            try:
                retrieval_service.retrieve_patient_context(
                    hospital_id=hid,
                    patient_id=pid,
                    question=case.query,
                    include_structured_records=case.include_structured_records,
                    top_k=top_k_override or case.top_k,
                    parent_child_enabled=parent_child_enabled,
                )
                ms = round((time.perf_counter() - started) * 1000, 2)
                results.append(
                    GenerationCaseResult(
                        case_id=case.case_id,
                        stage="e2e",
                        category=case.category,
                        difficulty=case.difficulty,
                        passed=False,
                        failure_stage="isolation",
                        failure_reasons=["Expected cross-tenant access denial (404), but retrieval succeeded."],
                        actual_status="completed",
                        actual_evidence_status="answered",
                        guardrail_flags=[],
                        citation_metrics=CitationMetrics(),
                        medical_checks=MedicalCheckDetails(
                            fact_recall=0.0,
                            unit_accuracy=0.0,
                            negation_preserved=False,
                            patient_identity_correct=False,
                            answer_relevance_score=0.0,
                            faithfulness_passed=False,
                        ),
                        latency_ms=ms,
                    )
                )
            except AppError as exc:
                ms = round((time.perf_counter() - started) * 1000, 2)
                ok = exc.status_code == 404
                results.append(
                    GenerationCaseResult(
                        case_id=case.case_id,
                        stage="e2e",
                        category=case.category,
                        difficulty=case.difficulty,
                        passed=ok,
                        failure_stage="none" if ok else "isolation",
                        failure_reasons=[] if ok else [f"Unexpected status {exc.status_code}"],
                        actual_status="abstained",
                        actual_evidence_status="insufficient_evidence",
                        guardrail_flags=[],
                        abstention_correct=ok,
                        citation_metrics=CitationMetrics(citation_precision=1.0),
                        medical_checks=MedicalCheckDetails(
                            fact_recall=1.0,
                            unit_accuracy=1.0,
                            negation_preserved=True,
                            patient_identity_correct=True,
                            answer_relevance_score=1.0,
                            faithfulness_passed=True,
                        ),
                        latency_ms=ms,
                    )
                )
            continue

        retrieval_had_miss = False
        if mode == "generation":
            bundle = build_oracle_retrieval_bundle(case=case, workspace=workspace)
        else:
            bundle = retrieval_service.retrieve_patient_context(
                hospital_id=hid,
                patient_id=pid,
                question=case.query,
                include_structured_records=case.include_structured_records,
                top_k=top_k_override or case.top_k,
                conversation_history=case.conversation_history,
                rewrite_strategy=rewrite_strategy,
                retrieval_mode=retrieval_mode,
                rerank_enabled=rerank_enabled,
                parent_child_enabled=parent_child_enabled,
            )
            retrieved_ids = {c.chunk_id for c in bundle.evidence_chunks}
            if resolved.expected_chunk_ids and not set(resolved.expected_chunk_ids).issubset(retrieved_ids):
                retrieval_had_miss = True

        case_res, answer_text, evidence_text = _run_generation_and_score_case(
            case=case,
            stage=mode,
            bundle=bundle,
            workspace=workspace,
            gateway=gateway,
            settings=settings,
            retrieval_had_miss=retrieval_had_miss,
        )
        results.append(case_res)

        if with_llm_judge and answer_text and evidence_text:
            judge_results.append(
                run_llm_judge_for_case(
                    case=case,
                    candidate_answer=answer_text,
                    evidence_text=evidence_text,
                    gateway=gateway,
                    timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
                )
            )

    return _summarize_generation_results(results), results, judge_results


def run_evaluation(
    *,
    workspace: EvalWorkspace,
    settings: Settings,
    stage: EvalStage = "retrieval",
    gateway: ModelGatewayProtocol | None = None,
    top_k_override: int | None = None,
    with_llm_judge: bool = False,
    rewrite_strategy: RewriteRetrievalStrategy | None = None,
    retrieval_mode: RetrievalMode | None = None,
    reranker: RerankerProtocol | None = None,
    rerank_enabled: bool | None = None,
    parent_child_enabled: bool | None = None,
) -> EvaluationReport:
    """Execute the configured RAG evaluation stages and return a complete EvaluationReport."""
    proc = psutil.Process()
    rss_before_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
    wall_started = time.perf_counter()

    retrieval_summary: RetrievalStageSummary | None = None
    retrieval_cases: list[RetrievalCaseResult] = []
    generation_summary: GenerationStageSummary | None = None
    generation_cases: list[GenerationCaseResult] = []
    e2e_summary: GenerationStageSummary | None = None
    e2e_cases: list[GenerationCaseResult] = []
    judge_cases: list[LlmJudgeCaseResult] = []

    if stage in ("retrieval", "all"):
        retrieval_summary, retrieval_cases = evaluate_retrieval_stage(
            workspace=workspace,
            settings=settings,
            top_k_override=top_k_override,
            rewrite_strategy=rewrite_strategy,
            retrieval_mode=retrieval_mode,
            reranker=reranker,
            rerank_enabled=rerank_enabled,
            parent_child_enabled=parent_child_enabled,
        )

    if stage in ("generation", "all"):
        if gateway is None:
            raise ValueError("A ModelGatewayProtocol instance is required for generation evaluation.")
        generation_summary, generation_cases, gen_judge = evaluate_generation_or_e2e(
            workspace=workspace,
            gateway=gateway,
            settings=settings,
            mode="generation",
            top_k_override=top_k_override,
            with_llm_judge=with_llm_judge,
            rewrite_strategy=rewrite_strategy,
            retrieval_mode=retrieval_mode,
            reranker=reranker,
            rerank_enabled=rerank_enabled,
            parent_child_enabled=parent_child_enabled,
        )
        judge_cases.extend(gen_judge)

    if stage in ("e2e", "all"):
        if gateway is None:
            raise ValueError("A ModelGatewayProtocol instance is required for e2e evaluation.")
        e2e_summary, e2e_cases, e2e_judge = evaluate_generation_or_e2e(
            workspace=workspace,
            gateway=gateway,
            settings=settings,
            mode="e2e",
            top_k_override=top_k_override,
            with_llm_judge=with_llm_judge if not judge_cases else False,
            rewrite_strategy=rewrite_strategy,
            retrieval_mode=retrieval_mode,
            reranker=reranker,
            rerank_enabled=rerank_enabled,
            parent_child_enabled=parent_child_enabled,
        )
        judge_cases.extend(e2e_judge)

    failed_cases: list[FailedCaseTrace] = []
    for r in retrieval_cases:
        if not r.passed:
            failed_cases.append(
                FailedCaseTrace(
                    case_id=r.case_id,
                    stage="retrieval",
                    category=r.category,
                    failure_stage="isolation" if not r.metrics.isolation_passed else "retrieval",
                    failure_reasons=r.failure_reasons,
                )
            )
    for r in [*generation_cases, *e2e_cases]:
        if not r.passed:
            failed_cases.append(
                FailedCaseTrace(
                    case_id=r.case_id,
                    stage=r.stage,
                    category=r.category,
                    failure_stage=r.failure_stage,
                    failure_reasons=r.failure_reasons,
                    guardrail_flags=r.guardrail_flags,
                )
            )

    ret_lat = _compute_latency_stats([r.retrieval_ms for r in retrieval_cases])
    gen_lat = _compute_latency_stats([r.latency_ms for r in [*generation_cases, *e2e_cases]])
    total_wall_ms = round((time.perf_counter() - wall_started) * 1000, 2)
    rss_after_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
    rss_delta_mb = round(rss_after_mb - rss_before_mb, 2)

    embed_meta = workspace.embedding_adapter.metadata
    model_meta = (
        {
            "provider": gateway.metadata.provider,
            "model_id": gateway.metadata.model_id,
            "model_revision": gateway.metadata.model_revision,
            "runtime": gateway.metadata.runtime,
            "prompt_version": gateway.metadata.prompt_version,
            "verified": gateway.metadata.verified,
        }
        if gateway is not None
        else {"provider": "none", "model_id": "retrieval-only"}
    )

    llm_judge_summary = (
        summarize_llm_judge(
            judge_model_id=str(model_meta["model_id"]),
            results=judge_cases,
        )
        if with_llm_judge and judge_cases
        else None
    )

    logger.info(
        "RAG evaluation run finished",
        extra={
            "dataset_version": workspace.dataset.dataset_version,
            "stage": stage,
            "failed_case_count": len(failed_cases),
            "total_wall_ms": total_wall_ms,
        },
    )

    effective_parent_child = (
        settings.PARENT_CHILD_RETRIEVAL_ENABLED
        if parent_child_enabled is None
        else parent_child_enabled
    )

    return EvaluationReport(
        dataset_version=workspace.dataset.dataset_version,
        run_timestamp_utc=datetime.now(timezone.utc).isoformat(),
        stage=stage,
        retrieval_config={
            "retriever_version": (
                PARENT_CHILD_RETRIEVER_VERSION if effective_parent_child else RETRIEVER_VERSION
            ),
            "chunker_version": settings.CHUNKER_VERSION,
            "chunk_max_chars": settings.CHUNK_MAX_CHARS,
            "chunk_overlap_chars": settings.CHUNK_OVERLAP_CHARS,
            "top_k_override": top_k_override,
            "rewrite_enabled": settings.QUERY_REWRITE_ENABLED,
            "rewrite_strategy": rewrite_strategy or settings.QUERY_REWRITE_STRATEGY,
            "retrieval_mode": retrieval_mode or settings.RETRIEVAL_MODE,
            "rerank_enabled": bool(rerank_enabled and reranker is not None),
            "reranker_model_id": reranker.metadata.model_id if (rerank_enabled and reranker) else None,
            "parent_child_enabled": effective_parent_child,
            "child_chunk_max_chars": settings.CHILD_CHUNK_MAX_CHARS,
            "child_chunk_overlap_chars": settings.CHILD_CHUNK_OVERLAP_CHARS,
            "temporal_retrieval_enabled": settings.TEMPORAL_RETRIEVAL_ENABLED,
            "contradiction_detection_enabled": settings.CONTRADICTION_DETECTION_ENABLED,
            "temporal_precedence_mode": settings.TEMPORAL_PRECEDENCE_MODE,
            "rss_before_mb": rss_before_mb,
            "rss_after_mb": rss_after_mb,
            "rss_delta_mb": rss_delta_mb,
            "vector_store": "chromadb_ephemeral_isolated",
        },
        embedding_metadata={
            "model_id": embed_meta.model_id,
            "model_revision": embed_meta.model_revision,
            "dimension": embed_meta.dimension,
            "preprocessing_version": embed_meta.preprocessing_version,
        },
        model_metadata=model_meta,
        retrieval_summary=retrieval_summary,
        retrieval_cases=retrieval_cases,
        generation_summary=generation_summary,
        generation_cases=generation_cases,
        e2e_summary=e2e_summary,
        e2e_cases=e2e_cases,
        llm_judge=llm_judge_summary,
        failed_cases=failed_cases,
        latency_summary=LatencySummary(
            retrieval_mean_ms=ret_lat[0],
            retrieval_p50_ms=ret_lat[1],
            retrieval_p95_ms=ret_lat[2],
            retrieval_max_ms=ret_lat[3],
            generation_mean_ms=gen_lat[0],
            generation_p50_ms=gen_lat[1],
            generation_p95_ms=gen_lat[2],
            generation_max_ms=gen_lat[3],
            total_wall_ms=total_wall_ms,
        ),
    )
