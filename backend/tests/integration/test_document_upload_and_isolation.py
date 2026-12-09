"""Integration tests for PDF upload, MinIO storage, validation, and tenant isolation."""

from uuid import uuid4

from fastapi.testclient import TestClient
import pymupdf
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.database.seed import run_seed
from app.main import create_app
from app.models import Hospital, User
from app.services.object_storage import MinioObjectStorage


def _build_synthetic_pdf(label: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), f"Synthetic Clinical Document: {label}")
    try:
        return doc.tobytes()
    finally:
        doc.close()


@pytest.mark.integration
def test_pdf_upload_minio_persistence_and_cross_tenant_denial() -> None:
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
            hosp_b = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-B")
            ).scalar_one()
            records_a = admin_db.execute(
                select(User.id).where(
                    User.email == "synthetic.records.north@emr-seed.invalid"
                )
            ).scalar_one()
            nurse_a = admin_db.execute(
                select(User.id).where(
                    User.email == "synthetic.nurse.north@emr-seed.invalid"
                )
            ).scalar_one()
            doc_b = admin_db.execute(
                select(User.id).where(
                    User.email == "synthetic.doctor.south@emr-seed.invalid"
                )
            ).scalar_one()

        token_records_a = create_access_token(
            user_id=records_a, hospital_id=hosp_a, settings=settings
        )
        token_nurse_a = create_access_token(
            user_id=nurse_a, hospital_id=hosp_a, settings=settings
        )
        token_doc_b = create_access_token(
            user_id=doc_b, hospital_id=hosp_b, settings=settings
        )

        app = create_app(settings)
        client = TestClient(app)

        headers_records_a = {"Authorization": f"Bearer {token_records_a}"}
        headers_nurse_a = {"Authorization": f"Bearer {token_nurse_a}"}
        headers_b = {"Authorization": f"Bearer {token_doc_b}"}

        # Create one patient in Hospital A and one in Hospital B
        p_a_resp = client.post(
            "/api/v1/patients",
            headers=headers_records_a,
            json={
                "medical_record_number": f"DOC-A-{uuid4().hex[:8]}",
                "first_name": "Synthetic",
                "last_name": "DocPatientA",
                "date_of_birth": "1982-01-15",
                "sex": "female",
            },
        )
        assert p_a_resp.status_code == 201
        patient_a_id = p_a_resp.json()["id"]
        created_patient_ids.append(patient_a_id)

        p_b_resp = client.post(
            "/api/v1/patients",
            headers=headers_b,
            json={
                "medical_record_number": f"DOC-B-{uuid4().hex[:8]}",
                "first_name": "Synthetic",
                "last_name": "DocPatientB",
                "date_of_birth": "1979-07-04",
                "sex": "male",
            },
        )
        assert p_b_resp.status_code == 201
        patient_b_id = p_b_resp.json()["id"]
        created_patient_ids.append(patient_b_id)

        pdf_bytes = _build_synthetic_pdf(f"lab-{uuid4().hex[:6]}")

        # 1. Nurse cannot upload documents (403), though can read
        nurse_upload = client.post(
            f"/api/v1/patients/{patient_a_id}/documents",
            headers=headers_nurse_a,
            data={"document_type": "lab_report"},
            files={"file": ("client_name.pdf", pdf_bytes, "application/pdf")},
        )
        assert nurse_upload.status_code == 403

        # 2. Malformed signature rejected (415)
        bad_sig = client.post(
            f"/api/v1/patients/{patient_a_id}/documents",
            headers=headers_records_a,
            data={"document_type": "lab_report"},
            files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")},
        )
        assert bad_sig.status_code == 415

        # 3. Authorized upload succeeds (202 Accepted) and stores object in MinIO
        upload_a = client.post(
            f"/api/v1/patients/{patient_a_id}/documents",
            headers=headers_records_a,
            data={
                "document_type": "lab_report",
                "display_name": r"..\..\unsafe\panel.pdf",
            },
            files={"file": ("raw_upload.pdf", pdf_bytes, "application/pdf")},
        )
        assert upload_a.status_code == 202
        body_a = upload_a.json()
        assert body_a["status"] == "queued"
        doc_a_id = body_a["document_id"]
        version_a_id = body_a["document_version_id"]
        job_a_id = body_a["processing_job_id"]
        created_doc_ids.append(doc_a_id)

        with Session(admin_engine) as admin_db:
            obj_key = admin_db.execute(
                text("SELECT object_key FROM document_versions WHERE id = :vid"),
                {"vid": version_a_id},
            ).scalar_one()
            created_object_keys.append(obj_key)
            assert "raw_upload.pdf" not in obj_key
            assert obj_key.startswith(f"tenants/{hosp_a}/patients/{patient_a_id}/")
            # Confirm object actually exists in private MinIO bucket
            stat = storage._client.stat_object(settings.MINIO_BUCKET, obj_key)
            assert stat.size == len(pdf_bytes)

        # 4. Metadata & version endpoints omit object_key and return sanitized name
        doc_meta = client.get(f"/api/v1/documents/{doc_a_id}", headers=headers_nurse_a)
        assert doc_meta.status_code == 200
        assert doc_meta.json()["display_name"] == "panel.pdf"

        versions_resp = client.get(
            f"/api/v1/documents/{doc_a_id}/versions", headers=headers_nurse_a
        )
        assert versions_resp.status_code == 200
        assert len(versions_resp.json()) == 1
        assert "object_key" not in versions_resp.json()[0]
        assert versions_resp.json()[0]["page_count"] == 1

        job_resp = client.get(
            f"/api/v1/processing-jobs/{job_a_id}", headers=headers_nurse_a
        )
        assert job_resp.status_code == 200
        assert job_resp.json()["status"] == "queued"

        # 5. Duplicate upload for same patient in same hospital returns 409
        dup_resp = client.post(
            f"/api/v1/patients/{patient_a_id}/documents",
            headers=headers_records_a,
            data={"document_type": "lab_report"},
            files={"file": ("dup.pdf", pdf_bytes, "application/pdf")},
        )
        assert dup_resp.status_code == 409

        # 6. Same PDF bytes uploaded for a different hospital's patient succeeds
        upload_b = client.post(
            f"/api/v1/patients/{patient_b_id}/documents",
            headers=headers_b,
            data={"document_type": "lab_report"},
            files={"file": ("copy_for_b.pdf", pdf_bytes, "application/pdf")},
        )
        assert upload_b.status_code == 202
        doc_b_id = upload_b.json()["document_id"]
        version_b_id = upload_b.json()["document_version_id"]
        created_doc_ids.append(doc_b_id)
        with Session(admin_engine) as admin_db:
            obj_key_b = admin_db.execute(
                text("SELECT object_key FROM document_versions WHERE id = :vid"),
                {"vid": version_b_id},
            ).scalar_one()
            created_object_keys.append(obj_key_b)

        # 7. Cross-tenant access denial: Doctor B gets 404 on Hospital A patient/doc/job
        assert (
            client.post(
                f"/api/v1/patients/{patient_a_id}/documents",
                headers=headers_b,
                data={"document_type": "lab_report"},
                files={"file": ("x.pdf", pdf_bytes, "application/pdf")},
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/patients/{patient_a_id}/documents", headers=headers_b
            ).status_code
            == 404
        )
        assert client.get(f"/api/v1/documents/{doc_a_id}", headers=headers_b).status_code == 404
        assert (
            client.get(
                f"/api/v1/documents/{doc_a_id}/versions", headers=headers_b
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/processing-jobs/{job_a_id}", headers=headers_b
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
