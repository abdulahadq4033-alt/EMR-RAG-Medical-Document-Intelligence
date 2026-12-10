"""Unit tests for Task 20 parent-child retrieval, contextual metadata, and table preservation."""

from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest

from app.ai.evaluation.corpus_loader import build_eval_workspace
from app.ai.evaluation.schemas import EvalCaseDataset, EvalCorpusDataset
from app.core.config import Settings
from app.core.exceptions import AppError
from app.processing.chunking.chunker import StructureAwareChunker
from app.processing.chunking.metadata_extractor import (
    extract_chunk_contextual_metadata,
    extract_explicit_report_date,
)
from app.rag.context.builder import assemble_rag_context
from app.rag.context.parent_child import (
    PARENT_CHILD_RETRIEVER_VERSION,
    ParentChildRetriever,
    child_span_uuid,
    split_parent_text_into_child_texts,
)
from app.rag.context.table_parser import (
    parse_clinical_tables,
    validate_table_row_completeness,
)
from app.rag.embeddings.adapter import DeterministicHashEmbeddingAdapter
from app.rag.generation.schemas import DraftCitation, DraftGenerationOutput
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk, RETRIEVER_VERSION
from app.rag.retrieval.planner import QueryPlan, plan_patient_query
from app.rag.validation.citation_resolver import ServerCitationResolver
from app.services.retrieval_service import AuthorizedRetrievalService, RetrievalBundle


def test_explicit_report_date_and_contextual_metadata_no_hallucination() -> None:
    text_with_date = (
        "## Comprehensive Metabolic Panel\n"
        "Report Date: 2026-03-01\n"
        "HbA1c 7.4 % and Ferritin 18 ng/mL with Metformin 1000 mg orally twice daily."
    )
    assert extract_explicit_report_date(text_with_date) == "2026-03-01"

    meta = extract_chunk_contextual_metadata(
        text=text_with_date,
        section_heading="## Comprehensive Metabolic Panel",
        document_type="lab_report",
        document_id="doc-123",
        document_version_id="ver-456",
        page_numbers=(1,),
        encounter_id="enc-789",
    )
    assert meta["report_date"] == "2026-03-01"
    assert meta["document_type"] == "lab_report"
    assert meta["encounter_id"] == "enc-789"
    assert meta["section_heading"] == "## Comprehensive Metabolic Panel"
    assert meta["page_numbers"] == [1]
    assert meta["parent_document_id"] == "doc-123"
    assert meta["document_version_id"] == "ver-456"
    assert "Metformin" in meta["medical_entities"]
    assert "HbA1c" in meta["medical_entities"]

    # Must return None rather than inventing a date when no explicit date is present.
    assert extract_explicit_report_date("Patient reports mild fatigue without fever.") is None
    assert extract_explicit_report_date("Specimen Date: 2026-03-15") == "2026-03-15"


def test_table_parser_and_completeness_validation() -> None:
    complete_table = (
        "| Test Name | Result Value | Unit | Reference Range | Date |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| Ferritin | 18 | ng/mL | 30-400 | 2026-03-01 |\n"
        "| Vitamin D 25-OH | 16 | ng/mL | 30-100 | 2026-03-01 |"
    )
    rows = parse_clinical_tables(complete_table)
    assert len(rows) == 2
    assert rows[0].test_name == "Ferritin"
    assert rows[0].value == "18"
    assert rows[0].unit == "ng/mL"
    assert rows[0].reference_range == "30-400"
    assert rows[0].date_context == "2026-03-01"

    ok_res = validate_table_row_completeness(complete_table)
    assert ok_res.has_table is True
    assert ok_res.is_complete is True
    assert ok_res.missing_reasons == ()

    # Missing unit and missing test label must fail deterministic completeness check.
    incomplete_table = (
        "| Test Name | Result Value | Unit |\n"
        "| --- | --- | --- |\n"
        "| Ferritin | 18 | |\n"
        "| | 16 | ng/mL |"
    )
    bad_res = validate_table_row_completeness(incomplete_table)
    assert bad_res.has_table is True
    assert bad_res.is_complete is False
    assert any("missing_unit" in reason for reason in bad_res.missing_reasons)
    assert any("missing_test_label" in reason for reason in bad_res.missing_reasons)


def test_context_builder_surfaces_metadata_and_table_completeness_warning() -> None:
    hid = uuid5(NAMESPACE_URL, "hosp-test")
    pid = uuid5(NAMESPACE_URL, "pat-test")
    cid = uuid5(NAMESPACE_URL, "chunk-incomplete-table")
    chunk = RetrievedEvidenceChunk(
        chunk_id=cid,
        document_id=uuid5(NAMESPACE_URL, "doc-test"),
        document_version_id=uuid5(NAMESPACE_URL, "ver-test"),
        document_type="lab_report",
        display_name="incomplete_labs.pdf",
        chunk_index=0,
        page_start=1,
        page_end=1,
        page_numbers=(1,),
        section_heading="## Labs",
        text="| Test Name | Result Value | Unit |\n| --- | --- | --- |\n| Ferritin | 18 | |",
        text_sha256="0" * 64,
        chunker_version="struct-chunk-v1",
        embedding_model_id=None,
        vector_score=0.9,
        lexical_score=0.5,
        rrf_score=0.9,
        retrieval_sources=("parent_child",),
        extraction_methods=("native_text",),
        quality_warnings=(),
        report_date="2026-03-01",
        medical_entities=("Ferritin",),
    )
    bundle = RetrievalBundle(
        hospital_id=hid,
        patient_id=pid,
        plan=plan_patient_query(
            normalized_question="What is Ferritin?",
            include_structured_records=False,
        ),
        retriever_version=PARENT_CHILD_RETRIEVER_VERSION,
        structured_records=(),
        evidence_chunks=(chunk,),
        warnings=(),
        retrieval_ms=1.0,
    )
    assembled = assemble_rag_context(bundle, max_context_chars=4000)
    assert 'report_date="2026-03-01"' in assembled.formatted_text
    assert 'entities="Ferritin"' in assembled.formatted_text
    assert any("incomplete_labs.pdf" in w for w in assembled.inherited_limitations)


def test_split_parent_text_into_child_texts_preserves_table_headers() -> None:
    parent_id = uuid5(NAMESPACE_URL, "parent-chunk-1")
    assert child_span_uuid(parent_id, 0) != child_span_uuid(parent_id, 1)
    assert child_span_uuid(parent_id, 0) == child_span_uuid(parent_id, 0)

    long_table = "\n".join(
        [
            "| Test Name | Result Value | Unit | Reference Range | Date |",
            "| --- | --- | --- | --- | --- |",
            "| Sodium | 139 | mmol/L | 136-145 | 2026-03-01 |",
            "| Potassium | 4.3 | mmol/L | 3.5-5.1 | 2026-03-01 |",
            "| Chloride | 102 | mmol/L | 98-107 | 2026-03-01 |",
            "| Bicarbonate | 25 | mmol/L | 22-29 | 2026-03-01 |",
            "| ALT | 26 | U/L | 7-56 | 2026-03-01 |",
            "| Triglycerides | 168 | mg/dL | <150 | 2026-03-01 |",
            "| Ferritin | 18 | ng/mL | 30-400 | 2026-03-01 |",
        ]
    )
    children = split_parent_text_into_child_texts(
        long_table,
        section_heading="## Metabolic & Lipid Table",
        report_date="2026-03-01",
        child_max_chars=260,
        child_overlap_chars=40,
    )
    assert len(children) >= 2
    for ch in children:
        assert "| Test Name | Result Value | Unit |" in ch
    assert any("Ferritin | 18 | ng/mL" in ch for ch in children)


def _build_minimal_parent_child_workspace():
    corpus = EvalCorpusDataset.model_validate(
        {
            "dataset_version": "unit-t20-pc",
            "hospitals": [
                {"hospital_key": "hosp_a", "code": "HA", "name": "Hospital A"},
                {"hospital_key": "hosp_b", "code": "HB", "name": "Hospital B"},
            ],
            "patients": [
                {
                    "patient_key": "pat_a1",
                    "hospital_key": "hosp_a",
                    "mrn": "MRN-A1",
                    "first_name": "Ava",
                    "last_name": "Patel",
                    "dob": "1980-04-12",
                    "sex": "female",
                },
                {
                    "patient_key": "pat_a2",
                    "hospital_key": "hosp_a",
                    "mrn": "MRN-A2",
                    "first_name": "Liam",
                    "last_name": "Smith",
                    "dob": "1975-09-01",
                    "sex": "male",
                },
            ],
            "documents": [
                {
                    "doc_key": "doc_a1_panel",
                    "patient_key": "pat_a1",
                    "document_type": "lab_report",
                    "display_name": "ava_panel.pdf",
                    "report_date": "2026-03-01",
                    "pages": [
                        {
                            "page_number": 1,
                            "text": (
                                "OUTPATIENT REPORT - Report Date: 2026-03-01\n\n"
                                "## Clinical Context\n"
                                "Patient presents for routine preventive follow-up without acute chest pain, "
                                "shortness of breath, edema, orthopnea, dizziness, syncope, or constitutional symptoms.\n\n"
                                "## Comprehensive Lab Table\n"
                                "| Test Name | Result Value | Unit | Reference Range | Date |\n"
                                "| --- | --- | --- | --- | --- |\n"
                                "| Sodium | 139 | mmol/L | 136-145 | 2026-03-01 |\n"
                                "| Potassium | 4.3 | mmol/L | 3.5-5.1 | 2026-03-01 |\n"
                                "| Chloride | 102 | mmol/L | 98-107 | 2026-03-01 |\n"
                                "| Ferritin | 18 | ng/mL | 30-400 | 2026-03-01 |\n"
                                "| Vitamin D 25-OH | 16 | ng/mL | 30-100 | 2026-03-01 |"
                            ),
                        }
                    ],
                },
                {
                    "doc_key": "doc_a2_panel",
                    "patient_key": "pat_a2",
                    "document_type": "lab_report",
                    "display_name": "liam_panel.pdf",
                    "report_date": "2026-03-02",
                    "pages": [
                        {
                            "page_number": 1,
                            "text": (
                                "OUTPATIENT REPORT - Report Date: 2026-03-02\n\n"
                                "## Comprehensive Lab Table\n"
                                "| Test Name | Result Value | Unit | Reference Range | Date |\n"
                                "| --- | --- | --- | --- | --- |\n"
                                "| Ferritin | 215 | ng/mL | 30-400 | 2026-03-02 |"
                            ),
                        }
                    ],
                },
            ],
        }
    )
    settings = Settings(QUERY_REWRITE_ENABLED=False, PARENT_CHILD_RETRIEVAL_ENABLED=True)
    embedder = DeterministicHashEmbeddingAdapter(dimension=settings.EMBEDDING_DIMENSION)
    cases = EvalCaseDataset.model_validate(
        {
            "dataset_version": "unit-t20-pc",
            "cases": [
                {
                    "case_id": "UNIT-PC-1",
                    "category": "meds_labs_units",
                    "difficulty": "medium",
                    "request_hospital_key": "hosp_a",
                    "target_patient_key": "pat_a1",
                    "query": "What was Ava's Ferritin value and unit?",
                    "include_structured_records": False,
                    "top_k": 3,
                    "expected_evidence": [
                        {
                            "doc_key": "doc_a1_panel",
                            "page_number": 1,
                            "quote_anchor": "| Ferritin | 18 | ng/mL | 30-400 | 2026-03-01 |",
                            "relevance_grade": 2,
                        }
                    ],
                    "expected_behavior": {
                        "expected_status": "completed",
                        "expected_evidence_status": ["answered"],
                        "expected_answer_summary": "Ferritin was 18 ng/mL.",
                        "min_citations": 1,
                    },
                }
            ],
        }
    )
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=settings,
        embedding_adapter=embedder,
    )
    return workspace, settings, embedder


def test_parent_child_retriever_expands_to_authorized_parent_and_resolves_page_citations() -> None:
    workspace, settings, embedder = _build_minimal_parent_child_workspace()
    hid_a = workspace.hospital_ids_by_key["hosp_a"]
    hid_b = workspace.hospital_ids_by_key["hosp_b"]
    pat_a1 = workspace.patient_ids_by_key["pat_a1"]
    pat_a2 = workspace.patient_ids_by_key["pat_a2"]

    service = AuthorizedRetrievalService(
        db=workspace.db,  # type: ignore[arg-type]
        vector_index=workspace.chroma,
        embedding_adapter=embedder,
        settings=settings,
    )

    # Default (Task 20 off override) uses flat hybrid retriever
    flat_bundle = service.retrieve_patient_context(
        hospital_id=hid_a,
        patient_id=pat_a1,
        question="What was Ava's Ferritin value and unit?",
        include_structured_records=False,
        parent_child_enabled=False,
    )
    assert flat_bundle.retriever_version == RETRIEVER_VERSION

    # Parent-child retrieval active
    pc_bundle = service.retrieve_patient_context(
        hospital_id=hid_a,
        patient_id=pat_a1,
        question="What was Ava's Ferritin value and unit?",
        include_structured_records=False,
        parent_child_enabled=True,
    )
    assert pc_bundle.retriever_version == PARENT_CHILD_RETRIEVER_VERSION
    assert len(pc_bundle.evidence_chunks) >= 1
    top_chunk = pc_bundle.evidence_chunks[0]
    assert "parent_child" in top_chunk.retrieval_sources
    assert top_chunk.report_date == "2026-03-01"
    assert "Ferritin" in top_chunk.medical_entities
    assert "| Ferritin | 18 | ng/mL |" in top_chunk.text
    assert all(
        ch.document_id != workspace.doc_ids_by_key["doc_a2_panel"]
        for ch in pc_bundle.evidence_chunks
    )

    # Page-specific citation verification still works end-to-end on the expanded parent chunk.
    draft = DraftGenerationOutput(
        evidence_status="answered",
        answer="Ava Patel's Ferritin was 18 ng/mL on 2026-03-01.",
        citations=[
            DraftCitation(
                chunk_id=str(top_chunk.chunk_id),
                document_id=str(top_chunk.document_id),
                document_version_id=str(top_chunk.document_version_id),
                page_number=1,
                quote="| Ferritin | 18 | ng/mL | 30-400 | 2026-03-01 |",
            )
        ],
        limitations=[],
    )
    resolved = ServerCitationResolver(
        db=workspace.db  # type: ignore[arg-type]
    ).resolve_and_verify(
        hospital_id=hid_a,
        patient_id=pat_a1,
        proposed_citations=draft.citations,
        bundle=pc_bundle,
    )
    assert resolved.rejected_count == 0
    assert len(resolved.verified_citations) == 1
    assert resolved.verified_citations[0].page_number == 1
    assert resolved.verified_citations[0].document_id == top_chunk.document_id

    # Cross-tenant isolation: querying pat_a1 under hosp_b must raise 404.
    with pytest.raises(AppError) as exc_info:
        service.retrieve_patient_context(
            hospital_id=hid_b,
            patient_id=pat_a1,
            question="What was Ferritin?",
            parent_child_enabled=True,
        )
    assert exc_info.value.status_code == 404

    # Cross-patient isolation: querying pat_a2 returns Liam's 215 ng/mL, never Ava's 18 ng/mL.
    a2_bundle = service.retrieve_patient_context(
        hospital_id=hid_a,
        patient_id=pat_a2,
        question="What was Ferritin?",
        include_structured_records=False,
        parent_child_enabled=True,
    )
    assert len(a2_bundle.evidence_chunks) == 1
    assert "215" in a2_bundle.evidence_chunks[0].text
    assert "18" not in a2_bundle.evidence_chunks[0].text
