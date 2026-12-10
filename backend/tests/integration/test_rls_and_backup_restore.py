"""Integration tests for FORCE RLS across tenant tables and non-destructive backup/restore."""

from datetime import date
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
from uuid import UUID, uuid4

import chromadb
import pymupdf
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.database.seed import run_seed
from app.models import Hospital, User
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.rag.indexing import ChromaVectorIndex
from app.services.chunking_service import DocumentChunkingService
from app.services.document_service import DocumentService
from app.services.object_storage import MinioObjectStorage
from app.services.vector_index_service import VectorIndexService
from app.processing.chunking import StructureAwareChunker
from app.processing.pdf.extractor import PdfPageExtractor
from app.workers.ingestion import DocumentIngestionProcessor

TENANT_RLS_TABLES = (
    "departments",
    "user_roles",
    "staff_profiles",
    "patients",
    "appointments",
    "encounters",
    "documents",
    "document_versions",
    "processing_jobs",
    "document_pages",
    "document_chunks",
    "document_chunk_pages",
    "ai_queries",
    "retrieval_runs",
    "ai_responses",
    "ai_citations",
    "clinical_notes",
)


def _build_synthetic_pdf(label: str) -> bytes:
    doc = pymupdf.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), f"Synthetic Backup Verification Record: {label}")
        return doc.tobytes()
    finally:
        doc.close()


@pytest.mark.integration
def test_force_rls_enforced_across_all_tenant_tables_for_emr_app() -> None:
    settings = get_settings()
    run_seed(settings)
    admin_engine = create_engine(settings.alembic_database_url)
    created_patient_id = uuid4()

    try:
        with Session(admin_engine) as admin_db:
            # 1. Confirm emr_app lacks superuser and BYPASSRLS
            role_row = admin_db.execute(
                text(
                    "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = :r"
                ),
                {"r": settings.EMR_APP_USER},
            ).one()
            assert role_row == (False, False)

            # 2. Confirm ENABLE + FORCE ROW LEVEL SECURITY on all 17 tenant tables
            rls_rows = admin_db.execute(
                text(
                    "SELECT relname, relrowsecurity, relforcerowsecurity "
                    "FROM pg_class WHERE relname = ANY(:tbls)"
                ),
                {"tbls": list(TENANT_RLS_TABLES)},
            ).all()
            by_name = {name: (rls, force) for name, rls, force in rls_rows}
            for tbl in TENANT_RLS_TABLES:
                assert by_name.get(tbl) == (True, True), f"Missing FORCE RLS on {tbl}"

            hosp_a = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-A")
            ).scalar_one()
            hosp_b = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-B")
            ).scalar_one()

            # Insert synthetic patient in Hospital A using admin connection
            admin_db.execute(
                text(
                    "INSERT INTO patients (id, hospital_id, medical_record_number, first_name, last_name, date_of_birth, sex) "
                    "VALUES (:id, :hid, :mrn, 'Synthetic', 'RlsCheck', :dob, 'unknown')"
                ),
                {
                    "id": created_patient_id,
                    "hid": hosp_a,
                    "mrn": f"RLS-{uuid4().hex[:8]}",
                    "dob": date(1990, 1, 1),
                },
            )
            admin_db.commit()

        # 3. Query with non-superuser emr_app
        with SessionLocal() as app_db:
            # Unset context -> 0 rows visible
            assert (
                app_db.execute(
                    text("SELECT id FROM patients WHERE id = :pid"),
                    {"pid": created_patient_id},
                ).fetchall()
                == []
            )

            # Wrong tenant context -> 0 rows visible and insert rejected by WITH CHECK
            app_db.execute(
                text("SELECT set_config('app.current_hospital_id', :hid, true)"),
                {"hid": str(hosp_b)},
            )
            assert (
                app_db.execute(
                    text("SELECT id FROM patients WHERE id = :pid"),
                    {"pid": created_patient_id},
                ).fetchall()
                == []
            )
            with pytest.raises(ProgrammingError):
                app_db.execute(
                    text(
                        "INSERT INTO patients (id, hospital_id, medical_record_number, first_name, last_name, date_of_birth, sex) "
                        "VALUES (:id, :hid, :mrn, 'Bad', 'Tenant', '1990-01-01', 'unknown')"
                    ),
                    {
                        "id": uuid4(),
                        "hid": hosp_a,
                        "mrn": f"BAD-{uuid4().hex[:8]}",
                    },
                )
            app_db.rollback()

            # Correct tenant context -> row visible
            app_db.execute(
                text("SELECT set_config('app.current_hospital_id', :hid, true)"),
                {"hid": str(hosp_a)},
            )
            assert app_db.execute(
                text("SELECT id FROM patients WHERE id = :pid"),
                {"pid": created_patient_id},
            ).fetchall() == [(created_patient_id,)]
            app_db.rollback()
    finally:
        with admin_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM patients WHERE id = :pid"),
                {"pid": created_patient_id},
            )
        admin_engine.dispose()


@pytest.mark.integration
def test_backup_restore_minio_roundtrip_and_chroma_rebuild() -> None:
    settings = get_settings()
    run_seed(settings)
    storage = MinioObjectStorage(settings)
    admin_engine = create_engine(settings.alembic_database_url)

    created_patient_id: UUID | None = None
    created_doc_id: UUID | None = None
    created_object_key: str | None = None
    verify_db_name = f"emr_restore_verify_{uuid4().hex[:8]}"
    tmp_dir = Path(tempfile.mkdtemp(prefix="emr_backup_verify_"))

    try:
        with Session(admin_engine) as admin_db:
            hosp_a = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-A")
            ).scalar_one()
            user_a = admin_db.execute(
                select(User.id).where(
                    User.email == "synthetic.records.north@emr-seed.invalid"
                )
            ).scalar_one()

        created_patient_id = uuid4()
        with admin_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO patients (id, hospital_id, medical_record_number, first_name, last_name, date_of_birth, sex) "
                    "VALUES (:id, :hid, :mrn, 'Synthetic', 'BackupPatient', '1988-05-05', 'female')"
                ),
                {
                    "id": created_patient_id,
                    "hid": hosp_a,
                    "mrn": f"BKP-{uuid4().hex[:8]}",
                },
            )

        pdf_bytes = _build_synthetic_pdf("Glucose 95 mg/dL backup check")
        with SessionLocal() as app_db:
            app_db.execute(
                text("SELECT set_config('app.current_hospital_id', :hid, true)"),
                {"hid": str(hosp_a)},
            )
            doc_svc = DocumentService(
                db=app_db,
                storage=storage,
                settings=settings,
                task_dispatcher=lambda _h, _j: None,
            )
            up = doc_svc.upload_patient_pdf(
                hospital_id=hosp_a,
                patient_id=created_patient_id,
                uploaded_by=user_a,
                document_type="lab_report",
                display_name="backup-check.pdf",
                filename="backup-check.pdf",
                declared_content_type="application/pdf",
                content=pdf_bytes,
            )
            created_doc_id = up.document_id

            proc = DocumentIngestionProcessor(
                db=app_db, storage=storage, extractor=PdfPageExtractor(settings=settings)
            )
            proc.process_job(hospital_id=hosp_a, job_id=up.processing_job_id)

            embedder = DeterministicHashEmbeddingAdapter(dimension=384)
            chunk_svc = DocumentChunkingService(
                db=app_db,
                chunker=StructureAwareChunker.from_settings(settings),
                embedding_adapter=embedder,
            )
            chunk_res = chunk_svc.chunk_and_embed_version(
                hospital_id=hosp_a, document_version_id=up.document_version_id
            )
            assert chunk_res.chunks_persisted >= 1

        with Session(admin_engine) as admin_db:
            created_object_key = admin_db.execute(
                text("SELECT object_key FROM document_versions WHERE id = :vid"),
                {"vid": up.document_version_id},
            ).scalar_one()

        # 1. MinIO object backup & restore roundtrip verification
        assert created_object_key is not None
        exported_bytes = storage.get_object(object_key=created_object_key)
        backup_file = tmp_dir / "backed_up.pdf"
        backup_file.write_bytes(exported_bytes)
        assert hashlib.sha256(backup_file.read_bytes()).hexdigest() == hashlib.sha256(
            pdf_bytes
        ).hexdigest()

        restored_key = f"backup-verify/{uuid4()}.pdf"
        storage.put_object(
            object_key=restored_key,
            data=backup_file.read_bytes(),
            content_type="application/pdf",
        )
        assert storage.get_object(object_key=restored_key) == pdf_bytes
        storage.delete_object(object_key=restored_key)

        # 2. ChromaDB rebuild verification from canonical PostgreSQL chunks
        chroma = ChromaVectorIndex(
            client=chromadb.EphemeralClient(),
            collection_name=f"bkp_rebuild_{uuid4().hex[:8]}",
            expected_dimension=384,
        )
        with SessionLocal() as app_db:
            vec_svc = VectorIndexService(
                db=app_db,
                vector_index=chroma,
                embedding_adapter=DeterministicHashEmbeddingAdapter(dimension=384),
            )
            rebuild_res = vec_svc.rebuild_index(hospital_id=hosp_a, reset=True)
            assert rebuild_res.chunks_indexed >= 1
            assert chroma.count() == rebuild_res.chunks_indexed

        # 3. PostgreSQL pg_dump & isolated pg_restore verification (via emr-postgres container)
        dump_in_container = f"/tmp/{verify_db_name}.dump"
        subprocess.run(
            [
                "docker",
                "exec",
                "emr-postgres",
                "pg_dump",
                "-U",
                settings.POSTGRES_USER,
                "-d",
                settings.POSTGRES_DB,
                "-Fc",
                "-f",
                dump_in_container,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        try:
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "emr-postgres",
                    "psql",
                    "-U",
                    settings.POSTGRES_USER,
                    "-d",
                    "postgres",
                    "-c",
                    f"CREATE DATABASE {verify_db_name} OWNER {settings.POSTGRES_USER};",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "emr-postgres",
                    "pg_restore",
                    "-U",
                    settings.POSTGRES_USER,
                    "-d",
                    verify_db_name,
                    "--no-owner",
                    f"--role={settings.POSTGRES_USER}",
                    dump_in_container,
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            verify_check = subprocess.run(
                [
                    "docker",
                    "exec",
                    "emr-postgres",
                    "psql",
                    "-U",
                    settings.POSTGRES_USER,
                    "-d",
                    verify_db_name,
                    "-tAc",
                    f"SELECT count(*) FROM patients WHERE id = '{created_patient_id}';",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            assert verify_check.stdout.strip() == "1"
        finally:
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "emr-postgres",
                    "psql",
                    "-U",
                    settings.POSTGRES_USER,
                    "-d",
                    "postgres",
                    "-c",
                    f"DROP DATABASE IF EXISTS {verify_db_name};",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                ["docker", "exec", "emr-postgres", "rm", "-f", dump_in_container],
                check=False,
                capture_output=True,
                text=True,
            )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        if created_object_key:
            storage.delete_object(object_key=created_object_key)
        with admin_engine.begin() as conn:
            if created_doc_id:
                conn.execute(
                    text(
                        "DELETE FROM document_chunk_pages WHERE document_chunk_id IN "
                        "(SELECT id FROM document_chunks WHERE document_version_id IN "
                        "(SELECT id FROM document_versions WHERE document_id = :did))"
                    ),
                    {"did": created_doc_id},
                )
                conn.execute(
                    text(
                        "DELETE FROM document_chunks WHERE document_version_id IN "
                        "(SELECT id FROM document_versions WHERE document_id = :did)"
                    ),
                    {"did": created_doc_id},
                )
                conn.execute(
                    text(
                        "DELETE FROM document_pages WHERE document_version_id IN "
                        "(SELECT id FROM document_versions WHERE document_id = :did)"
                    ),
                    {"did": created_doc_id},
                )
                conn.execute(
                    text(
                        "DELETE FROM processing_jobs WHERE document_version_id IN "
                        "(SELECT id FROM document_versions WHERE document_id = :did)"
                    ),
                    {"did": created_doc_id},
                )
                conn.execute(
                    text("DELETE FROM document_versions WHERE document_id = :did"),
                    {"did": created_doc_id},
                )
                conn.execute(
                    text("DELETE FROM documents WHERE id = :did"),
                    {"did": created_doc_id},
                )
            if created_patient_id:
                conn.execute(
                    text("DELETE FROM patients WHERE id = :pid"),
                    {"pid": created_patient_id},
                )
        admin_engine.dispose()
