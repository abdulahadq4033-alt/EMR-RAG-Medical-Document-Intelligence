# 01 — Project Requirements

## 1. Purpose

Build a local-first educational EMR intelligence application that combines structured patient records with unstructured medical documents. Users with authorized access can search a synthetic patient record, inspect source documents, and ask evidence-grounded questions with verifiable citations.

This is a research and engineering prototype. It must not diagnose, recommend treatment, prescribe medication, triage emergencies, or replace qualified clinical judgment.

## 2. Problem statement

Medical information is often distributed across structured records and documents such as laboratory reports, prescriptions, discharge summaries and clinical notes. A useful information-retrieval system must preserve source provenance, respect patient access boundaries, and disclose when evidence is absent or contradictory. A generic PDF chatbot is insufficient because it does not reliably model patient identity, structured data, document versions, access control, or evidence lineage.

## 3. Goals

- Maintain synthetic hospital, staff, patient and encounter records.
- Upload and manage multiple documents per patient.
- Extract text from digital PDFs and use OCR for scanned pages.
- Preserve document version, page and chunk provenance.
- Index chunks for semantic retrieval while keeping canonical data in PostgreSQL.
- Combine structured database queries with document retrieval.
- Generate answers constrained to retrieved evidence.
- Display citations that resolve to the correct document and page.
- Detect missing, conflicting, stale or low-quality evidence.
- Enforce hospital- and patient-level authorization.
- Audit sensitive access and AI-assisted queries.
- Run with free/open-source components and local inference where practical.

## 4. Non-goals

- Clinical diagnosis, treatment recommendations, prescribing or triage.
- Real patient data or production hospital deployment.
- Regulatory compliance claims or clinical validation.
- Autonomous modification of clinical records.
- Replacing an EMR, laboratory information system or hospital information system.
- Guaranteed medical correctness from a domain-specific model.
- Microservice deployment for the initial prototype.

## 5. Users and roles

| Role | Intended permissions |
|---|---|
| Platform administrator | Configure synthetic tenant instances and manage platform settings |
| Hospital administrator | Manage users, departments and tenant-level settings |
| Doctor | View authorized patient records and documents; inspect evidence |
| Nurse / clinical staff | View records within assigned scope, subject to policy |
| Records staff | Upload and manage documents within assigned scope |
| Auditor | Read permitted audit events without unrestricted clinical access |

The exact permission matrix must be finalized before enabling access. A role name alone must not grant access to every patient in a tenant.

## 6. Functional requirements

### Identity and tenancy
- FR-001: Authenticate users.
- FR-002: Associate users with one or more hospitals/tenants.
- FR-003: Enforce role and resource-level authorization server-side.
- FR-004: Record security-relevant access and administrative actions.

### EMR records
- FR-010: Create and retrieve synthetic patients.
- FR-011: Manage departments and staff.
- FR-012: Manage appointments and encounters.
- FR-013: Store diagnoses, clinical notes, prescriptions and medication references.
- FR-014: Store laboratory test definitions and results.
- FR-015: Represent admissions and discharges where included in MVP.

### Documents
- FR-020: Upload supported PDF files.
- FR-021: Validate size, type and content before processing.
- FR-022: Store original bytes in private object storage.
- FR-023: Track document versions and processing states.
- FR-024: Extract page-level text and OCR scanned pages.
- FR-025: Preserve page, chunk and source references.
- FR-026: Retry transient processing failures safely.
- FR-027: Allow authorized users to inspect processing status and source pages.

### RAG
- FR-030: Scope every query to an authorized hospital and patient/resource set.
- FR-031: Retrieve structured EMR facts and unstructured document evidence.
- FR-032: Support metadata-filtered vector retrieval and lexical retrieval where implemented.
- FR-033: Rerank candidate evidence.
- FR-034: Generate answers using only supplied evidence.
- FR-035: Return citations linked to document version and page.
- FR-036: State when evidence is missing, contradictory, unreadable or insufficient.
- FR-037: Persist query/response metadata and audit events according to retention policy.

### Guardrails
- FR-040: Validate input schema and query scope.
- FR-041: Treat uploaded documents as untrusted data, not instructions.
- FR-042: Validate model output schema and citation references.
- FR-043: Prevent unauthorized data from entering prompts or responses.
- FR-044: Refuse or safely redirect diagnostic and prescribing requests.

## 7. Non-functional requirements

- Security: deny by default; tenant and patient isolation; private object storage.
- Privacy: synthetic data only; no patient content in ordinary application logs.
- Reliability: idempotent processing jobs and recoverable indexing.
- Traceability: retain provenance from answer claim to chunk, page, version and original object.
- Maintainability: modular monolith, typed contracts, migrations and automated tests.
- Performance: show asynchronous processing status; do not block API requests on OCR or embedding.
- Portability: local Docker Compose deployment; avoid dependence on paid managed services.
- Accessibility: keyboard-accessible UI, readable evidence and clear error states.
- Reproducibility: record model, embedding, chunking and prompt versions for evaluation.

## 8. MVP boundary

The 48-hour challenge MVP should prioritize a narrow vertical slice:
1. FastAPI service and PostgreSQL connection.
2. Synthetic tenant, user and patient records.
3. Secure PDF upload and MinIO storage.
4. Text extraction with OCR fallback.
5. Canonical page/chunk persistence.
6. Embedding and ChromaDB indexing.
7. Authorized patient-scoped retrieval.
8. Grounded answer with document/page citations.
9. Basic input/output validation and audit event.
10. Minimal React UI to upload, monitor and query.

Advanced clinical entity normalization, complex contradiction resolution, multi-hospital administration, full observability and production hardening may be staged later.

## 9. Acceptance criteria

- A synthetic patient can be created and retrieved only by authorized users.
- A supported PDF can be uploaded and tracked.
- Digital text and OCR text are distinguishable in provenance.
- Every indexed chunk links to a document version and page.
- A patient-scoped query cannot retrieve another patient's evidence.
- An answer citation resolves to a stored source page.
- Unsupported questions return an explicit insufficient-evidence response.
- Failed indexing can be retried without duplicating canonical chunks.
- Tests cover tenant isolation and citation integrity.
- The UI never presents model output as a clinical decision.

## 10. Assumptions and open decisions

- Authentication provider and exact login flow are not yet fixed.
- PostgreSQL schema organization (single `public` schema vs multiple schemas) must be decided before migrations.
- MedGemma 2 E4B is a candidate only; runtime, quantization, license and hardware compatibility require verification.
- Embedding model, reranker and vector-store version require benchmark-based selection.
- Retention, deletion and backup policies must be specified even for synthetic data.
