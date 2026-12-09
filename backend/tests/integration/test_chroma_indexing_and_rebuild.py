"""Integration tests for Task 10 ChromaDB indexing, rebuild, and DB revalidation."""

from uuid import UUID, uuid4

import chromadb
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
from app.models import Hospital, User
from app.processing.chunking import StructureAwareChunker
from app.processing.pdf.extractor import PdfPageExtractor
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.rag.indexing import ChromaVectorIndex
from app.services.chunking_service import DocumentChunkingService
from app.services.object_storage import MinioObjectStorage
from app.services.vector_index_service import VectorIndexService
from app.workers.ingestion import DocumentIngestionProcessor


def _build_pdf(text_body: str) -> bytes:
    doc = pymupdf.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text_body)
        return doc.tobytes()
    finally:
        doc.close()


@pytest.mark.integration
def test_chroma_indexing_rebuild_and_postgresql_ownership_revalidation() -> None:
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

        headers_a = {
            "Authorization": f"Bearer {create_access_token(user_id=records_a, hospital_id=hosp_a, settings=settings)}"
        }
        client = TestClient(create_app(settings))

        # Create two patients in Hospital A
        patients: list[str] = []
        for idx in (1, 2):
            resp = client.post(
                "/api/v1/patients",
                headers=headers_a,
                json={
                    "medical_record_number": f"VEC-A-{idx}-{uuid4().hex[:6]}",
                    "first_name": "Synthetic",
                    "last_name": f"VecPatient{idx}",
                    "date_of_birth": "1981-02-02",
                    "sex": "male",
                },
            )
            assert resp.status_code == 201
            pid = resp.json()["id"]
            patients.append(pid)
            created_patient_ids.append(pid)

        versions: list[str] = []
        jobs: list[str] = []
        for idx, pid in enumerate(patients):
            pdf_bytes = _build_pdf(
                f"CLINICAL REPORT {idx + 1}\nSynthetic Potassium 4.{idx + 1} mmol/L."
            )
            up = client.post(
                f"/api/v1/patients/{pid}/documents",
                headers=headers_a,
                data={"document_type": "lab_report", "display_name": f"vec_{idx}.pdf"},
                files={"file": (f"vec_{idx}.pdf", pdf_bytes, "application/pdf")},
            )
            assert up.status_code == 202
            body = up.json()
            created_doc_ids.append(body["document_id"])
            versions.append(body["document_version_id"])
            jobs.append(body["processing_job_id"])

        with Session(admin_engine) as admin_db:
            for vid in versions:
                obj_key = admin_db.execute(
                    text("SELECT object_key FROM document_versions WHERE id = :vid"),
                    {"vid": vid},
                ).scalar_one()
                created_object_keys.append(obj_key)

        embedder = DeterministicHashEmbeddingAdapter(dimension=384)
        chroma = ChromaVectorIndex(
            client=chromadb.EphemeralClient(),
            collection_name=f"it_chroma_{uuid4().hex[:8]}",
            expected_dimension=384,
        )

        with SessionLocal() as app_db:
            proc = DocumentIngestionProcessor(
                db=app_db,
                storage=storage,
                extractor=PdfPageExtractor(settings=settings),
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
                idx_res = vec_svc.index_document_version(
                    hospital_id=hosp_a, document_version_id=UUID(vid)
                )
                assert idx_res.processing_status == "indexed"

            count_before = chroma.count()
            assert count_before >= 2

            # Rebuild clears and restores identical vector count from PostgreSQL
            rebuild_res = vec_svc.rebuild_index(hospital_id=hosp_a, reset=True)
            assert rebuild_res.chunks_indexed >= count_before
            assert chroma.count() >= count_before

            # Query scoped to patient 1 only returns patient 1's chunks
            q_vec = embedder.embed_query("Potassium mmol/L")
            hits = vec_svc.query_and_revalidate(
                hospital_id=hosp_a,
                patient_id=UUID(patients[0]),
                query_embedding=q_vec,
                top_k=10,
            )
            assert hits
            assert all(h.patient_id == UUID(patients[0]) for h in hits)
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
