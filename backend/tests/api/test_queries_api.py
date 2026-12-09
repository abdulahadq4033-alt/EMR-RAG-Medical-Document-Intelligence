"""API tests for grounded patient queries and model gateway health endpoints."""

from uuid import UUID, uuid4

from fastapi import status
from fastapi.testclient import TestClient

from app.ai.gateway import ModelRuntimeMetadata
from app.api.dependencies.auth import AuthenticatedPrincipal, require_clinical_read
from app.api.routes.queries import get_generation_service, get_model_gateway
from app.core.config import Settings
from app.main import create_app
from app.rag.validation import VerifiedCitation
from app.services.rag_generation_service import QueryExecutionResult


class _StubGenerationService:
    def execute_patient_query(
        self,
        *,
        hospital_id: UUID,
        user_id: UUID,
        patient_id: UUID,
        question: str,
        include_structured_records: bool = True,
        top_k: int = 8,
    ) -> QueryExecutionResult:
        return QueryExecutionResult(
            query_id=uuid4(),
            response_id=uuid4(),
            patient_id=patient_id,
            status="completed",
            evidence_status="answered",
            answer="The uploaded lab report documents Glucose 96 mg/dL.",
            limitations=["MedGemma 2 E4B is unverified until runtime, license, and hardware checks are completed."],
            citations=[
                VerifiedCitation(
                    chunk_id=uuid4(),
                    document_id=uuid4(),
                    document_version_id=uuid4(),
                    page_number=1,
                    quote="Glucose 96 mg/dL",
                    quote_hash="a" * 64,
                    verified=True,
                )
            ],
            structured_references=[],
            model_metadata=ModelRuntimeMetadata(
                provider="ollama",
                model_id="medgemma-2-e4b-unverified",
                model_revision="unverified",
                runtime="ollama",
                prompt_version="grounded-emr-v1",
                verified=False,
                verification_note="MedGemma 2 E4B is unverified until runtime, license, and hardware checks are completed.",
            ),
        )


class _StubModelGateway:
    def health_check(self) -> dict[str, object]:
        return {
            "available": False,
            "provider": "ollama",
            "model_id": "medgemma-2-e4b-unverified",
            "verified": False,
            "verification_note": "MedGemma 2 E4B is unverified until runtime, license, and hardware checks are completed.",
        }


def test_patient_query_and_ai_health_endpoints(unit_settings: Settings) -> None:
    app = create_app(unit_settings)
    app.dependency_overrides[require_clinical_read] = lambda: AuthenticatedPrincipal(
        user_id=uuid4(),
        hospital_id=uuid4(),
        membership_id=uuid4(),
        roles=frozenset({"doctor"}),
    )
    app.dependency_overrides[get_generation_service] = lambda: _StubGenerationService()
    app.dependency_overrides[get_model_gateway] = lambda: _StubModelGateway()
    client = TestClient(app)

    health_resp = client.get("/api/v1/ai/health")
    assert health_resp.status_code == status.HTTP_200_OK
    assert health_resp.json()["verified"] is False

    pid = uuid4()
    query_resp = client.post(
        f"/api/v1/patients/{pid}/queries",
        json={"question": "Summarize the documented glucose lab result."},
    )
    assert query_resp.status_code == status.HTTP_200_OK
    body = query_resp.json()
    assert body["status"] == "completed"
    assert body["evidence_status"] == "answered"
    assert body["model_metadata"]["verified"] is False
    assert len(body["citations"]) == 1
    assert body["citations"][0]["verified"] is True


def test_patient_query_requires_authentication(unit_settings: Settings) -> None:
    app = create_app(unit_settings)
    client = TestClient(app)
    resp = client.post(
        f"/api/v1/patients/{uuid4()}/queries",
        json={"question": "Summarize lab results"},
    )
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
