"""Unit tests for Task 21 temporal retrieval, contradiction detection, and precedence rules."""

from uuid import NAMESPACE_URL, UUID, uuid5

import pytest

from app.ai.evaluation.corpus_loader import build_eval_workspace
from app.ai.evaluation.schemas import EvalCaseDataset, EvalCorpusDataset
from app.core.config import Settings
from app.core.exceptions import AppError
from app.guardrails.output.validator import validate_generated_output
from app.processing.chunking.metadata_extractor import extract_typed_clinical_dates
from app.rag.context.builder import assemble_rag_context
from app.rag.context.contradictions import (
    detect_bundle_conflicts,
    filter_relevant_conflicts,
)
from app.rag.context.temporal import (
    analyze_temporal_query,
    annotate_temporal_chunks,
    select_and_order_temporal_chunks,
)
from app.rag.embeddings.adapter import DeterministicHashEmbeddingAdapter
from app.rag.generation.schemas import DraftCitation, DraftGenerationOutput
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk, RETRIEVER_VERSION
from app.rag.retrieval.planner import plan_patient_query
from app.rag.retrieval.structured import StructuredRecordItem
from app.rag.validation.citation_resolver import (
    CitationResolutionReport,
    VerifiedCitation,
)
from app.services.retrieval_service import AuthorizedRetrievalService, RetrievalBundle


def _make_chunk(
    *,
    key: str,
    doc_key: str,
    display_name: str,
    doc_type: str,
    text: str,
    report_date: str | None = None,
    measurement_date: str | None = None,
    encounter_date: str | None = None,
    doc_created_at: str | None = None,
    rrf_score: float = 0.03,
    extraction_methods: tuple[str, ...] = ("native_text",),
) -> RetrievedEvidenceChunk:
    return RetrievedEvidenceChunk(
        chunk_id=uuid5(NAMESPACE_URL, f"chunk:{key}"),
        document_id=uuid5(NAMESPACE_URL, f"doc:{doc_key}"),
        document_version_id=uuid5(NAMESPACE_URL, f"ver:{doc_key}"),
        document_type=doc_type,
        display_name=display_name,
        chunk_index=0,
        page_start=1,
        page_end=1,
        page_numbers=(1,),
        section_heading="Clinical Section",
        text=text,
        text_sha256="a" * 64,
        chunker_version="v1",
        embedding_model_id=None,
        vector_score=0.8,
        lexical_score=1.0,
        rrf_score=rrf_score,
        retrieval_sources=("vector", "lexical"),
        extraction_methods=extraction_methods,
        quality_warnings=(),
        report_date=report_date,
        measurement_date=measurement_date,
        encounter_date=encounter_date,
        document_created_at=doc_created_at,
    )


def test_typed_date_distinction_and_no_inferred_dates() -> None:
    note = (
        "DISCHARGE SUMMARY\n"
        "Encounter Date: 2026-03-04\n"
        "Collection Date: 2026-03-03\n"
        "Start Date: 2026-03-05 Metformin 500 mg.\n"
        "Discontinued: 2026-03-01 Warfarin."
    )
    typed = extract_typed_clinical_dates(note)
    assert typed["encounter_date"] == "2026-03-04"
    assert typed["measurement_date"] == "2026-03-03"
    assert typed["medication_start_date"] == "2026-03-05"
    assert typed["medication_end_date"] == "2026-03-01"

    # Must NEVER invent a date when none exists in text
    undated = extract_typed_clinical_dates("Mild fatigue reported without fever.")
    assert undated["encounter_date"] is None
    assert undated["measurement_date"] is None
    assert undated["medication_start_date"] is None
    assert undated["medication_end_date"] is None
    assert undated["report_date"] is None

    # Annotate chunks preserving distinction between document upload created_at and measurement_date
    ch = _make_chunk(
        key="c1",
        doc_key="d1",
        display_name="glucose.pdf",
        doc_type="lab_report",
        text="Collection Date: 2025-12-10\nFasting Glucose 118 mg/dL.",
    )
    rec = StructuredRecordItem(
        record_type="document_metadata",
        record_id=ch.document_id,
        timestamp="2026-01-15T10:00:00+00:00",
        status="active",
        source_kind="structured_emr_record",
        data={"document_type": "lab_report", "display_name": "glucose.pdf"},
    )
    annotated = annotate_temporal_chunks(chunks=(ch,), structured_records=(rec,))
    assert annotated[0].measurement_date == "2025-12-10"
    assert annotated[0].document_created_at == "2026-01-15"
    assert annotated[0].encounter_date is None


def test_temporal_query_analysis_and_chronological_preservation() -> None:
    assert analyze_temporal_query("What was the previous glucose measurement?").intent == "previous"
    assert analyze_temporal_query("How has fasting glucose changed over time?").intent == "trend"
    assert analyze_temporal_query("What is the latest available lab report?").intent == "latest"
    assert analyze_temporal_query("What was glucose on 2025-12-10?").intent == "point_in_time"
    assert analyze_temporal_query("Does the patient have chest pain?").intent == "none"

    c_new_1 = _make_chunk(
        key="g_new_1",
        doc_key="d_new",
        display_name="feb.pdf",
        doc_type="lab_report",
        text="Fasting Glucose 132 mg/dL on 2026-02-12.",
        measurement_date="2026-02-12",
        rrf_score=0.050,
    )
    c_new_dup = _make_chunk(
        key="g_new_2",
        doc_key="d_new2",
        display_name="feb_dup.pdf",
        doc_type="lab_report",
        text="Fasting Glucose repeated 134 mg/dL on 2026-02-12.",
        measurement_date="2026-02-12",
        rrf_score=0.048,
    )
    c_old = _make_chunk(
        key="g_old",
        doc_key="d_old",
        display_name="dec.pdf",
        doc_type="lab_report",
        text="Fasting Glucose 118 mg/dL on 2025-12-10.",
        measurement_date="2025-12-10",
        rrf_score=0.030,
    )

    trend_q = "How has fasting glucose changed?"
    selected = select_and_order_temporal_chunks(
        chunks=(c_new_1, c_new_dup, c_old),
        query_analysis=analyze_temporal_query(trend_q),
        question=trend_q,
        top_k=2,
    )
    # Even at top_k=2, both distinct measurement dates (2025-12-10 and 2026-02-12) are preserved!
    assert {ch.measurement_date for ch in selected} == {"2025-12-10", "2026-02-12"}

    prev_q = "What was the previous fasting glucose measurement?"
    prev_selected = select_and_order_temporal_chunks(
        chunks=(c_new_1, c_new_dup, c_old),
        query_analysis=analyze_temporal_query(prev_q),
        question=prev_q,
        top_k=2,
    )
    assert prev_selected[0].measurement_date == "2025-12-10"


def test_contradiction_detection_precedence_and_longitudinal_distinction() -> None:
    # 1. Genuine longitudinal trend across different measurement dates must NOT trigger a lab conflict
    lab_aug = _make_chunk(
        key="a1c_aug",
        doc_key="doc_aug",
        display_name="lab_aug.pdf",
        doc_type="lab_report",
        text="Lab Date: 2026-08-14\nHbA1c 7.8 %.",
        measurement_date="2026-08-14",
    )
    lab_nov = _make_chunk(
        key="a1c_nov",
        doc_key="doc_nov",
        display_name="lab_nov.pdf",
        doc_type="lab_report",
        text="Lab Date: 2026-11-18\nHbA1c 7.2 %.",
        measurement_date="2026-11-18",
    )
    assert detect_bundle_conflicts(chunks=(lab_aug, lab_nov)) == ()

    # 2. Same-date conflicting medication doses (with OCR newer note)
    rx = _make_chunk(
        key="rx",
        doc_key="doc_rx",
        display_name="lisinopril_rx.pdf",
        doc_type="prescription",
        text="Prescription Date: 2026-03-10\nLisinopril 10 mg orally once daily.",
        report_date="2026-03-10",
        extraction_methods=("native_text",),
    )
    ocr_note = _make_chunk(
        key="note",
        doc_key="doc_note",
        display_name="clinic_ocr.pdf",
        doc_type="progress_note",
        text="Encounter Date: 2026-03-12\nLisinopril 20 mg orally once daily.",
        encounter_date="2026-03-12",
        extraction_methods=("ocr",),
    )
    neutral_conflicts = detect_bundle_conflicts(
        chunks=(rx, ocr_note),
        precedence_mode="neutral_preserve_both",
    )
    assert len(neutral_conflicts) == 1
    assert neutral_conflicts[0].conflict_type == "medication_dosage_conflict"
    assert neutral_conflicts[0].subject == "lisinopril"
    assert len(neutral_conflicts[0].claims) == 2
    assert neutral_conflicts[0].precedence_status == "unresolved_preserve_both"

    # Even under newer_report_advisory, OCR newer note must NOT override prior prescription!
    advisory_conflicts = detect_bundle_conflicts(
        chunks=(rx, ocr_note),
        precedence_mode="newer_report_advisory",
    )
    assert advisory_conflicts[0].precedence_status == "unresolved_preserve_both"
    assert "OCR" in advisory_conflicts[0].advisory_note

    # 3. Guardrail catches silent single-sided resolution when conflict exists
    hid = uuid5(NAMESPACE_URL, "hosp")
    pid = uuid5(NAMESPACE_URL, "pat")
    bundle = RetrievalBundle(
        hospital_id=hid,
        patient_id=pid,
        plan=plan_patient_query(normalized_question="What is the patient's Lisinopril dosage?"),
        retriever_version=RETRIEVER_VERSION,
        structured_records=(),
        evidence_chunks=(rx, ocr_note),
        warnings=("conflicting_evidence_detected",),
        retrieval_ms=1.0,
        temporal_intent="none",
        detected_conflicts=neutral_conflicts,
    )
    assembled = assemble_rag_context(bundle, max_context_chars=8000)
    assert "<detected_conflict " in assembled.formatted_text
    assert 'document_created_at=""' in assembled.formatted_text
    assert 'encounter_date="2026-03-12"' in assembled.formatted_text

    # Model silently selects ONLY 20 mg with status "answered" -> guardrail promotes to conflicting_evidence
    silent_draft = DraftGenerationOutput(
        evidence_status="answered",
        answer="The patient takes Lisinopril 20 mg daily.",
        citations=[
            DraftCitation(
                chunk_id=ocr_note.chunk_id,
                document_id=ocr_note.document_id,
                document_version_id=ocr_note.document_version_id,
                page_number=1,
                quote="Lisinopril 20 mg orally once daily.",
            )
        ],
        limitations=[],
    )
    cite_report = CitationResolutionReport(
        verified_citations=[
            VerifiedCitation(
                chunk_id=ocr_note.chunk_id,
                document_id=ocr_note.document_id,
                document_version_id=ocr_note.document_version_id,
                page_number=1,
                quote="Lisinopril 20 mg orally once daily.",
                quote_hash="0" * 64,
            )
        ],
        rejected_reasons=[],
        rejected_count=0,
    )
    guarded = validate_generated_output(
        draft=silent_draft,
        bundle=bundle,
        citation_report=cite_report,
        verified_structured_refs=[],
        rejected_structured_count=0,
        inherited_limitations=list(assembled.inherited_limitations),
    )
    assert guarded.evidence_status == "conflicting_evidence"
    assert "UNRESOLVED_CONTRADICTION_DETECTED" in guarded.guardrail_flags
    assert any("10 mg" in lim and "20 mg" in lim for lim in guarded.limitations)


def test_retrieval_service_temporal_and_isolation_end_to_end() -> None:
    corpus = EvalCorpusDataset.model_validate(
        {
            "dataset_version": "unit-t21",
            "hospitals": [
                {"hospital_key": "ha", "code": "HA", "name": "Hosp A"},
                {"hospital_key": "hb", "code": "HB", "name": "Hosp B"},
            ],
            "patients": [
                {
                    "patient_key": "pa1",
                    "hospital_key": "ha",
                    "mrn": "MRN1",
                    "first_name": "Ava",
                    "last_name": "Patel",
                    "dob": "1980-04-12",
                    "sex": "female",
                }
            ],
            "documents": [
                {
                    "doc_key": "d_trop_1",
                    "patient_key": "pa1",
                    "document_type": "lab_report",
                    "display_name": "trop_init.pdf",
                    "report_date": "2026-03-12",
                    "created_at": "2026-03-12T10:00:00+00:00",
                    "pages": [
                        {
                            "page_number": 1,
                            "text": "Lab Date: 2026-03-12\nTroponin I 14 ng/L.",
                        }
                    ],
                },
                {
                    "doc_key": "d_trop_2",
                    "patient_key": "pa1",
                    "document_type": "lab_report",
                    "display_name": "trop_amend.pdf",
                    "report_date": "2026-03-12",
                    "created_at": "2026-03-13T09:00:00+00:00",
                    "pages": [
                        {
                            "page_number": 1,
                            "text": "Amended Report - Lab Date: 2026-03-12\nTroponin I 48 ng/L.",
                        }
                    ],
                },
            ],
        }
    )
    cases = EvalCaseDataset.model_validate(
        {
            "dataset_version": "unit-t21",
            "cases": [
                {
                    "case_id": "T21-U1",
                    "category": "conflicting_evidence",
                    "difficulty": "medium",
                    "request_hospital_key": "ha",
                    "target_patient_key": "pa1",
                    "query": "What was the Troponin I value on 2026-03-12?",
                    "include_structured_records": True,
                    "top_k": 4,
                    "expected_evidence": [],
                    "expected_behavior": {
                        "expected_status": "completed",
                        "expected_evidence_status": ["conflicting_evidence"],
                        "expected_answer_summary": "14 ng/L vs 48 ng/L",
                        "min_citations": 2,
                    },
                }
            ],
        }
    )
    settings = Settings(QUERY_REWRITE_ENABLED=False)
    embedder = DeterministicHashEmbeddingAdapter(dimension=settings.EMBEDDING_DIMENSION)
    workspace = build_eval_workspace(
        corpus=corpus,
        cases=cases,
        settings=settings,
        embedding_adapter=embedder,
    )
    hid_a = workspace.hospital_ids_by_key["ha"]
    hid_b = workspace.hospital_ids_by_key["hb"]
    pid = workspace.patient_ids_by_key["pa1"]

    service = AuthorizedRetrievalService(
        db=workspace.db,  # type: ignore[arg-type]
        vector_index=workspace.chroma,
        embedding_adapter=embedder,
        settings=settings,
    )
    bundle = service.retrieve_patient_context(
        hospital_id=hid_a,
        patient_id=pid,
        question="What was the Troponin I value on 2026-03-12?",
        include_structured_records=True,
    )
    assert bundle.temporal_intent == "point_in_time"
    assert "conflicting_evidence_detected" in bundle.warnings
    assert len(bundle.detected_conflicts) == 1
    assert bundle.detected_conflicts[0].conflict_type == "superseded_report_conflict"
    assert all(ch.measurement_date == "2026-03-12" for ch in bundle.evidence_chunks)
    # Cross-tenant isolation strictly returns 404
    with pytest.raises(AppError) as exc_info:
        service.retrieve_patient_context(
            hospital_id=hid_b,
            patient_id=pid,
            question="What was Troponin I?",
        )
    assert exc_info.value.status_code == 404
