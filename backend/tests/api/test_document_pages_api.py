"""API tests for document version pages endpoints and upload enqueue resilience."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import status
from fastapi.testclient import TestClient

from app.api.dependencies.auth import AuthenticatedPrincipal, require_clinical_read
from app.api.routes.documents import get_document_service
from app.core.config import Settings
from app.core.exceptions import AppError
from app.main import create_app
from app.models.document import DocumentPage


class _StubDocumentService:
    def __init__(self, pages: list[DocumentPage]) -> None:
        self._pages = pages

    def list_version_pages(
        self, *, hospital_id: UUID, version_id: UUID
    ) -> list[DocumentPage]:
        if not self._pages:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Document version was not found.",
            )
        return self._pages

    def get_version_page(
        self, *, hospital_id: UUID, version_id: UUID, page_number: int
    ) -> DocumentPage:
        for page in self._pages:
            if page.page_number == page_number:
                return page
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RESOURCE_NOT_FOUND",
            message="Document page was not found.",
        )


def test_document_version_pages_endpoints_return_provenance_and_404(
    unit_settings: Settings,
) -> None:
    hid = uuid4()
    vid = uuid4()
    uid = uuid4()
    now = datetime.now(timezone.utc)
    sample_page = DocumentPage(
        id=uuid4(),
        hospital_id=hid,
        document_version_id=vid,
        page_number=1,
        extracted_text="Synthetic Glucose 95 mg/dL",
        extraction_method="native_text",
        pipeline_version="v1",
        char_count=26,
        replacement_char_count=0,
        ocr_confidence=None,
        quality_score=Decimal("1.0000"),
        quality_warnings=[],
        extracted_at=now,
        created_at=now,
        updated_at=now,
    )

    app = create_app(unit_settings)
    app.dependency_overrides[require_clinical_read] = lambda: AuthenticatedPrincipal(
        user_id=uid,
        hospital_id=hid,
        membership_id=uuid4(),
        roles=frozenset({"doctor"}),
    )
    app.dependency_overrides[get_document_service] = lambda: _StubDocumentService(
        [sample_page]
    )
    client = TestClient(app)

    list_resp = client.get(f"/api/v1/document-versions/{vid}/pages")
    assert list_resp.status_code == status.HTTP_200_OK
    items = list_resp.json()
    assert len(items) == 1
    assert items[0]["page_number"] == 1
    assert items[0]["extraction_method"] == "native_text"
    assert items[0]["quality_score"] == "1.0000"

    page_resp = client.get(f"/api/v1/document-versions/{vid}/pages/1")
    assert page_resp.status_code == status.HTTP_200_OK
    assert page_resp.json()["extracted_text"] == "Synthetic Glucose 95 mg/dL"

    missing_resp = client.get(f"/api/v1/document-versions/{vid}/pages/99")
    assert missing_resp.status_code == status.HTTP_404_NOT_FOUND
    assert missing_resp.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_document_version_pages_requires_authentication(
    unit_settings: Settings,
) -> None:
    app = create_app(unit_settings)
    client = TestClient(app)
    resp = client.get(f"/api/v1/document-versions/{uuid4()}/pages")
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
