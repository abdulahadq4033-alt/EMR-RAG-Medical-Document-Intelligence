"""Unit tests for Task 19 cross-encoder reranking, provenance preservation, and fallback."""

from uuid import uuid4

import pytest

from app.ai.evaluation.corpus_loader import build_eval_workspace, load_eval_dataset
from app.core.config import Settings
from app.core.exceptions import AppError
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.rag.reranking import (
    CrossEncoderReranker,
    DeterministicTestReranker,
    RerankerMetadata,
    RerankerUnavailableError,
    build_reranker,
    rerank_evidence_chunks,
)
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk
from app.services.retrieval_service import AuthorizedRetrievalService


def test_reranker_disabled_by_default_and_preserves_provenance(
    unit_settings: Settings,
) -> None:
    assert unit_settings.RERANKER_ENABLED is False
    assert build_reranker(unit_settings) is None

    c1 = RetrievedEvidenceChunk(
        chunk_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        document_type="lab_report",
        display_name="lab_a.pdf",
        chunk_index=0,
        page_start=1,
        page_end=2,
        page_numbers=(1, 2),
        section_heading="GENERAL",
        text="Routine intake note without specific potassium measurements.",
        text_sha256="a" * 64,
        chunker_version="v1",
        embedding_model_id="bge-small",
        vector_score=0.91,
        lexical_score=0.40,
        rrf_score=0.032,
        retrieval_sources=("vector", "lexical"),
        extraction_methods=("native_text",),
        quality_warnings=(),
    )
    c2 = RetrievedEvidenceChunk(
        chunk_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        document_type="lab_report",
        display_name="lab_b.pdf",
        chunk_index=1,
        page_start=2,
        page_end=2,
        page_numbers=(2,),
        section_heading="ELECTROLYTES",
        text="Serum Potassium 4.3 mmol/L documented on page 2.",
        text_sha256="b" * 64,
        chunker_version="v1",
        embedding_model_id="bge-small",
        vector_score=0.70,
        lexical_score=0.90,
        rrf_score=0.025,
        retrieval_sources=("vector", "lexical"),
        extraction_methods=("ocr",),
        quality_warnings=("ocr_fallback_used",),
    )

    reranker = DeterministicTestReranker()
    reranked, warnings, did_rerank = rerank_evidence_chunks(
        query="Serum Potassium mmol/L",
        chunks=[c1, c2],
        reranker=reranker,
        top_k=2,
    )
    assert did_rerank is True
    assert warnings == ()
    assert reranked[0].chunk_id == c2.chunk_id
    assert reranked[0].rerank_score is not None
    assert reranked[0].rerank_score > (reranked[1].rerank_score or 0.0)
    # All provenance and original retrieval scores remain intact
    assert reranked[0].document_id == c2.document_id
    assert reranked[0].document_version_id == c2.document_version_id
    assert reranked[0].page_numbers == (2,)
    assert reranked[0].text_sha256 == "b" * 64
    assert reranked[0].extraction_methods == ("ocr",)
    assert reranked[0].quality_warnings == ("ocr_fallback_used",)
    assert reranked[0].rrf_score == 0.025


def test_reranker_outage_falls_back_to_rrf_order_safely() -> None:
    unavailable = CrossEncoderReranker(
        model_id="nonexistent/local-reranker-missing",
        local_files_only=True,
    )
    assert unavailable.health_check() is False

    class _BrokenReranker:
        metadata = RerankerMetadata(model_id="broken", model_revision="v1", device="cpu")

        def score_pairs(self, _q, _p):
            raise RerankerUnavailableError("Inference error")

        def health_check(self) -> bool:
            return False

    c1 = RetrievedEvidenceChunk(
        chunk_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        document_type="lab_report",
        display_name="a.pdf",
        chunk_index=0,
        page_start=1,
        page_end=1,
        page_numbers=(1,),
        section_heading=None,
        text="First RRF chunk",
        text_sha256="a" * 64,
        chunker_version="v1",
        embedding_model_id=None,
        vector_score=0.9,
        lexical_score=0.9,
        rrf_score=0.032,
        retrieval_sources=("vector",),
        extraction_methods=("native_text",),
        quality_warnings=(),
    )
    fallback_chunks, warnings, did_rerank = rerank_evidence_chunks(
        query="glucose",
        chunks=[c1],
        reranker=_BrokenReranker(),
        top_k=1,
    )
    assert did_rerank is False
    assert "reranker_unavailable" in warnings
    assert fallback_chunks == (c1,)


def test_retrieval_service_reranking_toggle_and_isolation(
    unit_settings: Settings,
) -> None:
    corpus, cases = load_eval_dataset("v2")
    embedder = DeterministicHashEmbeddingAdapter(dimension=unit_settings.EMBEDDING_DIMENSION)
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=unit_settings,
        embedding_adapter=embedder,
    )
    hid_north = workspace.hospital_ids_by_key["hosp_north"]
    hid_south = workspace.hospital_ids_by_key["hosp_south"]
    pid_p1 = workspace.patient_ids_by_key["pat_north_01"]

    svc = AuthorizedRetrievalService(
        db=workspace.db,  # type: ignore[arg-type]
        vector_index=workspace.chroma,
        embedding_adapter=embedder,
        settings=unit_settings,
        reranker=DeterministicTestReranker(),
    )

    off_bundle = svc.retrieve_patient_context(
        hospital_id=hid_north,
        patient_id=pid_p1,
        question="Serum Potassium 4.3 mmol/L",
        include_structured_records=False,
        top_k=3,
        rerank_enabled=False,
    )
    assert off_bundle.reranked is False
    assert off_bundle.reranker_model_id is None
    assert all(c.rerank_score is None for c in off_bundle.evidence_chunks)

    on_bundle = svc.retrieve_patient_context(
        hospital_id=hid_north,
        patient_id=pid_p1,
        question="Serum Potassium 4.3 mmol/L",
        include_structured_records=False,
        top_k=3,
        rerank_enabled=True,
    )
    assert on_bundle.reranked is True
    assert on_bundle.reranker_model_id == "deterministic-test-reranker-v1"
    assert on_bundle.evidence_chunks
    assert all(c.rerank_score is not None for c in on_bundle.evidence_chunks)

    # Cross-tenant request fails with 404 before reranking
    with pytest.raises(AppError) as err:
        svc.retrieve_patient_context(
            hospital_id=hid_south,
            patient_id=pid_p1,
            question="Serum Potassium",
            rerank_enabled=True,
        )
    assert err.value.status_code == 404
