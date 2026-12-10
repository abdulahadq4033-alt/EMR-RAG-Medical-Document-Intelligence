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
# EMR-RAG — Extended Implementation Tasks

**Scope:** Additional RAG capabilities approved after the original 15 tasks.

**Important:** Tasks 01–15 remain unchanged. These are new extensions, beginning at Task 16.

## Implementation Rules

- Follow the existing architecture and coding conventions.
- Preserve PostgreSQL as the source of truth and ChromaDB as a rebuildable vector index.
- Use local models through the existing Ollama/model gateway. No paid inference APIs.
- Do not introduce unnecessary microservices or additional infrastructure.
- Use synthetic patient data exclusively.
- Never weaken tenant isolation, citation verification, evidence-based abstention, or existing security controls.
- Each task must begin with repository inspection and a proposed implementation plan.
- Implement one task at a time. Run tests and report actual results before proceeding.
- Do not silently modify unrelated features or existing completed tasks.

---

## Task 16 — Automated RAG Evaluation Framework

**Objective:** Build an automated evaluation framework that measures retrieval quality, answer quality, citation accuracy, abstention behavior, and performance.

### 16.1 Evaluation Dataset

Create a version-controlled evaluation dataset containing synthetic medical-document scenarios.

Include:

- Direct factual questions answerable from one document.
- Questions requiring multiple pieces of evidence.
- Questions involving medications, dosages, laboratory values, and units.
- Questions involving dates and changes over time.
- Questions involving conflicting information across documents.
- Questions with missing evidence that must trigger abstention.
- Questions involving negation and clinically significant distinctions.
- Questions that attempt to retrieve information belonging to another patient or tenant.

Each evaluation case should contain:

- A unique case ID.
- Synthetic document references.
- The original query.
- Expected answer or expected abstention.
- Expected supporting evidence and page references.
- Relevant metadata and constraints.
- Evaluation category and difficulty.

Do not use real patient data.

### 16.2 Retrieval Evaluation

Implement automated retrieval metrics:

- Recall@K — whether relevant evidence appears in the retrieved results.
- Precision@K — proportion of retrieved results that are relevant.
- Mean Reciprocal Rank (MRR).
- Normalized Discounted Cumulative Gain (nDCG).
- Hit Rate@K.

Evaluate retrieval independently of generation so retrieval failures can be distinguished from generation failures.

### 16.3 Generation and Grounding Evaluation

Evaluate:

- Answer correctness against expected answers.
- Faithfulness to retrieved evidence.
- Relevance to the original question.
- Citation precision.
- Citation completeness/recall.
- Correct page attribution.
- Unsupported claim detection.
- Correct abstention when evidence is insufficient.
- Contradiction handling.

A response must not receive a good score merely because it sounds medically plausible.

### 16.4 Automated Evaluation Tools

Use a lightweight, local-first evaluation implementation.

Evaluate the suitability of:

- Ragas.
- DeepEval.
- Custom deterministic evaluation scripts.

Use deterministic checks wherever possible, especially for:

- Exact numerical values.
- Units.
- Medication dosages.
- Patient identity.
- Document and page references.
- Citation validity.
- Expected abstention.

Optional LLM-as-a-judge evaluation may use the existing local model gateway. It must be clearly separated from deterministic metrics and must not be treated as ground truth.

### 16.5 Evaluation Reports

Generate machine-readable JSON results and a human-readable summary.

Reports should include:

- Dataset version.
- Model and embedding model identifiers.
- Retrieval configuration.
- Metrics and scores.
- Failed evaluation cases.
- Latency measurements.
- Regression comparisons against previous runs.

Evaluation must run independently of the normal application request flow.

### Acceptance Criteria

- Evaluation dataset is synthetic and reproducible.
- Retrieval and generation are measured separately.
- Citation and abstention behavior are evaluated.
- Evaluation can run locally without paid APIs.
- Failed cases can be traced to their evaluation IDs.
- Baseline results are recorded before retrieval improvements.
- Existing application tests and security controls continue to pass.

---

## Task 17 — Medical Query Rewriting and Query Expansion

**Objective:** Improve retrieval when users ask vague, conversational, ambiguous, or context-dependent medical questions.

### 17.1 Query Rewriting

Introduce a query-rewriting stage before retrieval.

Examples:

- "What about his sugar?" → clarify the intended laboratory measurement using available conversation and patient context.
- "What was the previous value?" → identify the relevant measurement and temporal comparison.
- "Is it higher now?" → retrieve the relevant current and previous measurements.
- "What medication was prescribed for BP?" → identify the relevant medication evidence.

The rewritten query must improve retrieval without changing the user's intended meaning.

### 17.2 Structured Rewrite Output

The rewriting component should produce structured output containing:

- Original query.
- Rewritten standalone query.
- Detected medical entities.
- Relevant measurement or medication terms.
- Temporal constraints.
- Patient and encounter scope inherited from the authenticated request.
- Ambiguity indicators.
- Whether clarification is required.

Use Pydantic validation and enforce strict output schemas.

### 17.3 Query Preservation and Safety

The rewriting system must:

- Preserve medication names, dosages, units, dates, and negations.
- Preserve explicit patient and encounter constraints.
- Never invent clinical facts.
- Never assume a diagnosis or causal relationship.
- Never introduce unsupported dates or measurements.
- Avoid changing a question into a different clinical question.
- Retain the original query for traceability.

If the question is too ambiguous to rewrite safely, request clarification rather than guessing.

### 17.4 Retrieval Strategy

Initially, compare:

1. Retrieval using the original query.
2. Retrieval using the rewritten query.
3. Retrieval using both queries and merging their results.

Evaluate Reciprocal Rank Fusion (RRF) as a result-merging strategy.

Do not automatically adopt the strategy that retrieves the most chunks. It must improve evaluation results without increasing irrelevant evidence.

### 17.5 Evaluation

Extend Task 16's dataset with:

- Conversational follow-up questions.
- Pronoun references.
- Abbreviations.
- Misspellings.
- Ambiguous medical terminology.
- Temporal comparisons.
- Queries containing negation.
- Questions where rewriting must not change the original meaning.

Measure retrieval improvement and semantic preservation.

### Acceptance Criteria

- Original query is always preserved.
- Rewritten queries are schema-validated.
- Clinical constraints are preserved.
- Ambiguous queries can trigger clarification.
- Rewriting failures fall back safely to the original query.
- Automated evaluation demonstrates whether rewriting improves retrieval.
- Existing citation and abstention safeguards remain intact.

---

## Task 18 — Hybrid Retrieval: Dense + Sparse Search

**Objective:** Combine semantic vector retrieval with lexical retrieval to improve matching of exact medical terminology.

Dense retrieval is useful for semantic similarity. Sparse retrieval is useful for exact terms, medication names, measurements, abbreviations, and identifiers.

### 18.1 Sparse Retrieval

Investigate a local BM25 implementation compatible with the existing architecture.

Evaluate:

- Exact medical terms.
- Medication names.
- Laboratory test names.
- Numerical values and units.
- Abbreviations.
- Document identifiers and section terminology.

Do not introduce a new external search service unless technically necessary.

### 18.2 Hybrid Retrieval

Combine:

- Existing ChromaDB dense retrieval.
- BM25 sparse retrieval.
- Metadata filtering.
- PostgreSQL evidence validation.

Evaluate Reciprocal Rank Fusion (RRF) to combine dense and sparse result rankings.

### 18.3 Security and Correctness

- Apply patient and tenant authorization before evidence is returned.
- Preserve existing PostgreSQL chunk verification.
- Do not allow sparse retrieval to bypass metadata restrictions.
- Preserve document version and page provenance.
- Ensure deleted or superseded documents cannot reappear as valid evidence.

### Acceptance Criteria

- Dense-only and hybrid retrieval can be compared.
- Hybrid retrieval improves relevant evaluation metrics or has a documented reason for adoption.
- Exact-term retrieval is tested.
- Tenant isolation and citation validation remain unchanged.
- No external paid search infrastructure is required.

---

## Task 19 — Cross-Encoder Reranking

**Objective:** Improve the relevance ordering of retrieved evidence before it is passed to the generation model.

### 19.1 Reranking Pipeline

Implement an optional reranking stage:

1. Retrieve candidate chunks.
2. Apply authorization and metadata validation.
3. Score query–chunk relevance using a cross-encoder.
4. Sort candidates by reranking score.
5. Select the final evidence set.
6. Pass validated evidence to the existing generation pipeline.

### 19.2 Model Investigation

Benchmark lightweight local rerankers, including:

- `cross-encoder/ms-marco-MiniLM-L-6-v2`
- `BAAI/bge-reranker-v2-m3`

These are candidates, not mandatory dependencies.

Measure CPU latency, RAM usage, model size, and retrieval quality on the development laptop.

Do not assume a larger reranker is better for this project's hardware constraints.

### 19.3 Evaluation

Compare:

- Dense retrieval without reranking.
- Hybrid retrieval without reranking.
- Retrieval with reranking.

Use the Task 16 evaluation framework.

### Acceptance Criteria

- Reranking is configurable and can be disabled.
- It improves ranking metrics or answer grounding sufficiently to justify its overhead.
- Model loading and inference do not destabilize the application.
- Reranking does not alter evidence provenance.
- Existing security controls remain intact.

---

## Task 20 — Parent-Child and Context-Aware Retrieval

**Objective:** Improve retrieval precision without losing the surrounding clinical context required to interpret evidence correctly.

### 20.1 Parent-Child Chunking

Investigate a parent-child retrieval strategy:

- Smaller child chunks are indexed and searched.
- Relevant child chunks identify their corresponding parent context.
- The system retrieves the appropriate parent context for generation.
- Citations still point to the original document, page, and verifiable evidence span.

Do not replace the existing page-aware chunking without proving that the new strategy is better.

### 20.2 Contextual Metadata

Improve the use of existing document metadata.

Where available, associate chunks with:

- Document type.
- Report date.
- Encounter.
- Section heading.
- Page number.
- Relevant medical entities.
- Parent document and version.

Prefer deterministic metadata extraction where possible.

### 20.3 Table-Aware Retrieval

Investigate better handling of tables in medical documents.

Preserve relationships between:

- Test names.
- Measured values.
- Units.
- Reference ranges.
- Dates.
- Table headers.

A retrieved value without its corresponding label or unit must not be treated as sufficient evidence.

### Acceptance Criteria

- Parent-child relationships are traceable.
- Page-specific citation verification still works.
- Table values retain their labels and units.
- Context expansion does not expose unrelated patient information.
- Evaluation demonstrates measurable improvement before replacing existing behavior.

---

## Task 21 — Temporal and Contradiction-Aware RAG

**Objective:** Improve the system's ability to handle medical information that changes over time or conflicts across documents.

### 21.1 Temporal Retrieval

Support questions such as:

- What was the previous glucose measurement?
- How has the measurement changed?
- Which medication was documented in the earlier encounter?
- What is the latest available report?

Use document dates, encounter dates, and evidence timestamps.

Distinguish between:

- Document creation date.
- Encounter date.
- Measurement date.
- Medication start or end date, when explicitly available.

Never infer a date that is not supported by source evidence.

### 21.2 Contradiction Detection

Identify when multiple documents contain conflicting information.

Examples:

- Different medication dosages in separate records.
- Conflicting laboratory values for the same measurement period.
- Different recorded clinical details.
- Updated and superseded reports.

The system should expose conflicting evidence with its source and date rather than silently selecting one answer.

### 21.3 Evidence Precedence

Develop explicit, configurable rules for interpreting source precedence.

Do not assume that the newest document is always correct.

Where precedence cannot be established, report the conflict and preserve both sources.

### Acceptance Criteria

- Temporal queries are evaluated against synthetic multi-document cases.
- Dates are sourced and traceable.
- Conflicting evidence is surfaced.
- No unsupported clinical conclusion is generated.
- Citation verification and abstention behavior remain intact.

---

## Final Completion Criteria for These Extensions

The extended RAG implementation should demonstrate:

1. Automated, repeatable RAG evaluation.
2. Measurable retrieval and generation quality.
3. Safe query rewriting.
4. Dense and sparse hybrid retrieval.
5. Optional reranking with measured hardware overhead.
6. Context-preserving retrieval.
7. Temporal and contradiction-aware evidence handling.
8. Preserved citation provenance and page accuracy.
9. Preserved patient and tenant isolation.
10. Local execution without paid inference APIs.

**Engineering principle:** Do not add a technique merely because it is popular in RAG research. Every additional component must demonstrate measurable value through the evaluation framework, justify its latency and memory overhead, and preserve the existing security and evidence guarantees.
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
