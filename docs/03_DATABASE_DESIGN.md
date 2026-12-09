# 03 — Database Design

## 1. Database topology

Use one PostgreSQL database named `emr_intelligence`. The six domains below are logical groupings, not separate databases.

| Domain | Representative tables |
|---|---|
| Hospital & Access | `hospitals`, `users`, `roles`, `permissions`, `user_hospital_memberships`, `user_roles`, `departments`, `staff_profiles` |
| Patient & Clinical | `patients`, `patient_identifiers`, `appointments`, `encounters`, `diagnoses`, `clinical_notes`, `admissions`, `discharges` |
| Medication & Laboratory | `medications`, `prescriptions`, `prescription_items`, `laboratory_tests`, `laboratory_results` |
| Document Intelligence | `documents`, `document_versions`, `document_pages`, `document_chunks`, `processing_jobs`, `document_entities` |
| AI & RAG | `ai_queries`, `ai_responses`, `ai_citations`, `patient_summaries`, `retrieval_runs` |
| Security & Audit | `audit_logs`, `access_events`, `security_events` |

### Schema organization decision

For the first implementation, prefer one PostgreSQL schema (usually `public`) with disciplined table prefixes/module ownership and SQLAlchemy package separation. It simplifies Alembic setup and cross-domain foreign keys for a small team. Multiple PostgreSQL schemas can improve namespace and permission separation, but increase migration, search-path and ORM configuration complexity. Revisit when the project has stable domain boundaries and a concrete need for database-level namespace separation.

## 2. Conventions

- Use UUID primary keys for major entities.
- Use `TIMESTAMPTZ` for timestamps and store UTC.
- Use `NUMERIC` for exact quantities where needed; do not use floating point for medication quantities or measured values requiring precision.
- Use explicit foreign keys and named constraints.
- Prefer `ON DELETE RESTRICT` for clinical/provenance records; use soft deletion or governed retention rather than cascading destruction.
- Include `created_at` and `updated_at` where mutable.
- Include `hospital_id` on tenant-owned records where it materially supports authorization and query planning.
- Use unique constraints scoped by tenant where identifiers are tenant-specific.
- Store enumerated lifecycle states as constrained text or PostgreSQL enums only after state vocabulary is stable.

## 3. Core entity definitions

| Table | Important columns | Notes |
|---|---|---|
| `hospitals` | `id`, `name`, `code`, `status`, timestamps | Tenant root |
| `users` | `id`, `email`, `password_hash` or external subject, `status` | No plaintext passwords |
| `roles` | `id`, `name`, `description` | Role catalog |
| `permissions` | `id`, `code`, `description` | Fine-grained permissions |
| `user_hospital_memberships` | `id`, `user_id`, `hospital_id`, `status` | User-to-tenant membership |
| `user_roles` | `id`, `membership_id`, `role_id` | Junction |
| `departments` | `id`, `hospital_id`, `name`, `code` | Tenant-owned |
| `staff_profiles` | `id`, `user_id`, `hospital_id`, `department_id`, `staff_code` | Staff identity |
| `patients` | `id`, `hospital_id`, `medical_record_number`, demographics, `status` | Tenant-scoped MRN |
| `patient_identifiers` | `id`, `patient_id`, `identifier_type`, `value` | Protect and minimize identifiers |
| `appointments` | `id`, `hospital_id`, `patient_id`, `department_id`, `provider_staff_id`, times, `status` | Scheduling |
| `encounters` | `id`, `hospital_id`, `patient_id`, `appointment_id`, `provider_staff_id`, `started_at`, `ended_at`, `status` | Clinical visit |
| `diagnoses` | `id`, `encounter_id`, `code_system`, `code`, `display`, `status` | Distinguish recorded diagnosis from model inference |
| `clinical_notes` | `id`, `encounter_id`, `author_staff_id`, `note_type`, `body`, `status` | Synthetic notes |
| `medications` | `id`, `code`, `display`, `form`, `strength` | Catalog; tenant scope only if locally managed |
| `prescriptions` | `id`, `hospital_id`, `patient_id`, `encounter_id`, `prescriber_staff_id`, `status` | Prescription header |
| `prescription_items` | `id`, `prescription_id`, `medication_id`, dose text, route, frequency, duration | Preserve source wording; no AI prescribing |
| `laboratory_tests` | `id`, `code`, `display`, `unit` | Test catalog |
| `laboratory_results` | `id`, `patient_id`, `encounter_id`, `test_id`, value, unit, reference range, observed_at, status | Keep source and interpretation distinct |
| `admissions` | `id`, `hospital_id`, `patient_id`, `admitted_at`, `ward` | Optional MVP |
| `discharges` | `id`, `admission_id`, `discharged_at`, `disposition` | Optional MVP |
| `documents` | `id`, `hospital_id`, `patient_id`, `document_type`, `status`, `created_by` | Logical document |
| `document_versions` | `id`, `document_id`, `version_number`, `object_key`, `sha256`, `mime_type`, `size_bytes`, `uploaded_at`, `processing_status` | Immutable version record |
| `document_pages` | `id`, `document_version_id`, `page_number`, `extracted_text`, `extraction_method`, `quality_score` | One row per source page |
| `document_chunks` | `id`, `document_version_id`, `document_page_id` (nullable for multi-page chunk), `chunk_index`, `text`, offsets, metadata JSONB | Canonical chunk text |
| `document_entities` | `id`, `document_version_id`, `document_page_id`, `entity_type`, `text`, offsets, normalized_value, review_status | Extracted entity is not authoritative clinical fact |
| `processing_jobs` | `id`, `document_version_id`, `job_type`, `status`, `attempt_count`, `error_code`, timestamps | Idempotent job tracking |
| `ai_queries` | `id`, `hospital_id`, `user_id`, `patient_id`, query text or protected reference, `created_at` | Apply retention/minimization |
| `retrieval_runs` | `id`, `ai_query_id`, `retriever_version`, `filters`, `created_at` | Retrieval trace |
| `ai_responses` | `id`, `ai_query_id`, `model_id`, `prompt_version`, `response_json`, `status` | Generated output |
| `ai_citations` | `id`, `ai_response_id`, `document_chunk_id`, `document_version_id`, `page_number`, `quote_hash` | Citation must resolve to source |
| `patient_summaries` | `id`, `patient_id`, `summary_type`, `content`, `generated_at`, `model_id`, `source_snapshot` | Label as AI-generated |
| `audit_logs` | `id`, `hospital_id`, `actor_user_id`, action, resource type/id, outcome, timestamp, correlation_id | Avoid storing full clinical content |

The table list is a baseline. Validate each column and relationship against the actual MVP before creating migrations.

## 4. Relationship model

```mermaid
erDiagram
  HOSPITALS ||--o{ DEPARTMENTS : contains
  HOSPITALS ||--o{ PATIENTS : registers
  USERS ||--o{ USER_HOSPITAL_MEMBERSHIPS : joins
  HOSPITALS ||--o{ USER_HOSPITAL_MEMBERSHIPS : grants
  USER_HOSPITAL_MEMBERSHIPS ||--o{ USER_ROLES : has
  ROLES ||--o{ USER_ROLES : assigned
  USERS ||--o| STAFF_PROFILES : may_have
  DEPARTMENTS ||--o{ STAFF_PROFILES : employs
  PATIENTS ||--o{ APPOINTMENTS : books
  PATIENTS ||--o{ ENCOUNTERS : has
  APPOINTMENTS o|--o| ENCOUNTERS : may_result_in
  ENCOUNTERS ||--o{ DIAGNOSES : records
  ENCOUNTERS ||--o{ CLINICAL_NOTES : documents
  PATIENTS ||--o{ PRESCRIPTIONS : receives
  PRESCRIPTIONS ||--|{ PRESCRIPTION_ITEMS : contains
  MEDICATIONS ||--o{ PRESCRIPTION_ITEMS : references
  PATIENTS ||--o{ LABORATORY_RESULTS : has
  LABORATORY_TESTS ||--o{ LABORATORY_RESULTS : defines
  PATIENTS ||--o{ DOCUMENTS : has
  DOCUMENTS ||--|{ DOCUMENT_VERSIONS : versions
  DOCUMENT_VERSIONS ||--o{ DOCUMENT_PAGES : contains
  DOCUMENT_VERSIONS ||--o{ DOCUMENT_CHUNKS : produces
  DOCUMENT_PAGES o|--o{ DOCUMENT_CHUNKS : source_page
  DOCUMENT_VERSIONS ||--o{ PROCESSING_JOBS : processed_by
  USERS ||--o{ AI_QUERIES : submits
  PATIENTS ||--o{ AI_QUERIES : scoped_to
  AI_QUERIES ||--o{ AI_RESPONSES : produces
  AI_RESPONSES ||--o{ AI_CITATIONS : cites
  DOCUMENT_CHUNKS ||--o{ AI_CITATIONS : cited_by
  USERS ||--o{ AUDIT_LOGS : performs
```

## 5. Critical relational rules

- `documents` is the logical document; each replacement/upload creates a new immutable `document_versions` row.
- `document_pages` belong to a specific version, not just the logical document.
- `document_chunks` belong to a version and retain page linkage or explicit page-span metadata. A chunk spanning pages needs `page_start` and `page_end` or a chunk-page junction table; do not force a single-page FK.
- Embeddings are derived. Store a stable vector record ID and embedding/index metadata in PostgreSQL if useful, while vectors live in ChromaDB.
- Citation rows must reference canonical chunks and exact document versions. Validate page numbers against the version's page records.
- A patient may have many documents; every document must have a tenant and patient association unless an explicitly designed non-patient document type exists.
- Use composite tenant-aware constraints or service validation so a child cannot reference a patient from a different hospital.
- Many-to-many relationships require junction tables; do not store arrays of foreign keys.

## 6. Tenant isolation and RLS

Every tenant-owned record must be scoped to a hospital. Use application authorization and PostgreSQL RLS as defense in depth. Set tenant context transaction-locally after authenticating the user, for example with `SET LOCAL app.current_hospital_id = '...'`; never trust a client-supplied tenant ID without membership verification.

Illustrative policy only:

```sql
ALTER TABLE patients ENABLE ROW LEVEL SECURITY;
ALTER TABLE patients FORCE ROW LEVEL SECURITY;

CREATE POLICY patients_tenant_policy ON patients
USING (hospital_id = current_setting('app.current_hospital_id', true)::uuid)
WITH CHECK (hospital_id = current_setting('app.current_hospital_id', true)::uuid);
```

The application DB role must not be a superuser or have `BYPASSRLS`. Test policies using the same role used by the application. RLS does not replace patient-level permission checks.

## 7. Indexes and constraints

Recommended starting indexes:
- Unique `(hospital_id, medical_record_number)` on patients.
- Index `(hospital_id, patient_id, created_at)` on relevant patient timelines.
- Index `(document_id, version_number)` unique on document versions.
- Unique `(document_version_id, page_number)` on pages.
- Unique `(document_version_id, chunk_index)` on chunks.
- Index `(hospital_id, patient_id, processing_status)` where useful.
- Index foreign keys used in joins and authorization filters.
- Index `created_at` and resource identifiers on audit logs.
- Add GIN indexes for JSONB only for demonstrated query patterns.

Avoid speculative indexes. Measure query plans.

## 8. Migrations and ORM

Use SQLAlchemy 2 typed declarative models and Alembic. Keep ORM models in domain packages, but share one metadata/base and one migration history initially. Never edit an already-applied migration; create a new migration. Review generated migrations manually. Seed data must be deterministic and synthetic.

## 9. Deletion and retention

Define retention before production-like use. Avoid cascading deletes across clinical provenance. For the prototype, implement explicit soft-delete/status transitions where needed and a documented purge workflow for synthetic test data. Ensure object deletion, DB records and vector-index deletion/rebuild are coordinated.

## 10. Open design decisions

- Whether to use composite tenant-aware foreign keys throughout or enforce some cross-tenant invariants in services plus tests.
- Whether multi-page chunks use a `document_chunk_pages` junction table.
- Whether AI query text is retained or redacted.
- Exact clinical terminology/code systems.
- Whether summaries are snapshots or dynamically regenerated.
