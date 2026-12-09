"""API tests for canonical document version chunks endpoint."""

from uuid import UUID, uuid4

from fastapi import status
from fastapi.testclient import TestClient

from app.api.dependencies.auth import AuthenticatedPrincipal, require_clinical_read
from app.api.routes.documents import get_document_service
from app.core.config import Settings
from app.core.exceptions import AppError
from app.main import create_app
from app.models.document import DocumentChunk, DocumentChunkPage


class _StubChunkDocumentService:
    def __init__(self, chunks: list[DocumentChunk]) -> None:
        self._chunks = chunks

    def list_version_chunks(
        self, *, hospital_id: UUID, version_id: UUID
    ) -> list[DocumentChunk]:
        if not self._chunks:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Document version was not found.",
            )
        return self._chunks


def test_list_document_version_chunks_returns_provenance_and_model_versions(
    unit_settings: Settings,
) -> None:
    hid = uuid4()
    vid = uuid4()
    chunk_id = uuid4()
    page1_id = uuid4()
    page2_id = uuid4()

    chunk = DocumentChunk(
        id=chunk_id,
        hospital_id=hid,
        document_version_id=vid,
        chunk_index=0,
        text="LABORATORY RESULTS\nGlucose 96 mg/dL",
        text_sha256="c" * 64,
        page_start=1,
        page_end=2,
        char_offset_start=0,
        char_offset_end=35,
        section_heading="LABORATORY RESULTS",
        chunker_version="v1",
        embedding_model_id="BAAI/bge-small-en-v1.5",
        embedding_model_revision="main",
        embedding_dimension=384,
        embedding_preprocessing_version="v1",
        chunk_metadata={"has_table": False},
        page_links=[
            DocumentChunkPage(
                id=uuid4(),
                hospital_id=hid,
                document_chunk_id=chunk_id,
                document_page_id=page1_id,
                page_number=1,
                char_offset_start=0,
                char_offset_end=18,
            ),
            DocumentChunkPage(
                id=uuid4(),
                hospital_id=hid,
                document_chunk_id=chunk_id,
                document_page_id=page2_id,
                page_number=2,
                char_offset_start=0,
                char_offset_end=16,
            ),
        ],
    )

    app = create_app(unit_settings)
    app.dependency_overrides[require_clinical_read] = lambda: AuthenticatedPrincipal(
        user_id=uuid4(),
        hospital_id=hid,
        membership_id=uuid4(),
        roles=frozenset({"doctor"}),
    )
    app.dependency_overrides[get_document_service] = lambda: _StubChunkDocumentService(
        [chunk]
    )
    client = TestClient(app)

    resp = client.get(f"/api/v1/document-versions/{vid}/chunks")
    assert resp.status_code == status.HTTP_200_OK
    payload = resp.json()
    assert len(payload) == 1
    assert payload[0]["chunker_version"] == "v1"
    assert payload[0]["embedding_model_id"] == "BAAI/bge-small-en-v1.5"
    assert payload[0]["page_start"] == 1
    assert payload[0]["page_end"] == 2
    assert [link["page_number"] for link in payload[0]["page_links"]] == [1, 2]


def test_list_document_version_chunks_requires_authentication(
    unit_settings: Settings,
) -> None:
    app = create_app(unit_settings)
    client = TestClient(app)
    resp = client.get(f"/api/v1/document-versions/{uuid4()}/chunks")
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
