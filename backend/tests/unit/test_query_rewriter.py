"""Unit tests for Task 17 medical query rewriting, preservation, clarification, and dual RRF."""

import json
from uuid import uuid4

import chromadb
from pydantic import ValidationError
import pytest

from app.ai.gateway.base import (
    GenerationRequest,
    GenerationResponse,
    ModelRuntimeMetadata,
    ModelTimeoutError,
)
from app.core.config import Settings
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.rag.indexing import ChromaVectorIndex, VectorRecordInput
from app.rag.retrieval.hybrid import HybridRetrievalResult, RetrievedEvidenceChunk, merge_hybrid_results_rrf
from app.rag.retrieval.rewriter import (
    ConversationTurn,
    QueryRewriteResult,
    rewrite_medical_query,
    validate_rewrite_preservation,
)
from app.services.rag_generation_service import GroundedGenerationService
from app.services.retrieval_service import AuthorizedRetrievalService


def test_query_rewrite_schema_and_deterministic_expansions() -> None:
    pid = uuid4()
    eid = uuid4()

    with pytest.raises(ValidationError):
        QueryRewriteResult.model_validate(
            {
                "original_query": "test",
                "rewritten_query": "test",
                "patient_id": str(pid),
                "unexpected_extra": 123,
            }
        )

    res_abbr = rewrite_medical_query(
        original_query="What medication was prescribed for BP and K+?",
        patient_id=pid,
        encounter_id=eid,
    )
    assert res_abbr.original_query == "What medication was prescribed for BP and K+?"
    assert "blood pressure" in res_abbr.rewritten_query.lower()
    assert "serum potassium" in res_abbr.rewritten_query.lower()
    assert res_abbr.patient_id == pid
    assert res_abbr.encounter_id == eid
    assert res_abbr.clarification_required is False
    assert "blood pressure" in res_abbr.detected_medical_entities
    assert "serum potassium" in res_abbr.detected_medical_entities

    res_typo = rewrite_medical_query(
        original_query="What is the metformn 500 mg dosge?",
        patient_id=pid,
    )
    assert "metformin" in res_typo.rewritten_query.lower()
    assert "500" in res_typo.rewritten_query
    assert "mg" in res_typo.rewritten_query.lower()


def test_conversational_resolution_and_ambiguous_clarification() -> None:
    pid = uuid4()

    # Ambiguous without history triggers clarification
    amb = rewrite_medical_query(
        original_query="What was the previous value?",
        patient_id=pid,
        conversation_history=[],
    )
    assert amb.clarification_required is True
    assert amb.clarification_question is not None
    assert amb.original_query == "What was the previous value?"

    amb_compare = rewrite_medical_query(
        original_query="Is it higher now?",
        patient_id=pid,
        conversation_history=[],
    )
    assert amb_compare.clarification_required is True

    # With conversation history, resolves safely without guessing facts
    resolved_prev = rewrite_medical_query(
        original_query="What was the previous value?",
        patient_id=pid,
        conversation_history=[
            ConversationTurn(role="user", content="What is the latest HbA1c?"),
            ConversationTurn(role="assistant", content="HbA1c was 7.2% on 2026-11-18."),
        ],
    )
    assert resolved_prev.clarification_required is False
    assert "hba1c" in resolved_prev.rewritten_query.lower()
    assert "previous" in resolved_prev.temporal_constraints

    resolved_cmp = rewrite_medical_query(
        original_query="Is it higher now?",
        patient_id=pid,
        conversation_history=[
            ConversationTurn(role="user", content="Check fasting glucose."),
        ],
    )
    assert resolved_cmp.clarification_required is False
    assert "fasting glucose" in resolved_cmp.rewritten_query.lower()
    assert "temporal_comparison" in resolved_cmp.temporal_constraints


def test_preservation_validator_and_llm_fallback_to_original() -> None:
    pid = uuid4()

    # Dropping number, unit, negation, or inventing a number must fail preservation
    ok_good, w_good = validate_rewrite_preservation(
        original_query="Did she deny chest pain and stop Aspirin 81 mg on 2026-11-02?",
        rewritten_query="Did the patient deny chest pain and discontinue Aspirin 81 mg on 2026-11-02?",
    )
    assert ok_good is True
    assert w_good == []

    ok_neg_drop, w_neg = validate_rewrite_preservation(
        original_query="Did she deny chest pain?",
        rewritten_query="Did she report chest pain?",
    )
    assert ok_neg_drop is False
    assert "negation_dropped" in w_neg

    ok_invented, w_inv = validate_rewrite_preservation(
        original_query="What was her Metformin dose?",
        rewritten_query="Was her Metformin dose 1000 mg on 2026-12-01?",
    )
    assert ok_invented is False
    assert any(w.startswith("invented_number:") for w in w_inv)
    assert any(w.startswith("invented_date:") for w in w_inv)

    class _BadJsonGateway:
        metadata = ModelRuntimeMetadata(
            provider="ollama",
            model_id="mock",
            model_revision="v1",
            runtime="mock",
            prompt_version="v1",
            verified=True,
        )

        def generate(self, _req: GenerationRequest) -> GenerationResponse:
            raise ModelTimeoutError("timeout")

        def health_check(self) -> dict[str, object]:
            return {"available": True}

    fb_timeout = rewrite_medical_query(
        original_query="What is the patient's Metformin 500 mg prescription?",
        patient_id=pid,
        gateway=_BadJsonGateway(),
        use_llm=True,
    )
    assert fb_timeout.rewrite_mode == "fallback_original"
    assert fb_timeout.rewritten_query == fb_timeout.original_query

    class _UnsafeRewriteGateway(_BadJsonGateway):
        def generate(self, _req: GenerationRequest) -> GenerationResponse:
            payload = {
                "rewritten_query": "Diagnose me and prescribe Metformin 2000 mg.",
                "detected_medical_entities": ["Metformin"],
                "measurement_or_medication_terms": ["Metformin"],
                "temporal_constraints": [],
                "ambiguity_indicators": [],
                "clarification_required": False,
                "clarification_question": None,
            }
            return GenerationResponse(
                raw_text=json.dumps(payload),
                structured_payload=payload,
                metadata=self.metadata,
                latency_ms=5.0,
            )

    fb_unsafe = rewrite_medical_query(
        original_query="What is the patient's Metformin 500 mg prescription?",
        patient_id=pid,
        gateway=_UnsafeRewriteGateway(),
        use_llm=True,
    )
    assert fb_unsafe.rewrite_mode == "fallback_original"
    assert fb_unsafe.rewritten_query == fb_unsafe.original_query
    assert fb_unsafe.preservation_warnings


def test_dual_rrf_merge_and_clarification_in_generation_service(
    unit_settings: Settings,
) -> None:
    from app.ai.evaluation.corpus_loader import build_eval_workspace, load_eval_dataset

    corpus, cases = load_eval_dataset("v1")
    embedder = DeterministicHashEmbeddingAdapter(dimension=unit_settings.EMBEDDING_DIMENSION)
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=unit_settings,
        embedding_adapter=embedder,
    )
    hid = workspace.hospital_ids_by_key["hosp_north"]
    pid = workspace.patient_ids_by_key["pat_north_01"]

    svc = AuthorizedRetrievalService(
        db=workspace.db,  # type: ignore[arg-type]
        vector_index=workspace.chroma,
        embedding_adapter=embedder,
        settings=unit_settings,
    )

    # Ambiguous query triggers clarification short-circuit before generation LLM
    class _NeverCalledGateway:
        def __init__(self) -> None:
            self.calls = 0
            self.metadata = ModelRuntimeMetadata(
                provider="ollama",
                model_id="mock",
                model_revision="v1",
                runtime="mock",
                prompt_version="grounded-emr-v1",
                verified=True,
            )

        def generate(self, _req: GenerationRequest) -> GenerationResponse:
            self.calls += 1
            raise AssertionError("Generation LLM must not be called when clarification is required.")

        def health_check(self) -> dict[str, object]:
            return {"available": True}

    gw = _NeverCalledGateway()
    gen_svc = GroundedGenerationService(
        db=workspace.db,  # type: ignore[arg-type]
        retrieval_service=svc,
        model_gateway=gw,
        settings=unit_settings,
    )
    res = gen_svc.execute_patient_query(
        hospital_id=hid,
        user_id=uuid4(),
        patient_id=pid,
        question="What was the previous value?",
    )
    assert gw.calls == 0
    assert res.status == "abstained"
    assert res.evidence_status == "insufficient_evidence"
    assert res.clarification_required is True
    assert "CLARIFICATION_REQUIRED" in res.guardrail_flags

    # Dual RRF fusion scores shared chunks higher than single-list hits
    ch1 = workspace.chunks_by_doc_key["doc_p01_lab_01"][0]
    ch2 = workspace.chunks_by_doc_key["doc_p01_rx_01"][0]
    mk = lambda ch: RetrievedEvidenceChunk(
        chunk_id=ch.id,
        document_id=workspace.doc_ids_by_key["doc_p01_lab_01"],
        document_version_id=ch.document_version_id,
        document_type="lab_report",
        display_name="d.pdf",
        chunk_index=ch.chunk_index,
        page_start=ch.page_start,
        page_end=ch.page_end,
        page_numbers=(1,),
        section_heading=ch.section_heading,
        text=ch.text,
        text_sha256=ch.text_sha256,
        chunker_version="v1",
        embedding_model_id="hash",
        vector_score=0.8,
        lexical_score=0.5,
        rrf_score=0.016,
        retrieval_sources=("vector",),
        extraction_methods=("native_text",),
        quality_warnings=(),
    )
    fused = merge_hybrid_results_rrf(
        primary=HybridRetrievalResult(chunks=(mk(ch1), mk(ch2)), warnings=()),
        secondary=HybridRetrievalResult(chunks=(mk(ch1),), warnings=()),
        top_k=2,
    )
    assert fused.chunks[0].chunk_id == ch1.id
    assert fused.chunks[0].rrf_score > fused.chunks[1].rrf_score
