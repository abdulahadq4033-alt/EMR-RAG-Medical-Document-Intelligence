# API Reference

All endpoints are served under `API_V1_PREFIX=/api/v1`. Interactive OpenAPI documentation is available at `/api/v1/docs` and `/api/v1/openapi.json`.

- **Authentication:** Protected endpoints require `Authorization: Bearer <JWT>`.
- **Tenant Binding:** The authenticated hospital (`hospital_id`) is derived strictly from the signed JWT and verified against PostgreSQL `UserHospitalMembership`, never from client-supplied headers or URL parameters.
- **Pagination:** Collection endpoints accept `limit` (`1..100`, default `20`) and `offset` (`>= 0`, default `0`).

---

## 1. Authentication (`/auth`)

| Method | Path | Auth / Role | Purpose | Source |
|---|---|---|---|---|
| `POST` | `/api/v1/auth/login` | Public (rate-limited) | Verify email/password + optional `hospital_code`, return Bearer JWT & session info | `routes/auth.py` |
| `GET` | `/api/v1/auth/me` | `get_current_principal` | Return authenticated user, active hospital tenant, and roles | `routes/auth.py` |
| `POST` | `/api/v1/auth/logout` | `get_current_principal` | Acknowledge stateless client sign-out | `routes/auth.py` |

---

## 2. Health & Observability (`/health`, `/metrics`)

| Method | Path | Auth / Role | Purpose | Source |
|---|---|---|---|---|
| `GET` | `/api/v1/health/live` | Public | Process liveness (`status`, `service`, `version`, `environment`) | `routes/health.py` |
| `GET` | `/api/v1/health/ready` | Public | Database connectivity readiness (`200` or `503`) | `routes/health.py` |
| `GET` | `/api/v1/health/dependencies` | Public | Probes DB, Redis, MinIO, ChromaDB, Celery worker, LLM gateway (`ready`/`degraded`/`not_ready`) | `routes/health.py` |
| `GET` | `/api/v1/metrics` | Public | Low-cardinality metrics (`?format=prometheus` default or `?format=json`) | `routes/health.py` |

---

## 3. Patients, Appointments, Encounters & SOAP Clinical Notes

| Method | Path | Auth / Role | Purpose | Source |
|---|---|---|---|---|
| `GET` | `/api/v1/patients` | `require_clinical_read` | Paginated tenant patient list (`?search=`, MRN/name `ILIKE`) | `routes/patients.py` |
| `POST` | `/api/v1/patients` | `require_clinical_write` | Create synthetic patient (`201 Created`, `409` on duplicate MRN) | `routes/patients.py` |
| `GET` | `/api/v1/patients/{patient_id}` | `require_clinical_read` | Fetch patient demographics (`404` if missing/cross-tenant) | `routes/patients.py` |
| `PATCH` | `/api/v1/patients/{patient_id}` | `require_clinical_write` | Partial update of patient demographics/status | `routes/patients.py` |
| `GET` | `/api/v1/patients/{patient_id}/timeline` | `require_clinical_read` | Chronological appointments + encounters ordered newest-first | `routes/patients.py` |
| `GET` | `/api/v1/patients/{patient_id}/appointments` | `require_clinical_read` | List patient appointments | `routes/patients.py` |
| `POST` | `/api/v1/patients/{patient_id}/appointments` | `require_clinical_write` | Schedule appointment (`201 Created`) | `routes/patients.py` |
| `GET` | `/api/v1/patients/{patient_id}/encounters` | `require_clinical_read` | List patient encounters | `routes/patients.py` |
| `POST` | `/api/v1/patients/{patient_id}/encounters` | `require_clinical_write` | Create encounter (`201 Created`) | `routes/patients.py` |
| `GET` | `/api/v1/encounters` | `require_clinical_read` | List all encounters within the hospital | `routes/patients.py` |
| `GET` | `/api/v1/patients/{patient_id}/clinical-notes` | `require_clinical_read` | List patient SOAP/clinical notes | `routes/patients.py` |
| `POST` | `/api/v1/patients/{patient_id}/clinical-notes` | `require_clinical_write` | Create draft or final SOAP note + vitals (`201 Created`, auto-creates encounter if omitted) | `routes/patients.py` |
| `GET` | `/api/v1/clinical-notes` | `require_clinical_read` | List all clinical notes within the hospital | `routes/patients.py` |
| `PATCH` | `/api/v1/clinical-notes/{note_id}` | `require_clinical_write` | Update draft SOAP note or finalize (`409` if already `final`) | `routes/patients.py` |

---

## 4. Documents, Pages, Chunks & Processing Jobs

| Method | Path | Auth / Role | Purpose | Source |
|---|---|---|---|---|
| `POST` | `/api/v1/patients/{patient_id}/documents` | `require_document_upload` | Upload PDF (`202 Accepted`), store in MinIO, enqueue Celery ingestion | `routes/documents.py` |
| `GET` | `/api/v1/patients/{patient_id}/documents` | `require_clinical_read` | List documents for a patient | `routes/documents.py` |
| `GET` | `/api/v1/documents` | `require_clinical_read` | List all documents in the hospital | `routes/documents.py` |
| `GET` | `/api/v1/documents/{document_id}` | `require_clinical_read` | Get document metadata | `routes/documents.py` |
| `GET` | `/api/v1/documents/{document_id}/versions` | `require_clinical_read` | List immutable versions (omits `object_key`) | `routes/documents.py` |
| `GET` | `/api/v1/processing-jobs` | `require_clinical_read` | List recent ingestion jobs in the hospital | `routes/documents.py` |
| `GET` | `/api/v1/processing-jobs/{job_id}` | `require_clinical_read` | Poll status of a processing job | `routes/documents.py` |
| `GET` | `/api/v1/document-versions/{version_id}/pages` | `require_clinical_read` | List extracted pages with quality scores and warnings | `routes/documents.py` |
| `GET` | `/api/v1/document-versions/{version_id}/pages/{page_number}` | `require_clinical_read` | Fetch a single extracted page | `routes/documents.py` |
| `GET` | `/api/v1/document-versions/{version_id}/chunks` | `require_clinical_read` | List canonical chunks, metadata, and `page_links` | `routes/documents.py` |
| `GET` | `/api/v1/document-versions/{version_id}/content` | `require_clinical_read` | Stream inline PDF bytes (`Content-Security-Policy: sandbox`) | `routes/documents.py` |

---

## 5. Authorized Retrieval & Grounded RAG Queries

| Method | Path | Auth / Role | Purpose | Source |
|---|---|---|---|---|
| `POST` | `/api/v1/patients/{patient_id}/retrieve` | `require_clinical_read` | Execute authorized retrieval (no LLM generation) | `routes/retrieval.py` |
| `GET` | `/api/v1/ai/health` | `require_clinical_read` | Probe model gateway availability, model presence, and verification status | `routes/queries.py` |
| `POST` | `/api/v1/patients/{patient_id}/queries` | `require_clinical_read` | Execute authorized retrieval + grounded generation + citation checks | `routes/queries.py` |
| `GET` | `/api/v1/ai-queries` | `require_clinical_read` | List persisted RAG queries (`?patient_id=` optional) | `routes/queries.py` |
| `GET` | `/api/v1/ai-queries/{query_id}` | `require_clinical_read` | Retrieve persisted query result and verified citations | `routes/queries.py` |

> **Not Implemented:** `/api/v1/audit-events` and dedicated `/api/v1/departments` or `/api/v1/staff` endpoints do not exist in the current backend routes.
