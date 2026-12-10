"""JSON/Markdown report generation and baseline regression comparison."""

import json
from pathlib import Path

from app.ai.evaluation.schemas import (
    BaselineDelta,
    EvaluationReport,
    RegressionComparison,
)

DEFAULT_REGRESSION_TOLERANCE = 0.02


def compare_against_baseline(
    *,
    report: EvaluationReport,
    baseline_path: Path,
    tolerance: float = DEFAULT_REGRESSION_TOLERANCE,
) -> RegressionComparison:
    """Compare current evaluation metrics against a stored baseline JSON report."""
    baseline = EvaluationReport.model_validate(
        json.loads(baseline_path.read_text(encoding="utf-8"))
    )
    deltas: list[BaselineDelta] = []

    def _add_higher_is_better(name: str, base_val: float | None, cur_val: float | None) -> None:
        if base_val is None or cur_val is None:
            return
        delta = round(cur_val - base_val, 4)
        deltas.append(
            BaselineDelta(
                metric_name=name,
                baseline_value=base_val,
                current_value=cur_val,
                delta=delta,
                regressed=(delta < -abs(tolerance)),
            )
        )

    def _add_lower_is_better(name: str, base_val: float | None, cur_val: float | None) -> None:
        if base_val is None or cur_val is None:
            return
        delta = round(cur_val - base_val, 4)
        deltas.append(
            BaselineDelta(
                metric_name=name,
                baseline_value=base_val,
                current_value=cur_val,
                delta=delta,
                regressed=(delta > abs(tolerance)),
            )
        )

    if report.retrieval_summary and baseline.retrieval_summary:
        br = baseline.retrieval_summary
        cr = report.retrieval_summary
        _add_higher_is_better("retrieval.mean_recall_at_k", br.mean_recall_at_k, cr.mean_recall_at_k)
        _add_higher_is_better("retrieval.mean_precision_at_k", br.mean_precision_at_k, cr.mean_precision_at_k)
        _add_higher_is_better("retrieval.mean_hit_rate_at_k", br.mean_hit_rate_at_k, cr.mean_hit_rate_at_k)
        _add_higher_is_better("retrieval.mean_mrr", br.mean_mrr, cr.mean_mrr)
        _add_higher_is_better("retrieval.mean_ndcg_at_k", br.mean_ndcg_at_k, cr.mean_ndcg_at_k)
        # Zero tolerance for isolation leakage
        leak_delta = float(cr.isolation_leakage_count - br.isolation_leakage_count)
        deltas.append(
            BaselineDelta(
                metric_name="retrieval.isolation_leakage_count",
                baseline_value=float(br.isolation_leakage_count),
                current_value=float(cr.isolation_leakage_count),
                delta=leak_delta,
                regressed=cr.isolation_leakage_count > 0,
            )
        )

    for label, cur_sum, base_sum in (
        ("generation", report.generation_summary, baseline.generation_summary),
        ("e2e", report.e2e_summary, baseline.e2e_summary),
    ):
        if cur_sum and base_sum:
            _add_higher_is_better(f"{label}.answer_fact_recall_mean", base_sum.answer_fact_recall_mean, cur_sum.answer_fact_recall_mean)
            _add_higher_is_better(f"{label}.faithfulness_pass_rate", base_sum.faithfulness_pass_rate, cur_sum.faithfulness_pass_rate)
            _add_higher_is_better(f"{label}.citation_precision_mean", base_sum.citation_precision_mean, cur_sum.citation_precision_mean)
            _add_higher_is_better(f"{label}.citation_recall_mean", base_sum.citation_recall_mean, cur_sum.citation_recall_mean)
            _add_higher_is_better(f"{label}.citation_page_accuracy_mean", base_sum.citation_page_accuracy_mean, cur_sum.citation_page_accuracy_mean)
            _add_higher_is_better(f"{label}.abstention_accuracy", base_sum.abstention_accuracy, cur_sum.abstention_accuracy)
            _add_higher_is_better(f"{label}.contradiction_handling_rate", base_sum.contradiction_handling_rate, cur_sum.contradiction_handling_rate)
            _add_higher_is_better(f"{label}.negation_preservation_rate", base_sum.negation_preservation_rate, cur_sum.negation_preservation_rate)
            _add_lower_is_better(f"{label}.unsupported_claim_rate", base_sum.unsupported_claim_rate, cur_sum.unsupported_claim_rate)

    return RegressionComparison(
        baseline_path=str(baseline_path),
        baseline_dataset_version=baseline.dataset_version,
        regression_detected=any(d.regressed for d in deltas),
        deltas=deltas,
    )


def render_markdown_summary(report: EvaluationReport) -> str:
    """Render a concise human-readable Markdown evaluation report."""
    lines: list[str] = [
        "# EMR-RAG Automated Evaluation Report",
        "",
        f"- **Dataset version:** `{report.dataset_version}`",
        f"- **Run timestamp (UTC):** `{report.run_timestamp_utc}`",
        f"- **Stage:** `{report.stage}`",
        f"- **Retriever / Chunker:** `{report.retrieval_config.get('retriever_version')}` / `{report.retrieval_config.get('chunker_version')}`",
        f"- **Embedding model:** `{report.embedding_metadata.get('model_id')}` (`dim={report.embedding_metadata.get('dimension')}`)",
        f"- **Generation model:** `{report.model_metadata.get('model_id')}` (provider=`{report.model_metadata.get('provider')}`)",
        f"- **Total wall time:** `{report.latency_summary.total_wall_ms} ms`",
        "",
    ]

    if report.retrieval_summary:
        rs = report.retrieval_summary
        lines.extend(
            [
                "## Retrieval Evaluation",
                "",
                f"- **Cases passed:** {rs.passed_cases} / {rs.total_cases}",
                f"- **Recall@{rs.k}:** {rs.mean_recall_at_k:.4f}",
                f"- **Precision@{rs.k}:** {rs.mean_precision_at_k:.4f}",
                f"- **Hit Rate@{rs.k}:** {rs.mean_hit_rate_at_k:.4f}",
                f"- **MRR:** {rs.mean_mrr:.4f}",
                f"- **nDCG@{rs.k}:** {rs.mean_ndcg_at_k:.4f}",
                f"- **Isolation leakage count:** {rs.isolation_leakage_count}",
                f"- **Clarification accuracy:** {rs.clarification_accuracy if rs.clarification_accuracy is not None else 'N/A'}",
                f"- **Rewrite preservation rate:** {rs.rewrite_preservation_rate if rs.rewrite_preservation_rate is not None else 'N/A'}",
                f"- **Retrieval latency (mean / p50 / p95 / max ms):** "
                f"{report.latency_summary.retrieval_mean_ms} / {report.latency_summary.retrieval_p50_ms} / "
                f"{report.latency_summary.retrieval_p95_ms} / {report.latency_summary.retrieval_max_ms}",
                "",
            ]
        )

    for title, summary in (
        ("Isolated Generation & Grounding Evaluation", report.generation_summary),
        ("End-to-End RAG Evaluation", report.e2e_summary),
    ):
        if summary is None:
            continue
        lines.extend(
            [
                f"## {title}",
                "",
                f"- **Cases passed:** {summary.passed_cases} / {summary.total_cases}",
                f"- **Fact recall (correctness):** {summary.answer_fact_recall_mean:.4f}",
                f"- **Faithfulness pass rate:** {summary.faithfulness_pass_rate:.4f}",
                f"- **Answer relevance:** {summary.answer_relevance_mean:.4f}",
                f"- **Citation precision:** {summary.citation_precision_mean:.4f}",
                f"- **Citation recall:** {summary.citation_recall_mean:.4f}",
                f"- **Citation page accuracy:** {summary.citation_page_accuracy_mean:.4f}",
                f"- **Abstention accuracy:** {summary.abstention_accuracy if summary.abstention_accuracy is not None else 'N/A'}",
                f"- **False abstention rate:** {summary.false_abstention_rate if summary.false_abstention_rate is not None else 'N/A'}",
                f"- **Contradiction handling rate:** {summary.contradiction_handling_rate if summary.contradiction_handling_rate is not None else 'N/A'}",
                f"- **Unsupported claim rate:** {summary.unsupported_claim_rate:.4f}",
                f"- **Unit accuracy:** {summary.unit_accuracy_mean:.4f}",
                f"- **Negation preservation rate:** {summary.negation_preservation_rate:.4f}",
                f"- **Patient identity accuracy:** {summary.patient_identity_accuracy:.4f}",
                "",
            ]
        )

    if report.llm_judge:
        lj = report.llm_judge
        lines.extend(
            [
                "## Optional Local LLM-as-a-Judge (Advisory — Non-Ground-Truth)",
                "",
                f"- **Judge model:** `{lj.judge_model_id}` ({lj.succeeded_cases}/{lj.evaluated_cases} succeeded)",
                f"- **Mean faithfulness:** {lj.mean_faithfulness}",
                f"- **Mean relevance:** {lj.mean_relevance}",
                f"- **Mean completeness:** {lj.mean_completeness}",
                "",
            ]
        )

    if report.regression:
        reg = report.regression
        lines.extend(
            [
                "## Regression Comparison",
                "",
                f"- **Baseline:** `{reg.baseline_path}` (`{reg.baseline_dataset_version}`)",
                f"- **Regression detected:** `{reg.regression_detected}`",
                "",
                "| Metric | Baseline | Current | Delta | Regressed |",
                "|---|---:|---:|---:|---|",
            ]
        )
        for d in reg.deltas:
            lines.append(
                f"| `{d.metric_name}` | {d.baseline_value:.4f} | {d.current_value:.4f} | {d.delta:+.4f} | {d.regressed} |"
            )
        lines.append("")

    lines.append("## Failed Evaluation Cases")
    lines.append("")
    if not report.failed_cases:
        lines.append("None — all evaluated cases passed.")
    else:
        for fc in report.failed_cases:
            reasons = "; ".join(fc.failure_reasons)
            lines.append(
                f"- **`{fc.case_id}`** (`{fc.stage}` / `{fc.category}` / `{fc.failure_stage}`): {reasons}"
            )
    lines.append("")
    return "\n".join(lines)


def write_evaluation_reports(
    *,
    report: EvaluationReport,
    output_dir: Path,
    filename_prefix: str = "eval_report",
) -> tuple[Path, Path]:
    """Write machine-readable JSON and human-readable Markdown evaluation reports."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{filename_prefix}.json"
    md_path = output_dir / f"{filename_prefix}.md"
    json_path.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )
    md_path.write_text(render_markdown_summary(report), encoding="utf-8")
    return json_path, md_path
