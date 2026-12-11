# Database Architecture

## 1. Storage Roles & Source-of-Truth Policy

| Store | Role | Authoritative? | Rebuildable? | Persistence |
|---|---|---|---|---|
| **PostgreSQL 17** (`emr_intelligence`) | Canonical EMR data, identity/RBAC, document metadata, extracted pages, canonical chunks, AI queries, responses, and verified citations | **Yes** | **No** | Docker volume `emr_postgres_data` + `pg_dump` backups |
| **MinIO** (`emr-documents` bucket) | Immutable original PDF binaries keyed by server-generated `object_key` | **Yes** | **No** | Docker volume `emr_minio_data` + `mc mirror` backups |
| **ChromaDB** (`emr_chunks_*`) | Cosine HNSW vector index storing embeddings, `chunk_id`s, and scalar filter metadata | **No (Derived)** | **Yes** | `./data/chroma` (`persistent`) or `emr_chroma_data` (`http`) |
| **SQLite** (`chroma.sqlite3`) | Internal local metadata store managed exclusively by ChromaDB in `persistent` mode | **No** | **Yes** | Inside `CHROMA_PERSIST_DIR` (`./data/chroma/chroma.sqlite3`) |
| **Redis 7** | Transient Celery task queue (DB 0) and result backend (DB 1) | **No** | **Yes** | Container memory (`--maxmemory 256mb --maxmemory-policy noeviction`) |

> **Important Note on SQLite:** SQLite is **not** used as an application database for EMR or RAG tables. The only SQLite files in the workspace (`data/chroma/chroma.sqlite3` and `backend/data/chroma/chroma.sqlite3`) are ChromaDB's internal segment/collection metadata stores created when `CHROMA_MODE=persistent`.

---

## 2. PostgreSQL Schema & Entity Relationships

All tables live in a single PostgreSQL database (`emr_intelligence`, `public` schema, UTC timezone) managed by 7 Alembic migrations (`20261209_0001` through `20261209_0007`).

```mermaid
erDiagram
    hospitals ||--o{ departments : "has"
    hospitals ||--o{ user_hospital_memberships : "grants"
    users ||--o{ user_hospital_memberships : "holds"
    user_hospital_memberships ||--o{ user_roles : "assigned"
    roles ||--o{ user_roles : "defines"

    hospitals ||--o{ staff_profiles : "employs"
    departments ||--o{ staff_profiles : "contains"
    users ||--o{ staff_profiles : "linked"

    hospitals ||--o{ patients : "owns"
    patients ||--o{ appointments : "schedules"
    patients ||--o{ encounters : "has"
    appointments ||--o| encounters : "initiates"
    encounters ||--o{ clinical_notes : "contains"

    patients ||--o{ documents : "owns"
    documents ||--o{ document_versions : "versions"
    document_versions ||--o{ processing_jobs : "tracked_by"
    document_versions ||--o{ document_pages : "extracted_to"
    document_versions ||--o{ document_chunks : "chunked_into"
    document_chunks ||--o{ document_chunk_pages : "maps"
    document_pages ||--o{ document_chunk_pages : "referenced_by"

    patients ||--o{ ai_queries : "subject_of"
    ai_queries ||--o{ retrieval_runs : "traces"
    ai_queries ||--o{ ai_responses : "answered_by"
    ai_responses ||--o{ ai_citations : "cites"
    document_chunks ||--o{ ai_citations : "verified_against"
    document_versions ||--o{ ai_citations : "pinned_to"
```

---

## 3. Complete Table Inventory (21 Tables)

### Global / Catalog Tables (No `hospital_id` RLS)
| Table | Migration | Purpose |
|---|---|---|
| `hospitals` | `0001` | Tenant roots (`id`, `name`, `code`, `status`: `active`/`inactive`/`suspended`) |
| `users` | `0001` | User accounts (`email`, `password_hash`, `status`: `active`/`inactive`/`locked`) |
| `roles` | `0001` | Role catalog (`platform_admin`, `hospital_admin`, `doctor`, `nurse`, `records_staff`, `auditor`) |
| `permissions` | `0001` | Fine-grained permission catalog (`patients:read`, `documents:upload`, `rag:query`, etc.) |
| `user_hospital_memberships` | `0001` | Links `users` ↔ `hospitals` (`hospital_id`, `user_id`, `status`); queried during login/JWT resolution before `app.current_hospital_id` is set |

### Tenant-Scoped Tables (17 Tables with `ENABLE` + `FORCE ROW LEVEL SECURITY`)
| Table | Migration | Key Columns & Constraints |
|---|---|---|
| `departments` | `0001` | `(hospital_id, code)` unique; `(hospital_id, id)` composite unique |
| `user_roles` | `0001` | Composite FK `(hospital_id, membership_id)` → `user_hospital_memberships` |
| `staff_profiles` | `0002` | Composite FK `(hospital_id, department_id)` → `departments`; unique `(hospital_id, staff_code)` & `(hospital_id, user_id)` |
| `patients` | `0002` | `medical_record_number`, `first_name`, `last_name`, `date_of_birth`, `sex`, `status`; unique `(hospital_id, medical_record_number)` |
| `appointments` | `0002` | Composite FKs to `patients`, `departments`, `staff_profiles`; check `scheduled_end > scheduled_start` |
| `encounters` | `0002` | `encounter_type` (`outpatient`, `inpatient`, `emergency`, `telehealth`), `started_at`, `ended_at`, `chief_complaint`, `status` |
| `documents` | `0003` | `document_type` (`lab_report`, `prescription`, `discharge_summary`, `progress_note`, `imaging_report`, `other`), `display_name`, `status` (`active`, `archived`) |
| `document_versions` | `0003` | `version_number`, unique `object_key`, `sha256`, `mime_type`, `size_bytes`, `page_count`, `processing_status` (`uploading`..`indexed`/`failed`/`cancelled`) |
| `processing_jobs` | `0003` | `job_type` (`document_ingestion`, `reindex`), `status`, `attempt_count`, unique `idempotency_key`, `error_code` |
| `document_pages` | `0004` | `page_number`, `extracted_text`, `extraction_method` (`native_text`, `ocr`), `pipeline_version`, `char_count`, `replacement_char_count`, `ocr_confidence`, `quality_score` (`0..1`), `quality_warnings` (JSONB) |
| `document_chunks` | `0005` | `chunk_index`, `text`, `text_sha256`, `page_start`, `page_end`, `char_offset_start`, `char_offset_end`, `section_heading`, `chunker_version`, `embedding_model_id`/`revision`/`dimension`/`preprocessing_version`, `chunk_metadata` (JSONB) |
| `document_chunk_pages` | `0005` | Junction table linking multi-page `document_chunks` to exact `document_pages` with per-page character offsets |
| `ai_queries` | `0006` | `user_id`, `patient_id`, `task_type`, `question_text`, `question_sha256`, `include_structured_records` |
| `retrieval_runs` | `0006` | `retriever_version`, `chunk_count`, `structured_record_count`, `retrieval_ms`, `filters_json` (JSONB including rewrite metadata) |
| `ai_responses` | `0006` | `model_id`, `model_revision`, `prompt_version`, `status` (`completed`/`abstained`/`failed`), `evidence_status`, `answer_text`, `limitations_json`, `response_json` |
| `ai_citations` | `0006` | Composite FKs to `ai_responses`, `document_chunks`, `document_versions`; `page_number`, `quote_text`, `quote_hash`, `verified` |
| `clinical_notes` | `0007` | `note_type` (`soap`/`progress`/`discharge`/`other`), `status` (`draft`/`final`/`amended`), `subjective`, `objective`, `vitals_json` (JSONB), `assessment`, `plan`, `finalized_at` |

---

## 4. Database Roles & Row-Level Security (RLS)

`infrastructure/postgres/init/01-init-emr-db.sh` initializes two distinct PostgreSQL roles:
- **`POSTGRES_USER` (`emr_admin`):** Schema owner used by `Settings.alembic_database_url` for Alembic migrations, synthetic seeding (`app.database.seed`), and cross-tenant ChromaDB index rebuilds (`app.rag.indexing.rebuild`).
- **`EMR_APP_USER` (`emr_app`):** Non-superuser runtime role (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`) used by `Settings.sqlalchemy_database_url` for FastAPI and Celery workers.

Every one of the 17 tenant-scoped tables enforces:
```sql
ALTER TABLE <table_name> ENABLE ROW LEVEL SECURITY;
ALTER TABLE <table_name> FORCE ROW LEVEL SECURITY;
CREATE POLICY <table_name>_tenant_policy ON <table_name>
  USING (hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid)
  WITH CHECK (hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid);
```
Because `NULLIF(current_setting('app.current_hospital_id', true), '')::uuid` evaluates to `NULL` when unset, any query executed by `emr_app` without setting the transaction-local tenant context returns zero rows and rejects inserts/updates.

---

## 5. ChromaDB Collection Layout

`ChromaVectorIndex` (`backend/app/rag/indexing/chroma_store.py`) creates collections named:
```text
{CHROMA_COLLECTION_PREFIX}_{sanitized_embedding_model_id}_{embedding_dimension}
```
For example, with `.env.example` defaults: `emr_chunks_sentence-transformers_all-MiniLM-L6-v2_384`.
- Distance metric: `{"hnsw:space": "cosine"}` (score computed as `max(0.0, 1.0 - distance)`).
- Record ID: stringified PostgreSQL `DocumentChunk.id` UUID.
- Stored metadata fields (`_validate_record`): `hospital_id`, `patient_id`, `document_id`, `document_version_id`, `chunk_index`, `page_start`, `page_end`, `chunker_version`, `embedding_model_id`, `embedding_model_revision`, `embedding_dimension`.

---

## 6. Backup, Restore & Index Rebuild

### PostgreSQL Backup (`pg_dump` Custom Format)
```powershell
New-Item -ItemType Directory -Force -Path backups | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
docker exec emr-postgres pg_dump -U $env:POSTGRES_USER -d $env:POSTGRES_DB -Fc -f "/tmp/emr_pg_${stamp}.dump"
docker cp "emr-postgres:/tmp/emr_pg_${stamp}.dump" "backups/emr_pg_${stamp}.dump"
docker exec emr-postgres rm -f "/tmp/emr_pg_${stamp}.dump"
```

### MinIO Backup (`mc mirror`)
```powershell
docker run --rm --network host `
  -e "MC_HOST_local=http://$($env:MINIO_ROOT_USER):$($env:MINIO_ROOT_PASSWORD)@127.0.0.1:$($env:MINIO_API_PORT)" `
  -v "${PWD}/backups/minio:/backups/minio" `
  minio/mc mirror --overwrite "local/$($env:MINIO_BUCKET)" /backups/minio/emr-documents
```

### ChromaDB Deterministic Rebuild
After PostgreSQL is restored (or if `EMBEDDING_MODEL_ID` changes):
```powershell
cd backend
..\.venv\Scripts\python.exe -m app.rag.indexing.rebuild --reset
```
To rebuild a single hospital tenant only:
```powershell
..\.venv\Scripts\python.exe -m app.rag.indexing.rebuild --hospital-id <HOSPITAL_UUID>
```
The full round-trip (PostgreSQL `pg_dump`/`pg_restore`, MinIO object round-trip, and ChromaDB rebuild) is automated in `backend/tests/integration/test_rls_and_backup_restore.py`.
