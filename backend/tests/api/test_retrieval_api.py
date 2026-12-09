"""API tests for authorized patient-scoped retrieval endpoint."""

from uuid import UUID, uuid4

from fastapi import status
from fastapi.testclient import TestClient

from app.api.dependencies.auth import AuthenticatedPrincipal, require_clinical_read
from app.api.routes.retrieval import get_retrieval_service
from app.core.config import Settings
from app.core.exceptions import AppError
from app.main import create_app
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk
from app.rag.retrieval.planner import QueryPlan
from app.rag.retrieval.structured import StructuredRecordItem
from app.services.retrieval_service import RetrievalBundle


class _StubRetrievalService:
    def __init__(self, allowed_patient_id: UUID) -> None:
        self.allowed_patient_id = allowed_patient_id

    def retrieve_patient_context(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        question: str,
        include_structured_records: bool = True,
        top_k: int = 8,
        document_id: UUID | None = None,
    ) -> RetrievalBundle:
        if patient_id != self.allowed_patient_id:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Patient record was not found.",
            )
        return RetrievalBundle(
            hospital_id=hospital_id,
            patient_id=patient_id,
            plan=QueryPlan(
                task_type="lab_result_summary",
                normalized_question=question,
                search_terms=("glucose",),
                retrieve_structured=include_structured_records,
                retrieve_unstructured=True,
                preferred_document_types=("lab_report",),
            ),
            retriever_version="hybrid-rrf-v1",
            structured_records=(
                StructuredRecordItem(
                    record_type="patient",
                    record_id=patient_id,
                    timestamp="2026-12-09T10:00:00+00:00",
                    status="active",
                    source_kind="structured_emr_record",
                    data={"medical_record_number": "MRN-001"},
                ),
            ),
            evidence_chunks=(
                RetrievedEvidenceChunk(
                    chunk_id=uuid4(),
                    document_id=uuid4(),
                    document_version_id=uuid4(),
                    document_type="lab_report",
                    display_name="lab.pdf",
                    chunk_index=0,
                    page_start=1,
                    page_end=1,
                    page_numbers=(1,),
                    section_heading="LABS",
                    text="Glucose 99 mg/dL",
                    text_sha256="a" * 64,
                    chunker_version="v1",
                    embedding_model_id="deterministic-hash-v1",
                    vector_score=0.92,
                    lexical_score=1.0,
                    rrf_score=0.032787,
                    retrieval_sources=("vector", "lexical"),
                    extraction_methods=("native_text",),
                    quality_warnings=(),
                ),
            ),
            warnings=(),
            retrieval_ms=4.2,
        )


def test_retrieve_endpoint_returns_evidence_without_answer_and_enforces_scope(
    unit_settings: Settings,
) -> None:
    hid = uuid4()
    pid = uuid4()
    app = create_app(unit_settings)
    app.dependency_overrides[require_clinical_read] = lambda: AuthenticatedPrincipal(
        user_id=uuid4(),
        hospital_id=hid,
        membership_id=uuid4(),
        roles=frozenset({"doctor"}),
    )
    app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrievalService(pid)
    client = TestClient(app)

    ok_resp = client.post(
        f"/api/v1/patients/{pid}/retrieve",
        json={"question": "Summarize glucose lab results"},
    )
    assert ok_resp.status_code == status.HTTP_200_OK
    body = ok_resp.json()
    assert body["task_type"] == "lab_result_summary"
    assert body["retriever_version"] == "hybrid-rrf-v1"
    assert len(body["structured_records"]) == 1
    assert len(body["evidence_chunks"]) == 1
    assert "answer" not in body

    deny_resp = client.post(
        f"/api/v1/patients/{uuid4()}/retrieve",
        json={"question": "Summarize glucose lab results"},
    )
    assert deny_resp.status_code == status.HTTP_404_NOT_FOUND


def test_retrieve_endpoint_requires_authentication(unit_settings: Settings) -> None:
    app = create_app(unit_settings)
    client = TestClient(app)
    resp = client.post(
        f"/api/v1/patients/{uuid4()}/retrieve",
        json={"question": "Summarize glucose lab results"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
