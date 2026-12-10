"""Optional local LLM-as-a-judge evaluator (advisory only, never ground truth)."""

import time
from pydantic import ValidationError

from app.ai.evaluation.schemas import (
    EvalCase,
    LlmJudgeCaseResult,
    LlmJudgeOutput,
    LlmJudgeSummary,
)
from app.ai.gateway.base import (
    GenerationRequest,
    ModelGatewayError,
    ModelGatewayProtocol,
)

JUDGE_SYSTEM_PROMPT = """You are an objective medical RAG evaluation judge.
Score the candidate answer strictly against the supplied evidence and reference summary.
Do NOT reward medical plausibility if a claim is unsupported by the supplied evidence.
Return ONLY a single valid JSON object matching:
{
  "faithfulness_score": 0.0,
  "relevance_score": 0.0,
  "completeness_score": 0.0,
  "rationale": "brief 1-2 sentence explanation"
}"""


def build_judge_user_prompt(
    *,
    case: EvalCase,
    candidate_answer: str,
    evidence_text: str,
) -> str:
    return (
        f"Question:\n{case.query}\n\n"
        f"Reference Expected Summary:\n{case.expected_behavior.expected_answer_summary}\n\n"
        f"Supplied Evidence:\n{evidence_text}\n\n"
        f"Candidate Answer:\n{candidate_answer}\n\n"
        "Respond with ONLY the JSON object."
    )


def run_llm_judge_for_case(
    *,
    case: EvalCase,
    candidate_answer: str,
    evidence_text: str,
    gateway: ModelGatewayProtocol,
    timeout_seconds: float = 45.0,
) -> LlmJudgeCaseResult:
    """Run a single sequential LLM-judge call using the local model gateway."""
    started = time.perf_counter()
    req = GenerationRequest(
        system_prompt=JUDGE_SYSTEM_PROMPT,
        user_prompt=build_judge_user_prompt(
            case=case,
            candidate_answer=candidate_answer,
            evidence_text=evidence_text,
        ),
        max_tokens=256,
        temperature=0.0,
        timeout_seconds=timeout_seconds,
        response_schema=LlmJudgeOutput.model_json_schema(),
    )
    try:
        resp = gateway.generate(req)
        payload = (
            resp.structured_payload
            if resp.structured_payload is not None
            else resp.raw_text
        )
        parsed = (
            LlmJudgeOutput.model_validate_json(payload)
            if isinstance(payload, str)
            else LlmJudgeOutput.model_validate(payload)
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return LlmJudgeCaseResult(
            case_id=case.case_id,
            succeeded=True,
            scores=parsed,
            latency_ms=latency_ms,
        )
    except (ModelGatewayError, ValidationError, ValueError) as exc:
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return LlmJudgeCaseResult(
            case_id=case.case_id,
            succeeded=False,
            scores=None,
            latency_ms=latency_ms,
            error=exc.__class__.__name__,
        )


def summarize_llm_judge(
    *,
    judge_model_id: str,
    results: list[LlmJudgeCaseResult],
) -> LlmJudgeSummary:
    """Aggregate advisory LLM-judge scores separately from deterministic metrics."""
    succeeded = [r for r in results if r.succeeded and r.scores is not None]
    if not succeeded:
        return LlmJudgeSummary(
            advisory_non_ground_truth=True,
            judge_model_id=judge_model_id,
            evaluated_cases=len(results),
            succeeded_cases=0,
            cases=results,
        )
    n = len(succeeded)
    return LlmJudgeSummary(
        advisory_non_ground_truth=True,
        judge_model_id=judge_model_id,
        evaluated_cases=len(results),
        succeeded_cases=n,
        mean_faithfulness=round(sum(r.scores.faithfulness_score for r in succeeded if r.scores) / n, 4),
        mean_relevance=round(sum(r.scores.relevance_score for r in succeeded if r.scores) / n, 4),
        mean_completeness=round(sum(r.scores.completeness_score for r in succeeded if r.scores) / n, 4),
        cases=results,
    )
