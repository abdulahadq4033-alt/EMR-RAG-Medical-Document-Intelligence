"""Integration tests for Task 11 authorized retrieval and zero leakage across patients/tenants."""

from uuid import UUID, uuid4

import chromadb
from fastapi.testclient import TestClient
import pymupdf
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.security import create_access_token
from app.database.connection import SessionLocal
from app.database.seed import run_seed
from app.main import create_app
from app.models import Hospital, User
from app.processing.chunking import StructureAwareChunker
from app.processing.pdf.extractor import PdfPageExtractor
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.rag.indexing import ChromaVectorIndex
from app.services.chunking_service import DocumentChunkingService
from app.services.object_storage import MinioObjectStorage
from app.services.retrieval_service import AuthorizedRetrievalService
from app.services.vector_index_service import VectorIndexService
from app.workers.ingestion import DocumentIngestionProcessor


def _build_pdf(body: str) -> bytes:
    doc = pymupdf.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), body)
        return doc.tobytes()
    finally:
        doc.close()


@pytest.mark.integration
def test_authorized_retrieval_zero_leakage_with_live_postgres_rls() -> None:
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

        headers_a = {
            "Authorization": f"Bearer {create_access_token(user_id=records_a, hospital_id=hosp_a, settings=settings)}"
        }
        client = TestClient(create_app(settings))

        pids: list[str] = []
        for idx in (1, 2):
            r = client.post(
                "/api/v1/patients",
                headers=headers_a,
                json={
                    "medical_record_number": f"RET-A-{idx}-{uuid4().hex[:6]}",
                    "first_name": "Synthetic",
                    "last_name": f"RetPatient{idx}",
                    "date_of_birth": "1986-06-15",
                    "sex": "female",
                },
            )
            assert r.status_code == 201
            pid = r.json()["id"]
            pids.append(pid)
            created_patient_ids.append(pid)

        docs_data = [
            (pids[0], "LABORATORY RESULTS\nPatient One Hemoglobin 14.2 g/dL."),
            (pids[1], "LABORATORY RESULTS\nPatient Two Secret Hemoglobin 8.1 g/dL."),
        ]
        versions: list[str] = []
        jobs: list[str] = []
        for idx, (pid, text_body) in enumerate(docs_data):
            up = client.post(
                f"/api/v1/patients/{pid}/documents",
                headers=headers_a,
                data={"document_type": "lab_report", "display_name": f"ret_{idx}.pdf"},
                files={"file": (f"ret_{idx}.pdf", _build_pdf(text_body), "application/pdf")},
            )
            assert up.status_code == 202
            b = up.json()
            created_doc_ids.append(b["document_id"])
            versions.append(b["document_version_id"])
            jobs.append(b["processing_job_id"])

        with Session(admin_engine) as admin_db:
            for vid in versions:
                created_object_keys.append(
                    admin_db.execute(
                        text("SELECT object_key FROM document_versions WHERE id = :vid"),
                        {"vid": vid},
                    ).scalar_one()
                )

        embedder = DeterministicHashEmbeddingAdapter(dimension=384)
        chroma = ChromaVectorIndex(
            client=chromadb.EphemeralClient(),
            collection_name=f"it_ret_{uuid4().hex[:8]}",
            expected_dimension=384,
        )

        with SessionLocal() as app_db:
            proc = DocumentIngestionProcessor(
                db=app_db, storage=storage, extractor=PdfPageExtractor(settings=settings)
            )
            chunk_svc = DocumentChunkingService(
                db=app_db,
                chunker=StructureAwareChunker.from_settings(settings),
                embedding_adapter=embedder,
            )
            vec_svc = VectorIndexService(
                db=app_db, vector_index=chroma, embedding_adapter=embedder
            )
            for jid, vid in zip(jobs, versions):
                proc.process_job(hospital_id=hosp_a, job_id=UUID(jid))
                chunk_svc.chunk_and_embed_version(
                    hospital_id=hosp_a, document_version_id=UUID(vid)
                )
                vec_svc.index_document_version(
                    hospital_id=hosp_a, document_version_id=UUID(vid)
                )

            ret_svc = AuthorizedRetrievalService(
                db=app_db, vector_index=chroma, embedding_adapter=embedder
            )
            bundle = ret_svc.retrieve_patient_context(
                hospital_id=hosp_a,
                patient_id=UUID(pids[0]),
                question="Summarize Hemoglobin lab results",
            )
            assert len(bundle.evidence_chunks) == 1
            assert "14.2" in bundle.evidence_chunks[0].text
            assert "8.1" not in bundle.evidence_chunks[0].text

            with pytest.raises(AppError) as cross_err:
                ret_svc.retrieve_patient_context(
                    hospital_id=hosp_b,
                    patient_id=UUID(pids[0]),
                    question="Summarize Hemoglobin lab results",
                )
            assert cross_err.value.status_code == 404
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
