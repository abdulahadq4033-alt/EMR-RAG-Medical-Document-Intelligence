# Authorization and Tenant Isolation

## 1. Authentication (`backend/app/core/security.py`, `backend/app/api/routes/auth.py`)

- **Password Hashing:** `hash_password()` uses **Argon2id** (`argon2-cffi`). `verify_password()` supports both `$argon2...` hashes and `scrypt$...` hashes used by `app.database.seed`. Disabled seed accounts carry `!LOCAL_SEED_LOGIN_DISABLED` and always fail verification.
- **Timing Equalization:** On unknown emails in `POST /api/v1/auth/login`, the server executes `verify_password(payload.password, _DUMMY_ARGON2_HASH)` to equalize CPU work and prevent email enumeration.
- **In-Memory Login Rate Limiting:** `_enforce_login_rate_limit` tracks `{client_host}:{email}` attempts in a sliding window (`LOGIN_RATE_LIMIT_MAX_ATTEMPTS=10`, `LOGIN_RATE_LIMIT_WINDOW_SECONDS=60`), returning `429 RATE_LIMITED` when exceeded.
- **JWT Structure:** Custom HS256 JWT (`create_access_token`, `decode_access_token`) signed with `JWT_SECRET_KEY` (required `>= 32` bytes; `CHANGE_ME*` placeholders rejected outside `APP_ENV=test`). Claims: `sub` (`user_id`), `hospital_id`, `iat`, `exp` (`JWT_EXPIRE_MINUTES=60`).

---

## 2. Request-Time Principal & RBAC Resolution (`backend/app/api/dependencies/auth.py`)

`get_current_principal` runs on every protected route:
1. Extracts Bearer token and verifies HS256 signature & expiration (`401 UNAUTHENTICATED`).
2. Queries PostgreSQL (`UserHospitalMembership` ⋈ `User` ⋈ `Hospital`) to confirm `User.status == "active"`, `Hospital.status == "active"`, and `UserHospitalMembership.status == "active"` (`403 FORBIDDEN` if inactive/revoked).
3. Executes `SELECT set_config('app.current_hospital_id', :hid, true)` inside the transaction.
4. Loads active roles from RLS-protected `user_roles` ⋈ `roles`.

### Role-Based Access Control Matrix
| Dependency Guard | Allowed Roles | Denied Roles | Endpoints Protected |
|---|---|---|---|
| `require_clinical_read` | `platform_admin`, `hospital_admin`, `doctor`, `nurse`, `records_staff` | `auditor`, roleless | Read patients, timeline, appointments, encounters, clinical notes, documents, pages, chunks, PDF stream, `/retrieve`, `/queries`, `/ai-queries`, `/ai/health` |
| `require_clinical_write` | `platform_admin`, `hospital_admin`, `doctor`, `nurse`, `records_staff` | `auditor`, roleless | Create/update patients, create appointments, encounters, and SOAP clinical notes |
| `require_document_upload` | `platform_admin`, `hospital_admin`, `doctor`, `records_staff` | `nurse`, `auditor`, roleless | `POST /api/v1/patients/{patient_id}/documents` |

---

## 3. Multi-Layer Tenant & Patient Isolation

1. **PostgreSQL `FORCE ROW LEVEL SECURITY`:** Enabled and forced on all 17 tenant-scoped tables using `hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid`. Runtime connections use `emr_app` (`NOSUPERUSER`, `NOBYPASSRLS`).
2. **Composite Tenant Foreign Keys:** Child tables reference `(hospital_id, parent_id)` with `ON DELETE RESTRICT`, preventing cross-tenant links at the database constraint layer.
3. **Repository `hospital_id` Scoping:** All repository methods accept `hospital_id: UUID` explicitly in `WHERE` clauses.
4. **Authorize Before Retrieval & Concealment:** `StructuredRetriever.require_authorized_patient` and `DocumentService._require_patient` verify `(hospital_id, patient_id)` ownership before any retrieval or upload, returning `404 RESOURCE_NOT_FOUND` for both non-existent and cross-tenant IDs.
5. **ChromaDB Metadata Filter + PostgreSQL Revalidation:** Chroma queries pass `$and: [{"hospital_id": ...}, {"patient_id": ...}]`, and `VectorIndexService.revalidate_candidates` re-verifies every hit against PostgreSQL before any chunk text is read.
