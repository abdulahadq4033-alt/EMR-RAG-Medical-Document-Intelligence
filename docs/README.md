# Documentation Index — EMR-RAG Medical Document Intelligence

This documentation describes the **as-built implementation** of **EMR-RAG-Medical-Document-Intelligence**, audited directly against the source code, database migrations, configuration templates, frontend components, and automated test suites.

> **Synthetic-Data & Educational Notice:** This prototype operates strictly on synthetic patient data and is not clinically validated or certified for real-world Protected Health Information (PHI).

## Documentation Map

### Architecture
- [System Architecture](architecture/SYSTEM_ARCHITECTURE.md) — High-level modular monolith, framework-independent component boundaries, infrastructure topology, and architectural decisions.
- [Backend Architecture](architecture/BACKEND_ARCHITECTURE.md) — FastAPI factory, middleware, dependency injection, service/repository layering, Celery worker architecture, and observability.
- [Data Flow](architecture/DATA_FLOW.md) — End-to-end synchronous and asynchronous data flows with sequence and flow diagrams.
- [Database Architecture](architecture/DATABASE_ARCHITECTURE.md) — PostgreSQL 17 schema (21 tables, 17 `FORCE RLS` policies), MinIO object storage, ChromaDB derived vector index, internal SQLite role, Redis, and backup/recovery procedures.

### RAG Pipeline
- [RAG Overview](rag/RAG_OVERVIEW.md) — End-to-end RAG architecture, design rationale, and implemented vs. unimplemented techniques.
- [Document Ingestion](rag/DOCUMENT_INGESTION.md) — PDF validation, private MinIO persistence, PyMuPDF native extraction, selective Tesseract OCR, quality scoring, and Celery retries.
- [Chunking and Embeddings](rag/CHUNKING_AND_EMBEDDINGS.md) — `StructureAwareChunker`, table-header preservation, multi-page provenance, deterministic metadata extraction, SentenceTransformers, and SHA-256 hash test adapter.
- [Retrieval Strategies](rag/RETRIEVAL_STRATEGIES.md) — Structured PostgreSQL retrieval, Okapi BM25, dense ChromaDB search, parent-child retrieval, temporal selection, and explicit verification of unimplemented techniques (MMR, HyDE, contextual compression).
- [Hybrid Retrieval and RRF](rag/HYBRID_RETRIEVAL_AND_RRF.md) — `hybrid-bm25-rrf-v2`, Reciprocal Rank Fusion (`k=60`), `dual_rrf` query-variant merging, and graceful outage degradation.
- [Query Planning](rag/QUERY_PLANNING.md) — Input sanitization, safe medical query rewriting (`QueryRewriteResult`), preservation validation, and the 8 `QueryTaskType` classifications.
- [Context Assembly](rag/CONTEXT_ASSEMBLY.md) — Character budgeting (`LLM_MAX_CONTEXT_CHARS`), XML serialization, task-aware prioritization, table completeness checks, and conflict injection.
- [Generation and Citations](rag/GENERATION_AND_CITATIONS.md) — `ModelGatewayProtocol` (`OllamaModelGateway` & `OpenAICompatibleGateway`), `grounded-emr-v1` prompt, `DraftGenerationOutput`, `ServerCitationResolver`, evidence statuses, and abstention.

### Security & Guardrails
- [Guardrails](security/GUARDRAILS.md) — Complete 16-control guardrail audit (risk, mechanism, code location, trigger behavior, and known limitations).
- [Authorization and Tenant Isolation](security/AUTHORIZATION_AND_TENANT_ISOLATION.md) — HS256 JWT authentication, Argon2id/scrypt verification, RBAC roles, PostgreSQL `FORCE RLS`, composite tenant FKs, and authorize-before-retrieval enforcement.
- [Data Privacy and PHI](security/DATA_PRIVACY_AND_PHI.md) — Synthetic-only data policy, structured JSON log redaction (`SENSITIVE_KEY_FRAGMENTS`), low-cardinality metrics, and private MinIO streaming.
- [Evidence Validation](security/EVIDENCE_VALIDATION.md) — Server-side citation provenance resolution, structured reference checking, numeric measurement grounding, and non-silent contradiction disclosure.

### API Reference
- [API Reference](api/API_REFERENCE.md) — Complete inventory of implemented FastAPI endpoints under `/api/v1`, auth requirements, and pagination.
- [Request and Response Formats](api/REQUEST_RESPONSE_FORMATS.md) — Exact Pydantic v2 request/response payloads and JSON examples.
- [Error Handling](api/ERROR_HANDLING.md) — Standardized error envelope, `AppError` mapping, HTTP status codes, and dependency failure behavior.

### Development & Operations
- [Installation](development/INSTALLATION.md) — Prerequisites, Python/Node setup, Docker Compose services, Alembic migrations, synthetic seeding, and running services locally.
- [Configuration](development/CONFIGURATION.md) — Complete reference of environment variables in `.env.example` and `Settings` (`backend/app/core/config.py`).
- [Local Model Setup](development/LOCAL_MODEL_SETUP.md) — Ollama setup, MedGemma 2 E4B verification gate, 4 GB VRAM tuning, offline SentenceTransformer caching, and Tesseract OCR setup.
- [Testing and Evaluation](development/TESTING.md) — Pytest unit/API/security/integration suites, Vitest frontend tests, and the automated RAG evaluation CLI & recorded baselines.
- [Build Progress](development/BUILD_PROGRESS.md) — Verified completion status across Tasks 01–15 and Extended Tasks 16–21.

### Limitations & Roadmap
- [Current Limitations](limitations/CURRENT_LIMITATIONS.md) — Technical, architectural, hardware, security, and unimplemented-module limitations.
- [Future Roadmap](limitations/FUTURE_ROADMAP.md) — Recommended engineering next steps grounded in current repository gaps.
