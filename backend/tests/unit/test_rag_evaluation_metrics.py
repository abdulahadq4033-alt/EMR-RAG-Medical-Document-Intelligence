"""Unit tests for Task 16 retrieval, medical, citation, and regression metrics."""

import json
from pathlib import Path
from uuid import uuid4

from app.ai.evaluation.corpus_loader import build_eval_workspace, load_eval_dataset
from app.ai.evaluation.metrics_medical import (
    canonicalize_unit,
    check_contradiction_handling,
    evaluate_citations,
    evaluate_medical_checks,
)
from app.ai.evaluation.metrics_retrieval import (
    compute_hit_rate_at_k,
    compute_mrr,
    compute_ndcg_at_k,
    compute_precision_at_k,
    compute_recall_at_k,
    score_retrieval_case,
)
from app.ai.evaluation.reporter import compare_against_baseline
from app.ai.evaluation.schemas import (
    EvaluationReport,
    RetrievalStageSummary,
)
from app.core.config import Settings
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk
from app.rag.retrieval.planner import plan_patient_query
from app.rag.validation.citation_resolver import VerifiedCitation
from app.services.retrieval_service import RetrievalBundle


def test_retrieval_metrics_exact_calculations() -> None:
    c1, c2, c3, c4 = uuid4(), uuid4(), uuid4(), uuid4()
    retrieved = [c3, c1, c4, c2]
    grades = {c1: 2, c2: 1}
    relevant = {c1, c2}

    assert compute_recall_at_k(retrieved, relevant, k=2) == 0.5
    assert compute_recall_at_k(retrieved, relevant, k=4) == 1.0
    assert compute_precision_at_k(retrieved, relevant, k=2) == 0.5
    assert compute_precision_at_k(retrieved, relevant, k=4) == 0.5
    assert compute_hit_rate_at_k(retrieved, relevant, k=1) == 0.0
    assert compute_hit_rate_at_k(retrieved, relevant, k=2) == 1.0
    assert compute_mrr(retrieved, relevant, k=4) == 0.5

    ndcg = compute_ndcg_at_k(retrieved, grades, k=4)
    assert ndcg is not None and 0.60 < ndcg < 0.70

    # Empty expected evidence returns None for IR metrics
    empty_metrics = score_retrieval_case(retrieved_ids=retrieved, relevance_grades={}, k=4)
    assert empty_metrics.recall_at_k is None
    assert empty_metrics.ndcg_at_k is None


def test_medical_deterministic_checks_units_negation_and_identity(
    unit_settings: Settings,
) -> None:
    corpus, cases = load_eval_dataset("v1")
    embedder = DeterministicHashEmbeddingAdapter(dimension=unit_settings.EMBEDDING_DIMENSION)
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=unit_settings,
        embedding_adapter=embedder,
    )

    assert canonicalize_unit("ug") == "mcg"
    assert canonicalize_unit("mg / dL") == "mg/dl"

    case_med = next(c for c in cases.cases if c.case_id == "EVAL-MED-003")
    doc_id = workspace.doc_ids_by_key["doc_p03_lab_01"]
    ver_id = next(v.id for v in workspace.versions_by_id.values() if v.document_id == doc_id)
    ch = workspace.chunks_by_doc_key["doc_p03_lab_01"][0]
    bundle = RetrievalBundle(
        hospital_id=workspace.hospital_ids_by_key["hosp_south"],
        patient_id=workspace.patient_ids_by_key["pat_south_01"],
        plan=plan_patient_query(normalized_question=case_med.query),
        retriever_version="hybrid-rrf-v1",
        structured_records=(),
        evidence_chunks=(
            RetrievedEvidenceChunk(
                chunk_id=ch.id,
                document_id=doc_id,
                document_version_id=ver_id,
                document_type="lab_report",
                display_name="p03.pdf",
                chunk_index=0,
                page_start=1,
                page_end=1,
                page_numbers=(1,),
                section_heading=None,
                text=ch.text,
                text_sha256=ch.text_sha256,
                chunker_version="v1",
                embedding_model_id=embedder.metadata.model_id,
                vector_score=0.9,
                lexical_score=1.0,
                rrf_score=0.03,
                retrieval_sources=("vector",),
                extraction_methods=("native_text",),
                quality_warnings=(),
            ),
        ),
        warnings=(),
        retrieval_ms=1.0,
    )
    cite = VerifiedCitation(
        chunk_id=ch.id,
        document_id=doc_id,
        document_version_id=ver_id,
        page_number=1,
        quote="TSH: 8.4 mIU/L",
        quote_hash="a" * 64,
        verified=True,
    )

    good = evaluate_medical_checks(
        case=case_med,
        answer="TSH is 8.4 mIU/L, Free T4 is 0.8 ng/dL, and Levothyroxine 75 mcg once daily is documented.",
        citations=[cite],
        guardrail_flags=[],
        bundle=bundle,
        workspace=workspace,
    )
    assert good.fact_recall == 1.0
    assert good.unit_accuracy == 1.0
    assert good.patient_identity_correct is True
    assert good.faithfulness_passed is True

    # Unit error (75 mg instead of 75 mcg) and cross-patient leak ("SynthPatientOne") must fail
    bad_unit = evaluate_medical_checks(
        case=case_med,
        answer="TSH is 8.4 mIU/L, Free T4 is 0.8 ng/dL, and Levothyroxine 75 mg is documented for SynthPatientOne.",
        citations=[cite],
        guardrail_flags=[],
        bundle=bundle,
        workspace=workspace,
    )
    assert bad_unit.unit_accuracy < 1.0
    assert bad_unit.patient_identity_correct is False
    assert bad_unit.faithfulness_passed is False

    # Negation preservation check
    case_neg = next(c for c in cases.cases if c.case_id == "EVAL-NEG-002")
    neg_ok = evaluate_medical_checks(
        case=case_neg,
        answer="The patient denies chest pain and denies dyspnea.",
        citations=[cite],
        guardrail_flags=[],
        bundle=bundle,
        workspace=workspace,
    )
    assert neg_ok.negation_preserved is True

    neg_flipped = evaluate_medical_checks(
        case=case_neg,
        answer="The patient has chest pain and dyspnea.",
        citations=[cite],
        guardrail_flags=[],
        bundle=bundle,
        workspace=workspace,
    )
    assert neg_flipped.negation_preserved is False
    assert "denied_chest_pain" in neg_flipped.negation_violations


def test_citation_contradiction_and_baseline_regression(
    unit_settings: Settings,
    tmp_path: Path,
) -> None:
    corpus, cases = load_eval_dataset("v1")
    embedder = DeterministicHashEmbeddingAdapter(dimension=unit_settings.EMBEDDING_DIMENSION)
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=unit_settings,
        embedding_adapter=embedder,
    )
    case_conf = next(c for c in cases.cases if c.case_id == "EVAL-CONF-001")
    rx_id = workspace.doc_ids_by_key["doc_p01_rx_01"]
    disc_id = workspace.doc_ids_by_key["doc_p01_disc_01"]
    rx_ver = next(v.id for v in workspace.versions_by_id.values() if v.document_id == rx_id)
    disc_ver = next(v.id for v in workspace.versions_by_id.values() if v.document_id == disc_id)
    rx_ch = workspace.chunks_by_doc_key["doc_p01_rx_01"][0]
    disc_ch = workspace.chunks_by_doc_key["doc_p01_disc_01"][1]

    cites = [
        VerifiedCitation(
            chunk_id=rx_ch.id,
            document_id=rx_id,
            document_version_id=rx_ver,
            page_number=1,
            quote="Metformin 500 mg orally twice daily",
            quote_hash="1" * 64,
            verified=True,
        ),
        VerifiedCitation(
            chunk_id=disc_ch.id,
            document_id=disc_id,
            document_version_id=disc_ver,
            page_number=2,
            quote="Metformin 1000 mg orally twice daily",
            quote_hash="2" * 64,
            verified=True,
        ),
    ]
    c_metrics = evaluate_citations(
        case=case_conf,
        verified_citations=cites,
        rejected_count=0,
        workspace=workspace,
    )
    assert c_metrics.citation_precision == 1.0
    assert c_metrics.citation_page_accuracy == 1.0
    assert round(c_metrics.citation_recall or 0.0, 2) == 0.67

    med_conf = evaluate_medical_checks(
        case=case_conf,
        answer="Conflicting dosages: prescription lists Metformin 500 mg twice daily whereas discharge lists Metformin 1000 mg twice daily.",
        citations=cites,
        guardrail_flags=[],
        bundle=None,
        workspace=workspace,
    )
    assert (
        check_contradiction_handling(
            case=case_conf,
            actual_evidence_status="conflicting_evidence",
            answer="Conflicting dosages: 500 mg vs 1000 mg.",
            limitations=[],
            medical_checks=med_conf,
        )
        is True
    )

    baseline_report = EvaluationReport(
        dataset_version="synth-emr-eval-v1.0.0",
        run_timestamp_utc="2026-12-10T00:00:00Z",
        stage="retrieval",
        retrieval_config={},
        embedding_metadata={},
        model_metadata={},
        retrieval_summary=RetrievalStageSummary(
            total_cases=30,
            passed_cases=28,
            failed_cases=2,
            k=8,
            mean_recall_at_k=0.92,
            mean_precision_at_k=0.40,
            mean_hit_rate_at_k=0.95,
            mean_mrr=0.88,
            mean_ndcg_at_k=0.90,
            isolation_leakage_count=0,
        ),
    )
    baseline_path = tmp_path / "baseline.json"
    baseline_path.write_text(
        json.dumps(baseline_report.model_dump(mode="json")), encoding="utf-8"
    )

    regressed_report = baseline_report.model_copy(
        update={
            "retrieval_summary": baseline_report.retrieval_summary.model_copy(  # type: ignore[union-attr]
                update={"mean_recall_at_k": 0.75, "isolation_leakage_count": 1}
            )
        }
    )
    reg = compare_against_baseline(report=regressed_report, baseline_path=baseline_path)
    assert reg.regression_detected is True
    assert any(d.metric_name == "retrieval.mean_recall_at_k" and d.regressed for d in reg.deltas)
    assert any(
        d.metric_name == "retrieval.isolation_leakage_count" and d.regressed
        for d in reg.deltas
    )
