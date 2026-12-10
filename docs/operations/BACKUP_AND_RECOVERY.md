# Backup and Recovery Runbook

> **Scope:** Operational backup, restore, and index-reconstruction procedures for synthetic/local-first EMR-RAG environments. Do not store real patient data or production secrets in local backups or repository paths.

## 1. Persistence Inventory & Reconstructibility

| Component | Storage Backend | Authoritative? | Reconstructible? | Notes |
|---|---|---|---|---|
| **PostgreSQL** (`emr_intelligence`) | Docker volume `emr_postgres_data` | **Yes (Authoritative)** | **No** | Holds tenants, users, memberships, patients, encounters, clinical notes, document metadata, canonical `document_pages`, canonical `document_chunks`, `processing_jobs`, and `ai_queries`/`ai_responses`/`ai_citations`. Loss cannot be reconstructed from MinIO or ChromaDB. |
| **MinIO** (`emr-documents` bucket) | Docker volume `emr_minio_data` | **Yes (Authoritative)** | **No** | Holds original uploaded PDF binaries keyed by `document_versions.object_key`. Loss breaks PDF preview streaming and re-extraction. |
| **ChromaDB** (`emr_chunks_*`) | Docker volume `emr_chroma_data` or `CHROMA_PERSIST_DIR` | **No (Derived)** | **Yes** | Stores embeddings and tenant/patient/document ID metadata only. Fully rebuildable from PostgreSQL `document_chunks` using `python -m app.rag.indexing.rebuild --reset`. |
| **Redis** | Ephemeral / container memory | **No** | **Yes** | Transient Celery task queue and result cache; durable job state lives in PostgreSQL `processing_jobs`. |

### What Can vs. Cannot Be Reconstructed
- **Can be reconstructed:**
  - ChromaDB vector embeddings and HNSW index (100% deterministic rebuild from PostgreSQL `document_chunks` + `EMBEDDING_MODEL_ID`/`EMBEDDING_MODEL_REVISION`).
  - `document_pages` and `document_chunks` can be re-extracted/re-chunked from MinIO PDFs *only* if PostgreSQL `documents`/`document_versions` metadata exists; re-creating rows generates new UUIDs and breaks existing `ai_citations` references unless PostgreSQL itself is restored.
- **Cannot be reconstructed if lost:**
  - Patients, appointments, encounters, finalized SOAP clinical notes, user accounts/roles, `ai_queries`/`ai_responses`/`ai_citations` audit trail, and original uploaded PDF binaries in MinIO.

---

## 2. PostgreSQL Backup & Restore

### Backup (Custom Format, Non-Destructive)

Store backups in `backups/` (git-ignored):

```powershell
New-Item -ItemType Directory -Force -Path backups | Out-Null
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
docker exec emr-postgres pg_dump `
  -U $env:POSTGRES_USER `
  -d $env:POSTGRES_DB `
  -Fc `
  -f "/tmp/emr_pg_${stamp}.dump"
docker cp "emr-postgres:/tmp/emr_pg_${stamp}.dump" "backups/emr_pg_${stamp}.dump"
docker exec emr-postgres rm -f "/tmp/emr_pg_${stamp}.dump"
```

### Non-Destructive Restore Verification (Isolated Temporary Database)

Verify a dump into a temporary database without modifying `emr_intelligence`:

```powershell
$verifyDb = "emr_restore_verify"
docker exec emr-postgres psql -U $env:POSTGRES_USER -d postgres -c "DROP DATABASE IF EXISTS $verifyDb;"
docker exec emr-postgres psql -U $env:POSTGRES_USER -d postgres -c "CREATE DATABASE $verifyDb OWNER $env:POSTGRES_USER;"
docker cp "backups/emr_pg_${stamp}.dump" "emr-postgres:/tmp/verify_restore.dump"
docker exec emr-postgres pg_restore -U $env:POSTGRES_USER -d $verifyDb --no-owner --role=$env:POSTGRES_USER /tmp/verify_restore.dump
docker exec emr-postgres psql -U $env:POSTGRES_USER -d $verifyDb -c "SELECT count(*) AS hospitals FROM hospitals; SELECT count(*) AS chunks FROM document_chunks;"
docker exec emr-postgres rm -f /tmp/verify_restore.dump
docker exec emr-postgres psql -U $env:POSTGRES_USER -d postgres -c "DROP DATABASE IF EXISTS $verifyDb;"
```

### Full Restore (Disaster Recovery)

1. Stop `api` and `worker` processes so no writes occur during restore.
2. Restore into a clean target database created with `infrastructure/postgres/init/01-init-emr-db.sh` grants (`emr_app` non-superuser, `NOBYPASSRLS`).
3. Verify RLS (`pg_class.relrowsecurity = true` and `relforcerowsecurity = true`) on all tenant-owned tables.
4. Run `alembic current` to confirm schema version matches code.

---

## 3. MinIO Object Storage Backup & Restore

### Backup (Bucket Export / Mirror)

Using MinIO Client (`mc`) or S3-compatible Python export against private bucket `emr-documents`:

```powershell
# Using official minio/mc container on the host network/docker network:
docker run --rm --network host `
  -e "MC_HOST_local=http://$($env:MINIO_ROOT_USER):$($env:MINIO_ROOT_PASSWORD)@127.0.0.1:$($env:MINIO_API_PORT)" `
  -v "${PWD}/backups/minio:/backups/minio" `
  minio/mc mirror --overwrite "local/$($env:MINIO_BUCKET)" /backups/minio/emr-documents
```

### Restore & Integrity Verification

1. Ensure the target bucket exists and remains **private** (no anonymous/public bucket policy).
2. Mirror objects back:

```powershell
docker run --rm --network host `
  -e "MC_HOST_local=http://$($env:MINIO_ROOT_USER):$($env:MINIO_ROOT_PASSWORD)@127.0.0.1:$($env:MINIO_API_PORT)" `
  -v "${PWD}/backups/minio:/backups/minio" `
  minio/mc mirror --overwrite /backups/minio/emr-documents "local/$($env:MINIO_BUCKET)"
```

3. Verify object presence and SHA-256 consistency against `document_versions.object_key` and `document_versions.sha256` in PostgreSQL.

---

## 4. ChromaDB Recovery from Canonical PostgreSQL Chunks

Because ChromaDB only stores derived vector embeddings and ID metadata (never canonical document text), a corrupted or lost ChromaDB volume can be rebuilt deterministically after PostgreSQL is restored:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m app.rag.indexing.rebuild --reset
```

For single-tenant recovery:

```powershell
..\.venv\Scripts\python.exe -m app.rag.indexing.rebuild --hospital-id <HOSPITAL_UUID>
```

Confirm collection alignment: `EMBEDDING_MODEL_ID`, `EMBEDDING_MODEL_REVISION`, `EMBEDDING_DIMENSION`, and `EMBEDDING_PREPROCESSING_VERSION` must match the target `document_chunks` configuration.
