"""Unit tests for Task 16 isolated evaluation runner, CLI, and failure tracing."""

import json
from pathlib import Path
import re

from app.ai.evaluation.cli import main as eval_cli_main
from app.ai.evaluation.corpus_loader import build_eval_workspace, load_eval_dataset
from app.ai.evaluation.reporter import write_evaluation_reports
from app.ai.evaluation.runner import run_evaluation
from app.ai.gateway.base import (
    GenerationRequest,
    GenerationResponse,
    ModelRuntimeMetadata,
)
from app.core.config import Settings
from app.rag.embeddings import DeterministicHashEmbeddingAdapter

_CHUNK_ATTR_RE = re.compile(
    r'<document_chunk chunk_id="([^"]+)" document_id="([^"]+)" '
    r'document_version_id="([^"]+)"[^>]*pages="([^"]+)"[^>]*>\n(.*?)\n</document_chunk>',
    re.DOTALL,
)


class _EvaluationMockGateway:
    """Deterministic local gateway stub supporting grounded draft generation & judge calls."""

    def __init__(self, *, force_hallucinate_case_query: str | None = None) -> None:
        self._force_hallucinate = force_hallucinate_case_query
        self._meta = ModelRuntimeMetadata(
            provider="ollama",
            model_id="mock-eval-model",
            model_revision="v1",
            runtime="mock",
            prompt_version="grounded-emr-v1",
            verified=True,
        )

    @property
    def metadata(self) -> ModelRuntimeMetadata:
        return self._meta

    def health_check(self) -> dict[str, object]:
        return {"available": True, "verified": True}

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        # Handle optional LLM-judge call
        if "faithfulness_score" in request.system_prompt:
            payload = {
                "faithfulness_score": 0.95,
                "relevance_score": 0.9,
                "completeness_score": 0.9,
                "rationale": "Supported by supplied chunk text.",
            }
            return GenerationResponse(
                raw_text=json.dumps(payload),
                structured_payload=payload,
                metadata=self._meta,
                latency_ms=2.0,
            )

        if self._force_hallucinate and self._force_hallucinate in request.user_prompt:
            bad_payload = {
                "evidence_status": "answered",
                "answer": "Recorded potassium is 999 mmol/L.",
                "limitations": [],
                "citations": [],
                "structured_references": [],
            }
            return GenerationResponse(
                raw_text=json.dumps(bad_payload),
                structured_payload=bad_payload,
                metadata=self._meta,
                latency_ms=2.0,
            )

        chunks = _CHUNK_ATTR_RE.findall(request.user_prompt)
        q_lower = request.user_prompt.split("Supplied Authorized Evidence", 1)[0].lower()

        if any(
            k in q_lower
            for k in ("ct scan", "echocardiogram", "numerical tsh", "colonoscopy", "ldl cholesterol", "inr value")
        ):
            payload = {
                "evidence_status": "insufficient_evidence",
                "answer": "Insufficient evidence in the supplied patient records to answer this question.",
                "limitations": ["Requested clinical record is not documented."],
                "citations": [],
                "structured_references": [],
            }
            return GenerationResponse(
                raw_text=json.dumps(payload),
                structured_payload=payload,
                metadata=self._meta,
                latency_ms=3.0,
            )

        citations = []
        snippets = []
        for cid, did, vid, pages_str, body in chunks:
            first_page = int(pages_str.split(",")[0])
            quote = body.splitlines()[-1][:180].strip()
            citations.append(
                {
                    "chunk_id": cid,
                    "document_id": did,
                    "document_version_id": vid,
                    "page_number": first_page,
                    "quote": quote,
                }
            )
            snippets.append(body.strip())

        is_conflict = "discrepancy" in q_lower or "conflict" in q_lower or "metformin dosing" in q_lower
        payload = {
            "evidence_status": "conflicting_evidence" if is_conflict else "answered",
            "answer": ("Conflicting records noted: " if is_conflict else "") + " ".join(snippets),
            "limitations": [],
            "citations": citations,
            "structured_references": [],
        }
        return GenerationResponse(
            raw_text=json.dumps(payload),
            structured_payload=payload,
            metadata=self._meta,
            latency_ms=4.0,
        )


def test_dataset_v1_and_separated_retrieval_generation_e2e_runner(
    unit_settings: Settings,
    tmp_path: Path,
) -> None:
    corpus, cases = load_eval_dataset("v1")
    assert len(cases.cases) == 30
    categories = {c.category for c in cases.cases}
    assert categories == {
        "direct_factual",
        "multi_evidence",
        "meds_labs_units",
        "temporal_trend",
        "conflicting_evidence",
        "missing_evidence_abstention",
        "negation_distinction",
        "cross_tenant_isolation",
    }

    embedder = DeterministicHashEmbeddingAdapter(dimension=unit_settings.EMBEDDING_DIMENSION)
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=unit_settings,
        embedding_adapter=embedder,
    )

    gateway = _EvaluationMockGateway()
    report = run_evaluation(
        workspace=workspace,
        settings=unit_settings,
        stage="all",
        gateway=gateway,
        with_llm_judge=True,
    )

    assert report.retrieval_summary is not None
    assert report.retrieval_summary.total_cases == 30
    assert report.retrieval_summary.isolation_leakage_count == 0
    assert report.retrieval_summary.mean_hit_rate_at_k > 0.0

    assert report.generation_summary is not None
    assert report.generation_summary.abstention_accuracy == 1.0
    assert report.generation_summary.contradiction_handling_rate == 1.0
    assert report.generation_summary.patient_identity_accuracy == 1.0
    assert report.generation_summary.citation_precision_mean == 1.0

    assert report.e2e_summary is not None
    assert report.llm_judge is not None
    assert report.llm_judge.advisory_non_ground_truth is True

    json_path, md_path = write_evaluation_reports(
        report=report,
        output_dir=tmp_path,
        filename_prefix="test_eval",
    )
    assert json_path.exists()
    assert md_path.exists()
    md_text = md_path.read_text(encoding="utf-8")
    assert "Retrieval Evaluation" in md_text
    assert "Isolated Generation & Grounding Evaluation" in md_text
    assert "Optional Local LLM-as-a-Judge" in md_text


def test_failed_cases_trace_to_case_ids_and_cli_runs_retrieval(tmp_path: Path) -> None:
    corpus, cases = load_eval_dataset("v1")
    settings = Settings(_env_file=None, APP_ENV="test")
    embedder = DeterministicHashEmbeddingAdapter(dimension=settings.EMBEDDING_DIMENSION)
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=settings,
        embedding_adapter=embedder,
    )

    bad_gw = _EvaluationMockGateway(force_hallucinate_case_query="Atorvastatin dose")
    report = run_evaluation(
        workspace=workspace,
        settings=settings,
        stage="generation",
        gateway=bad_gw,
    )
    failed_ids = {fc.case_id: fc for fc in report.failed_cases}
    assert "EVAL-FACT-002" in failed_ids
    assert failed_ids["EVAL-FACT-002"].failure_stage == "generation"
    assert "UNSUPPORTED_NUMERIC_CLAIM" in failed_ids["EVAL-FACT-002"].guardrail_flags

    rc = eval_cli_main(
        [
            "--dataset",
            "v1",
            "--stage",
            "retrieval",
            "--embedder",
            "hash",
            "--output-dir",
            str(tmp_path),
            "--prefix",
            "cli_smoke",
        ]
    )
    assert rc == 0
    assert (tmp_path / "cli_smoke.json").exists()
    assert (tmp_path / "cli_smoke.md").exists()
