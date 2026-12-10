"""Unit tests for Task 18 BM25 sparse retrieval, hybrid RRF modes, exact terms, and security."""

from uuid import uuid4

import pytest

from app.ai.evaluation.corpus_loader import build_eval_workspace, load_eval_dataset
from app.core.config import Settings
from app.core.exceptions import AppError
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.rag.retrieval.planner import plan_patient_query
from app.rag.retrieval.sparse import BM25Scorer, SparseDocumentEntry, tokenize_clinical_sparse
from app.services.retrieval_service import AuthorizedRetrievalService
from app.services.vector_index_service import ValidatedChunkCandidate


def test_clinical_sparse_tokenizer_preserves_numbers_units_and_identifiers() -> None:
    tokens = tokenize_clinical_sparse(
        "p01_baseline_metabolic_panel_2026_08_10.pdf BP 128/78 mmHg ALT 24 U/L K+ 4.3 mmol/L HbA1c 6.7%"
    )
    assert "128/78" in tokens
    assert "mmhg" in tokens
    assert "alt" in tokens
    assert "24" in tokens
    assert "u/l" in tokens
    assert "k+" in tokens
    assert "4.3" in tokens
    assert "mmol/l" in tokens
    assert "hba1c" in tokens
    assert "6.7" in tokens
    assert "%" in tokens
    # Filename identifier and split subtokens are both indexed
    assert "p01_baseline_metabolic_panel_2026_08_10.pdf" in tokens
    assert "metabolic" in tokens
    assert "panel" in tokens


def test_bm25_idf_ranks_rare_exact_clinical_term_above_common_words() -> None:
    from collections import Counter

    def _entry(idx: int, text: str) -> SparseDocumentEntry:
        cid = uuid4()
        cand = ValidatedChunkCandidate(
            chunk_id=cid,
            hospital_id=uuid4(),
            patient_id=uuid4(),
            document_id=uuid4(),
            document_version_id=uuid4(),
            document_type="lab_report",
            display_name="panel.pdf",
            chunk_index=idx,
            page_start=1,
            page_end=1,
            section_heading=None,
            text=text,
            text_sha256="a" * 64,
            chunker_version="v1",
            embedding_model_id=None,
            vector_score=0.0,
            distance=1.0,
            page_numbers=(1,),
            chunk_metadata={},
        )
        toks = tokenize_clinical_sparse(text)
        return SparseDocumentEntry(
            candidate=cand,
            term_freqs=Counter(toks),
            doc_length=len(toks),
            document_type="lab_report",
        )

    e_common1 = _entry(0, "August 2026 baseline panel Fasting Glucose 112 mg/dL HbA1c 6.7%")
    e_common2 = _entry(1, "August 2026 baseline panel Lipid profile cholesterol")
    e_rare_alt = _entry(2, "August 2026 baseline panel ALT 24 U/L hepatic enzymes")

    scorer = BM25Scorer([e_common1, e_common2, e_rare_alt])
    assert scorer.idf("alt") > scorer.idf("baseline")
    ranked = scorer.score_query(tokenize_clinical_sparse("What was ALT in August 2026 baseline panel?"))
    assert ranked[0][0].chunk_id == e_rare_alt.candidate.chunk_id


def test_exact_terms_modes_archived_exclusion_and_isolation(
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
    pid_p2 = workspace.patient_ids_by_key["pat_north_02"]

    svc = AuthorizedRetrievalService(
        db=workspace.db,  # type: ignore[arg-type]
        vector_index=workspace.chroma,
        embedding_adapter=embedder,
        settings=unit_settings,
    )

    # 1. Exact lab acronym ("ALT"), exact ratio ("128/78"), section heading, and filename match
    for query, expected_snippet in (
        ("What was the ALT value in U/L?", "ALT | 24 | U/L"),
        ("What was the 128/78 mmHg reading?", "128/78 mmHg"),
        ("Show ELECTROLYTES AND HEPATIC PANEL", "ELECTROLYTES AND HEPATIC PANEL"),
        ("Retrieve p01_outpatient_prescription_2026_08_12", "Atorvastatin 20 mg"),
    ):
        sparse_bundle = svc.retrieve_patient_context(
            hospital_id=hid_north,
            patient_id=pid_p1,
            question=query,
            include_structured_records=False,
            top_k=3,
            retrieval_mode="sparse_only",
        )
        assert sparse_bundle.evidence_chunks
        assert expected_snippet in sparse_bundle.evidence_chunks[0].text
        assert sparse_bundle.evidence_chunks[0].retrieval_sources == ("lexical",)

    # 2. Dense-only vs sparse-only vs hybrid mode separation
    dense_bundle = svc.retrieve_patient_context(
        hospital_id=hid_north,
        patient_id=pid_p1,
        question="Summarize HbA1c and Fasting Glucose",
        include_structured_records=False,
        top_k=3,
        retrieval_mode="dense_only",
    )
    assert dense_bundle.retrieval_mode == "dense_only"
    assert dense_bundle.evidence_chunks
    assert all(c.retrieval_sources == ("vector",) for c in dense_bundle.evidence_chunks)

    hybrid_bundle = svc.retrieve_patient_context(
        hospital_id=hid_north,
        patient_id=pid_p1,
        question="Summarize HbA1c and Fasting Glucose",
        include_structured_records=False,
        top_k=3,
        retrieval_mode="hybrid",
    )
    assert hybrid_bundle.retrieval_mode == "hybrid"
    assert any(
        set(c.retrieval_sources) == {"vector", "lexical"}
        for c in hybrid_bundle.evidence_chunks
    )

    # 3. Document metadata filter restricts BM25 results strictly to that document
    rx_doc_id = workspace.doc_ids_by_key["doc_p01_rx_01"]
    scoped_bundle = svc.retrieve_patient_context(
        hospital_id=hid_north,
        patient_id=pid_p1,
        question="Metformin dosage",
        include_structured_records=False,
        top_k=5,
        document_id=rx_doc_id,
        retrieval_mode="sparse_only",
    )
    assert scoped_bundle.evidence_chunks
    assert all(c.document_id == rx_doc_id for c in scoped_bundle.evidence_chunks)

    # 4. Archived document or failed version must never reappear in sparse BM25 retrieval
    doc_obj = workspace.documents_by_id[rx_doc_id]
    orig_status = doc_obj.status
    try:
        doc_obj.status = "archived"
        archived_bundle = svc.retrieve_patient_context(
            hospital_id=hid_north,
            patient_id=pid_p1,
            question="Atorvastatin 20 mg",
            include_structured_records=False,
            top_k=5,
            retrieval_mode="sparse_only",
        )
        assert all(c.document_id != rx_doc_id for c in archived_bundle.evidence_chunks)
    finally:
        doc_obj.status = orig_status

    # 5. Cross-tenant and cross-patient isolation remain intact in sparse_only and hybrid modes
    with pytest.raises(AppError) as cross_err:
        svc.retrieve_patient_context(
            hospital_id=hid_south,
            patient_id=pid_p1,
            question="Metformin",
            retrieval_mode="sparse_only",
        )
    assert cross_err.value.status_code == 404

    p2_bundle = svc.retrieve_patient_context(
        hospital_id=hid_north,
        patient_id=pid_p2,
        question="Metformin Atorvastatin",
        include_structured_records=False,
        retrieval_mode="sparse_only",
    )
    assert all("Atorvastatin" not in c.text for c in p2_bundle.evidence_chunks)
