"""Integration tests for Task 08 document_pages RLS, worker extraction, and API."""

from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pymupdf
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.database.connection import SessionLocal
from app.database.seed import run_seed
from app.main import create_app
from app.models import DocumentPage, Hospital, User
from app.processing.pdf.extractor import PdfPageExtractor
from app.services.object_storage import MinioObjectStorage
from app.workers.ingestion import DocumentIngestionProcessor


def _build_synthetic_multipage_pdf(label: str) -> bytes:
    doc = pymupdf.open()
    try:
        for idx in (1, 2):
            page = doc.new_page()
            page.insert_text(
                (72, 72),
                f"Synthetic EMR Clinical Record {label} Page {idx}: Glucose 102 mg/dL, HbA1c 5.9%.",
            )
        return doc.tobytes()
    finally:
        doc.close()


@pytest.mark.integration
def test_worker_extracts_pages_idempotently_with_rls_and_tenant_isolation() -> None:
    settings = get_settings()
    run_seed(settings)
    storage = MinioObjectStorage(settings)
    admin_engine = create_engine(settings.alembic_database_url)

    created_patient_ids: list[str] = []
    created_doc_ids: list[str] = []
    created_object_keys: list[str] = []

    try:
        with Session(admin_engine) as admin_db:
            hosp_a = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-A")
            ).scalar_one()
            records_a = admin_db.execute(
                select(User.id).where(
                    User.email == "synthetic.records.north@emr-seed.invalid"
                )
            ).scalar_one()
            hosp_b = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-B")
            ).scalar_one()
            doc_b = admin_db.execute(
                select(User.id).where(
                    User.email == "synthetic.doctor.south@emr-seed.invalid"
                )
            ).scalar_one()

        token_a = create_access_token(
            user_id=records_a, hospital_id=hosp_a, settings=settings
        )
        token_b = create_access_token(
            user_id=doc_b, hospital_id=hosp_b, settings=settings
        )
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}

        app = create_app(settings)
        client = TestClient(app)

        patient_resp = client.post(
            "/api/v1/patients",
            headers=headers_a,
            json={
                "medical_record_number": f"EXT-A-{uuid4().hex[:8]}",
                "first_name": "Synthetic",
                "last_name": "ExtractPatient",
                "date_of_birth": "1980-03-10",
                "sex": "female",
            },
        )
        assert patient_resp.status_code == 201
        patient_id = patient_resp.json()["id"]
        created_patient_ids.append(patient_id)

        pdf_bytes = _build_synthetic_multipage_pdf(uuid4().hex[:6])
        upload_resp = client.post(
            f"/api/v1/patients/{patient_id}/documents",
            headers=headers_a,
            data={"document_type": "lab_report", "display_name": "extract_test.pdf"},
            files={"file": ("extract_test.pdf", pdf_bytes, "application/pdf")},
        )
        assert upload_resp.status_code == 202
        body = upload_resp.json()
        doc_id = body["document_id"]
        version_id = body["document_version_id"]
        job_id = body["processing_job_id"]
        created_doc_ids.append(doc_id)

        with Session(admin_engine) as admin_db:
            obj_key = admin_db.execute(
                text("SELECT object_key FROM document_versions WHERE id = :vid"),
                {"vid": version_id},
            ).scalar_one()
            created_object_keys.append(obj_key)

        # Execute worker processor using non-superuser emr_app session
        extractor = PdfPageExtractor(settings=settings)
        with SessionLocal() as app_db:
            processor = DocumentIngestionProcessor(
                db=app_db,
                storage=storage,
                extractor=extractor,
            )
            outcome_1 = processor.process_job(
                hospital_id=hosp_a, job_id=UUID(job_id)
            )
            assert outcome_1.status == "completed"
            assert outcome_1.pages_extracted == 2

            # Idempotent re-execution must not duplicate document_pages
            outcome_2 = processor.process_job(
                hospital_id=hosp_a, job_id=UUID(job_id)
            )
            assert outcome_2.skipped_already_completed is True
            assert outcome_2.pages_extracted == 2

        with Session(admin_engine) as admin_db:
            page_count = len(
                admin_db.execute(
                    select(DocumentPage).where(
                        DocumentPage.document_version_id == UUID(version_id)
                    )
                )
                .scalars()
                .all()
            )
            assert page_count == 2

        # Authorized tenant reads extracted pages
        pages_resp = client.get(
            f"/api/v1/document-versions/{version_id}/pages",
            headers=headers_a,
        )
        assert pages_resp.status_code == 200
        pages_json = pages_resp.json()
        assert [p["page_number"] for p in pages_json] == [1, 2]
        assert pages_json[0]["extraction_method"] == "native_text"

        page2_resp = client.get(
            f"/api/v1/document-versions/{version_id}/pages/2",
            headers=headers_a,
        )
        assert page2_resp.status_code == 200
        assert "Page 2" in page2_resp.json()["extracted_text"]

        # Cross-tenant user receives 404 on pages endpoints
        assert (
            client.get(
                f"/api/v1/document-versions/{version_id}/pages",
                headers=headers_b,
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/document-versions/{version_id}/pages/1",
                headers=headers_b,
            ).status_code
            == 404
        )
    finally:
        for key in created_object_keys:
            storage.delete_object(object_key=key)
        with admin_engine.begin() as conn:
            if created_doc_ids:
                conn.execute(
                    text(
                        "DELETE FROM document_pages WHERE document_version_id IN "
                        "(SELECT id FROM document_versions WHERE document_id = ANY(:dids))"
                    ),
                    {"dids": created_doc_ids},
                )
                conn.execute(
                    text(
                        "DELETE FROM processing_jobs WHERE document_version_id IN "
                        "(SELECT id FROM document_versions WHERE document_id = ANY(:dids))"
                    ),
                    {"dids": created_doc_ids},
                )
                conn.execute(
                    text("DELETE FROM document_versions WHERE document_id = ANY(:dids)"),
                    {"dids": created_doc_ids},
                )
                conn.execute(
                    text("DELETE FROM documents WHERE id = ANY(:dids)"),
                    {"dids": created_doc_ids},
                )
            if created_patient_ids:
                conn.execute(
                    text("DELETE FROM patients WHERE id = ANY(:pids)"),
                    {"pids": created_patient_ids},
                )
        admin_engine.dispose()
