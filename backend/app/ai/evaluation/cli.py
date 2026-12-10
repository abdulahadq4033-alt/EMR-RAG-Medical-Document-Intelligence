"""CLI entry point for running Task 16 automated RAG evaluations independently."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

from app.ai.evaluation.corpus_loader import build_eval_workspace, load_eval_dataset
from app.ai.evaluation.reporter import compare_against_baseline, write_evaluation_reports
from app.ai.evaluation.runner import run_evaluation
from app.ai.providers.http_providers import build_model_gateway
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.rag.embeddings.adapter import (
    DeterministicHashEmbeddingAdapter,
    EmbeddingAdapterProtocol,
    build_embedding_adapter,
)
from app.rag.reranking.cross_encoder import CrossEncoderReranker

DEFAULT_REPORTS_DIR = Path(__file__).resolve().parents[3] / "eval" / "reports"


def _select_embedding_adapter(
    mode: str,
    settings: Settings,
) -> EmbeddingAdapterProtocol:
    if mode == "hash":
        return DeterministicHashEmbeddingAdapter(dimension=settings.EMBEDDING_DIMENSION)
    return build_embedding_adapter(settings)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run isolated synthetic EMR-RAG evaluation (retrieval and/or generation)."
    )
    parser.add_argument("--dataset", default="v1", help="Dataset version folder under backend/eval/datasets/.")
    parser.add_argument(
        "--stage",
        choices=["retrieval", "generation", "e2e", "all"],
        default="retrieval",
        help="Evaluation pipeline stage(s) to execute.",
    )
    parser.add_argument(
        "--embedder",
        choices=["sentence_transformer", "hash"],
        default="sentence_transformer",
        help="Embedding adapter to use for vector indexing and retrieval.",
    )
    parser.add_argument("--top-k", type=int, default=None, help="Optional override for top-K retrieval.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_REPORTS_DIR,
        help="Directory to write JSON and Markdown evaluation reports.",
    )
    parser.add_argument(
        "--prefix",
        default=None,
        help="Optional output filename prefix (defaults to stage + UTC timestamp).",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="Optional baseline JSON report path for regression comparison.",
    )
    parser.add_argument(
        "--with-llm-judge",
        action="store_true",
        help="Run optional separated local LLM-as-a-judge scoring via ModelGateway.",
    )
    parser.add_argument(
        "--rewrite-strategy",
        choices=["original_only", "rewritten_only", "dual_rrf"],
        default=None,
        help="Optional override for Task 17 query rewrite retrieval strategy.",
    )
    parser.add_argument(
        "--retrieval-mode",
        choices=["hybrid", "dense_only", "sparse_only"],
        default=None,
        help="Optional override for Task 18 retrieval mode (dense_only vs sparse_only vs hybrid).",
    )
    parser.add_argument(
        "--rerank",
        action="store_true",
        help="Enable Task 19 cross-encoder reranking during evaluation.",
    )
    parser.add_argument(
        "--reranker-model",
        default=None,
        help="Optional cross-encoder model ID override.",
    )
    parser.add_argument(
        "--parent-child",
        action="store_true",
        help="Enable Task 20 parent-child retrieval and context expansion during evaluation.",
    )
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help="Exit non-zero if baseline comparison detects a metric regression.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    corpus, cases = load_eval_dataset(args.dataset)
    embedder = _select_embedding_adapter(args.embedder, settings)
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=settings,
        embedding_adapter=embedder,
    )
    gateway = build_model_gateway(settings) if args.stage != "retrieval" or args.with_llm_judge else None
    reranker = (
        CrossEncoderReranker(
            model_id=args.reranker_model or settings.RERANKER_MODEL_ID,
            model_revision=settings.RERANKER_MODEL_REVISION,
            device=settings.RERANKER_DEVICE,
            local_files_only=settings.RERANKER_LOCAL_FILES_ONLY,
        )
        if args.rerank
        else None
    )

    report = run_evaluation(
        workspace=workspace,
        settings=settings,
        stage=args.stage,
        gateway=gateway,
        top_k_override=args.top_k,
        with_llm_judge=args.with_llm_judge,
        rewrite_strategy=args.rewrite_strategy,
        retrieval_mode=args.retrieval_mode,
        reranker=reranker,
        rerank_enabled=args.rerank,
        parent_child_enabled=True if args.parent_child else None,
    )

    if args.baseline is not None:
        report.regression = compare_against_baseline(
            report=report,
            baseline_path=args.baseline,
        )

    prefix = args.prefix or f"eval_{args.dataset}_{args.stage}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    json_path, md_path = write_evaluation_reports(
        report=report,
        output_dir=args.output_dir,
        filename_prefix=prefix,
    )
    print(f"Wrote JSON report: {json_path}")
    print(f"Wrote Markdown summary: {md_path}")
    if report.retrieval_summary:
        rs = report.retrieval_summary
        print(
            f"Retrieval: {rs.passed_cases}/{rs.total_cases} passed | "
            f"Recall@{rs.k}={rs.mean_recall_at_k:.4f} Precision@{rs.k}={rs.mean_precision_at_k:.4f} "
            f"HitRate@{rs.k}={rs.mean_hit_rate_at_k:.4f} MRR={rs.mean_mrr:.4f} "
            f"nDCG@{rs.k}={rs.mean_ndcg_at_k:.4f} Leakage={rs.isolation_leakage_count}"
        )
    if report.generation_summary:
        gs = report.generation_summary
        print(
            f"Generation (isolated): {gs.passed_cases}/{gs.total_cases} passed | "
            f"FactRecall={gs.answer_fact_recall_mean:.4f} Faithfulness={gs.faithfulness_pass_rate:.4f} "
            f"CitePrec={gs.citation_precision_mean:.4f} CiteRec={gs.citation_recall_mean:.4f} "
            f"Abstention={gs.abstention_accuracy}"
        )
    if report.e2e_summary:
        es = report.e2e_summary
        print(
            f"E2E: {es.passed_cases}/{es.total_cases} passed | "
            f"FactRecall={es.answer_fact_recall_mean:.4f} Faithfulness={es.faithfulness_pass_rate:.4f}"
        )
    if args.fail_on_regression and report.regression and report.regression.regression_detected:
        print("Regression detected against baseline.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
