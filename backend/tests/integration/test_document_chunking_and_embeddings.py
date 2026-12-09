"""Integration tests for Task 09 canonical chunk persistence, RLS, and idempotency."""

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
from app.models import DocumentChunk, DocumentChunkPage, Hospital, User
from app.processing.chunking import StructureAwareChunker
from app.processing.pdf.extractor import PdfPageExtractor
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.services.chunking_service import DocumentChunkingService
from app.services.object_storage import MinioObjectStorage
from app.workers.ingestion import DocumentIngestionProcessor


def _build_structured_pdf(label: str) -> bytes:
    doc = pymupdf.open()
    try:
        p1 = doc.new_page()
        p1.insert_text(
            (72, 72),
            f"LABORATORY RESULTS\nSynthetic Report {label}\nTest | Value | Unit\nGlucose | 98 | mg/dL",
        )
        p2 = doc.new_page()
        p2.insert_text(
            (72, 72),
            "ASSESSMENT AND PLAN:\nContinue synthetic routine monitoring.",
        )
        return doc.tobytes()
    finally:
        doc.close()


@pytest.mark.integration
def test_chunking_persistence_idempotency_and_rls() -> None:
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

        headers_a = {
            "Authorization": f"Bearer {create_access_token(user_id=records_a, hospital_id=hosp_a, settings=settings)}"
        }
        headers_b = {
            "Authorization": f"Bearer {create_access_token(user_id=doc_b, hospital_id=hosp_b, settings=settings)}"
        }

        client = TestClient(create_app(settings))
        patient_resp = client.post(
            "/api/v1/patients",
            headers=headers_a,
            json={
                "medical_record_number": f"CHK-A-{uuid4().hex[:8]}",
                "first_name": "Synthetic",
                "last_name": "ChunkPatient",
                "date_of_birth": "1983-05-11",
                "sex": "female",
            },
        )
        assert patient_resp.status_code == 201
        patient_id = patient_resp.json()["id"]
        created_patient_ids.append(patient_id)

        pdf_bytes = _build_structured_pdf(uuid4().hex[:6])
        upload_resp = client.post(
            f"/api/v1/patients/{patient_id}/documents",
            headers=headers_a,
            data={"document_type": "lab_report", "display_name": "chunk_test.pdf"},
            files={"file": ("chunk_test.pdf", pdf_bytes, "application/pdf")},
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

        with SessionLocal() as app_db:
            processor = DocumentIngestionProcessor(
                db=app_db,
                storage=storage,
                extractor=PdfPageExtractor(settings=settings),
            )
            processor.process_job(hospital_id=hosp_a, job_id=UUID(job_id))

            chunk_svc = DocumentChunkingService(
                db=app_db,
                chunker=StructureAwareChunker.from_settings(settings),
                embedding_adapter=DeterministicHashEmbeddingAdapter(dimension=384),
            )
            res_1 = chunk_svc.chunk_and_embed_version(
                hospital_id=hosp_a, document_version_id=UUID(version_id)
            )
            res_2 = chunk_svc.chunk_and_embed_version(
                hospital_id=hosp_a, document_version_id=UUID(version_id)
            )
            assert res_1.chunk_ids == res_2.chunk_ids
            assert res_1.chunks_persisted >= 1

        with Session(admin_engine) as admin_db:
            persisted_chunks = (
                admin_db.execute(
                    select(DocumentChunk).where(
                        DocumentChunk.document_version_id == UUID(version_id)
                    )
                )
                .scalars()
                .all()
            )
            assert len(persisted_chunks) == res_1.chunks_persisted
            links = (
                admin_db.execute(
                    select(DocumentChunkPage).where(
                        DocumentChunkPage.document_chunk_id.in_(
                            [c.id for c in persisted_chunks]
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(links) >= len(persisted_chunks)

        assert (
            client.get(
                f"/api/v1/document-versions/{version_id}/chunks",
                headers=headers_a,
            ).status_code
            == 200
        )
        assert (
            client.get(
                f"/api/v1/document-versions/{version_id}/chunks",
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
                        "DELETE FROM document_chunk_pages WHERE document_chunk_id IN "
                        "(SELECT id FROM document_chunks WHERE document_version_id IN "
                        "(SELECT id FROM document_versions WHERE document_id = ANY(:dids)))"
                    ),
                    {"dids": created_doc_ids},
                )
                conn.execute(
                    text(
                        "DELETE FROM document_chunks WHERE document_version_id IN "
                        "(SELECT id FROM document_versions WHERE document_id = ANY(:dids))"
                    ),
                    {"dids": created_doc_ids},
                )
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
