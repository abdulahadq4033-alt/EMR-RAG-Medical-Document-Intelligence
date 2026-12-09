# 13 — Antigravity Task Prompts

## Operating rule

Give Antigravity one task at a time. It must inspect the repository, propose a plan, wait for approval before broad edits, implement only the task, run tests and report actual results. The developer must review every diff.

---

## Task 01 — Repository and environment audit

**Copy-ready prompt**

> You are working on the existing EMR-RAG-Medical-Document-Intelligence repository. Read `README.md`, `requirements.txt`, `.gitignore`, `project_structure.py` and the `docs/` specifications before making changes.
>
> Objective: audit the repository and local development environment only. Do not implement application features or rewrite files.
>
> Inspect the directory tree, Python version, virtual environment status, dependency declarations, existing frontend/backend files, environment templates and infrastructure configuration. Identify missing or conflicting items relative to the documentation.
>
> Return: (1) concise audit, (2) exact files inspected, (3) risks and inconsistencies, (4) recommended minimal changes, (5) commands to verify environment. Do not claim a command was run unless it was actually run. Wait for approval before modifying files.

## Task 02 — Backend foundation

> Objective: create the minimal FastAPI backend foundation in the existing `backend/` directory.
>
> First inspect current files and `docs/02_SYSTEM_ARCHITECTURE.md`, `docs/04_API_SPECIFICATION.md` and `docs/implementation/CODING_CONVENTIONS.md`.
>
> Implement only: application entry point, typed settings, structured logging setup, request correlation ID middleware, liveness endpoint, consistent exception handlers and a minimal readiness endpoint that reports dependency state without leaking secrets.
>
> Use existing dependencies where possible. Do not add a database, authentication, RAG or document-processing implementation in this task. Do not overwrite existing work. Add focused tests and update dependency declarations only if necessary.
>
> Acceptance: app imports, starts locally, health endpoints behave as documented, invalid configuration fails clearly, tests pass. Report changed files, commands and actual test results.

## Task 03 — PostgreSQL foundation

> Objective: establish SQLAlchemy 2 and Alembic infrastructure.
>
> Inspect existing backend and `docs/03_DATABASE_DESIGN.md`, `docs/database/MIGRATION_STRATEGY.md` and `docs/security/TENANT_ISOLATION.md`.
>
> Implement shared SQLAlchemy engine/session configuration, declarative base, naming conventions for constraints, transaction/session dependency, Alembic configuration and a database readiness check. Use environment-based configuration. Do not create all EMR tables yet.
>
> Do not use a superuser application account. Do not hardcode credentials. Do not run destructive migrations. Add tests for configuration and session lifecycle using appropriate test setup.
>
> Acceptance: Alembic can generate/apply a harmless initial migration against a local test database; app handles unavailable DB safely; tests pass. Explain transaction boundaries and cleanup.

## Task 04 — Initial tenant schema

> Objective: implement the minimum hospital and identity schema described in `docs/03_DATABASE_DESIGN.md`.
>
> Inspect existing models and migrations first. Implement only `hospitals`, `users`, `roles`, `permissions`, `user_hospital_memberships`, `user_roles` and `departments`, with UUID keys, timestamps, constraints and explicit relationships. Keep one PostgreSQL database. Do not invent a complete authentication flow in this task.
>
> Add Alembic migration, model tests and tenant-consistency constraints where designed. Review generated migration manually. Never use real personal data.
>
> Acceptance: clean database migration succeeds; constraints reject invalid relationships; tests pass; model names/columns match documentation. Report any schema decisions requiring approval.

## Task 05 — Synthetic seed data

> Objective: create deterministic synthetic seed data for one or more test hospitals, users, memberships, roles and departments.
>
> Inspect current seed tooling and `docs/01_PROJECT_REQUIREMENTS.md`, `docs/03_DATABASE_DESIGN.md` and `docs/08_SECURITY_ARCHITECTURE.md`.
>
> Use obviously fictional values and stable IDs where practical. Make seeding idempotent. Never use real patient or staff data. Do not put credentials or production secrets in source control. If login credentials are needed for local testing, document a safe local-only method.
>
> Acceptance: running the seed command twice does not duplicate records; seeded relationships are valid; tests prove idempotency.

## Task 06 — Patient and clinical records

> Implement the MVP patient, appointment and encounter tables/services/endpoints in accordance with the approved schema and API specification. Enforce tenant and patient authorization server-side. Add migrations and tests for cross-tenant access denial. Do not implement AI retrieval yet.

## Task 07 — Document upload and object storage

> Implement authorized PDF upload, file validation, private MinIO storage, document and version records, checksum, job state and upload response. Use server-generated object keys. Add size/type limits and tests for malformed files and unauthorized patient access. Do not run OCR inline in the request.

## Task 08 — Background processing and extraction

> Implement Celery task infrastructure, idempotent document processing, PyMuPDF page extraction and OCR fallback for low-text pages. Preserve page provenance and extraction quality. Add retry classification and tests with synthetic fixture PDFs. Tesseract executable availability must be checked explicitly.

## Task 09 — Chunking and embeddings

> Implement configurable structure-aware chunking and a separate embedding adapter. Persist canonical chunks and provenance in PostgreSQL. Record model/chunker versions. Add deterministic tests and avoid duplicate chunks on retry. Do not assume the generation model provides embeddings.

## Task 10 — ChromaDB indexing and rebuild

> Implement ChromaDB upsert using stable chunk IDs and mandatory tenant/patient/document metadata. Keep canonical chunk text in PostgreSQL. Implement an index rebuild command from canonical chunks. Revalidate candidate chunk ownership in PostgreSQL before use. Add outage and duplicate-index tests.

## Task 11 — Authorized RAG retrieval

> Implement patient-scoped query planning, structured PostgreSQL retrieval and vector retrieval. Enforce authorization before retrieval and revalidate candidate chunks before context assembly. Add hybrid retrieval/reranking only where dependencies and benchmarks support them. Do not generate answers yet. Test cross-patient and cross-tenant leakage; expected leakage is zero.

## Task 12 — Model gateway and grounded generation

> Implement a provider-neutral generation interface with timeout, health check and model metadata. Keep model selection configurable. Treat MedGemma 2 E4B as unverified until runtime, license and hardware checks are completed. Generate structured answers from supplied evidence only. Add output schema validation and insufficient-evidence behavior.

## Task 13 — Citation and output guardrails

> Implement server-side citation resolution against canonical chunk, document version and page records. Reject forged, missing, unauthorized or mismatched citations. Add evidence-status and limitation fields. Enforce the project's non-diagnostic/non-prescribing scope. Add adversarial tests for unsupported claims and invalid citations.

## Task 14 — Frontend vertical slice

> Implement the smallest React/TypeScript workflow: select patient, upload PDF, view processing status, submit a patient-scoped question and inspect citations. Follow `docs/09_FRONTEND_DESIGN.md`. Do not duplicate backend authorization in UI or store sensitive patient content in local storage. Add loading, error and empty states.

## Task 15 — Hardening and observability

> Add the agreed security tests, structured redacted logs, metrics and operational health checks. Review backup/restore procedures and dependency versions. Do not claim compliance or production readiness. Report remaining risks and measured performance.

---

## Required report after every task

Antigravity must report:
1. What changed.
2. Files created/modified.
3. Dependencies added/removed and why.
4. Commands actually run.
5. Test results, including failures.
6. Acceptance criteria status.
7. Known limitations.
8. Next recommended task.

The developer must update `implementation/BUILD_PROGRESS.md` only after independently reviewing and verifying the work.
