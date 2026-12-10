"""Automated synthetic RAG evaluation framework (Task 16)."""

from app.ai.evaluation.corpus_loader import (
    EvalWorkspace,
    build_eval_workspace,
    build_oracle_retrieval_bundle,
    load_eval_dataset,
)
from app.ai.evaluation.reporter import (
    compare_against_baseline,
    render_markdown_summary,
    write_evaluation_reports,
)
from app.ai.evaluation.runner import (
    evaluate_generation_or_e2e,
    evaluate_retrieval_stage,
    run_evaluation,
)
from app.ai.evaluation.schemas import (
    EvalCase,
    EvalCaseDataset,
    EvalCorpusDataset,
    EvaluationReport,
)

__all__ = [
    "EvalCase",
    "EvalCaseDataset",
    "EvalCorpusDataset",
    "EvalWorkspace",
    "EvaluationReport",
    "build_eval_workspace",
    "build_oracle_retrieval_bundle",
    "compare_against_baseline",
    "evaluate_generation_or_e2e",
    "evaluate_retrieval_stage",
    "load_eval_dataset",
    "render_markdown_summary",
    "run_evaluation",
    "write_evaluation_reports",
]
