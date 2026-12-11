# Build Progress

> Verified directly against the repository codebase, migrations, frontend, evaluation baselines, and automated test execution.

## Current Status
- **Core Implementation (Tasks 01–15):** **Complete** (including Task 14 React/TypeScript frontend vertical slice + SOAP clinical notes, and Task 15 security hardening, redacted logging, Prometheus/JSON metrics, and backup/restore tests).
- **Extended RAG Capabilities (Tasks 16–21):** **Complete** (evaluation framework, safe query rewriting, Okapi BM25 hybrid retrieval, optional cross-encoder reranking, optional parent-child & table-aware retrieval, and temporal & contradiction-aware RAG).
- **Final Documentation Phase:** **Complete** (`README.md` and `docs/` audited and rewritten against actual source code).

---

## Core Tasks Checklist (Tasks 01–15)

- [x] **Task 01 — Repository & Environment Audit:** Project layout, `.env.example`, `docker-compose.yml`, `requirements.txt`.
- [x] **Task 02 — Backend Foundation:** FastAPI `create_app()`, Pydantic `Settings`, structured JSON logging, `X-Request-ID`, exception envelope, `/health/live` & `/health/ready`.
- [x] **Task 03 — PostgreSQL Foundation:** SQLAlchemy 2 engine/pool, `SessionLocal`, `get_db()`, `session_scope()`, Alembic configuration, `01-init-emr-db.sh` (`emr_app` `NOBYPASSRLS`).
- [x] **Task 04 — Initial Tenant Schema:** Migration `20261209_0001` (`hospitals`, `users`, `roles`, `permissions`, `user_hospital_memberships`, `user_roles`, `departments`) + `FORCE RLS`.
- [x] **Task 05 — Synthetic Seed Data:** Idempotent CLI `app.database.seed` with `SYNTH-HOSP-A`, `SYNTH-HOSP-B`, synthetic roles/permissions, and `@emr-seed.invalid` accounts.
- [x] **Task 06 — Patient & Clinical Records:** Migrations `0002` & `0007` (`staff_profiles`, `patients`, `appointments`, `encounters`, `clinical_notes`), `ClinicalRecordService`, REST endpoints.
- [x] **Task 07 — Document Upload & Object Storage:** Migration `0003` (`documents`, `document_versions`, `processing_jobs`), `validate_pdf_upload`, `MinioObjectStorage`, `/documents` endpoints.
- [x] **Task 08 — Background Processing & Extraction:** Celery app + retry policy, `DocumentIngestionProcessor`, `PdfPageExtractor` (PyMuPDF), `TesseractOcrEngine`, migration `0004` (`document_pages`).
- [x] **Task 09 — Chunking & Embeddings:** Migration `0005` (`document_chunks`, `document_chunk_pages`), `StructureAwareChunker`, `DocumentChunkingService`, `SentenceTransformerEmbeddingAdapter` + `DeterministicHashEmbeddingAdapter`.
- [x] **Task 10 — ChromaDB Indexing & Rebuild:** `ChromaVectorIndex`, `VectorIndexService` (with PostgreSQL revalidation), CLI `app.rag.indexing.rebuild`.
- [x] **Task 11 — Authorized RAG Retrieval:** `StructuredRetriever`, `AuthorizedRetrievalService`, `plan_patient_query`, `POST /patients/{patient_id}/retrieve`.
- [x] **Task 12 — Model Gateway & Grounded Generation:** Migration `0006` (`ai_queries`, `retrieval_runs`, `ai_responses`, `ai_citations`), `OllamaModelGateway`, `OpenAICompatibleGateway`, `GROUNDED_SYSTEM_PROMPT`, `GroundedGenerationService`.
- [x] **Task 13 — Citation & Output Guardrails:** `ServerCitationResolver`, `validate_query_input`, `validate_generated_output`, `DraftGenerationOutput`.
- [x] **Task 14 — Frontend Vertical Slice:** React 18 + Vite + Tailwind + Radix UI (`LoginPage`, `OverviewPage`, `PatientsPage`, `PatientProfilePage` with `SoapNotesPanel` & `PatientDocumentsPanel`, `AssistantPage` with `CitationViewerDialog`, `ActivityPage`, `SettingsPage`), Vitest suite.
- [x] **Task 15 — Hardening & Observability:** Redacted `JsonFormatter`, `MetricsRegistry` (`/api/v1/metrics`), `/api/v1/health/dependencies`, login rate limiting, timing-equalized auth, security tests, and backup/restore integration test.

---

## Extended RAG Tasks Checklist (Tasks 16–21)

- [x] **Task 16 — Automated RAG Evaluation Framework:** `app.ai.evaluation` (`cli.py`, `corpus_loader.py`, `metrics_retrieval.py`, `metrics_medical.py`, `llm_judge.py`, `reporter.py`, `runner.py`), synthetic datasets `v1`–`v4`, retrieval baselines recorded.
- [x] **Task 17 — Medical Query Rewriting & Expansion:** `app/rag/retrieval/rewriter.py`, `dual_rrf` strategy, preservation validation, clarification gate.
- [x] **Task 18 — Hybrid Retrieval (Dense + Sparse BM25):** `app/rag/retrieval/sparse.py` (`SparseBM25Retriever`), `hybrid-bm25-rrf-v2`.
- [x] **Task 19 — Cross-Encoder Reranking:** `app/rag/reranking/cross_encoder.py` (`CrossEncoderReranker`, configurable & disabled by default after `v2` benchmarking).
- [x] **Task 20 — Parent-Child & Table-Aware Retrieval:** `app/rag/context/parent_child.py`, `table_parser.py`, `metadata_extractor.py` (parent-child configurable & disabled by default after `v3`/`v4` benchmarking).
- [x] **Task 21 — Temporal & Contradiction-Aware RAG:** `app/rag/context/temporal.py`, `contradictions.py`, `TEMPORAL_PRECEDENCE_MODE=neutral_preserve_both`.

---

## Verified Test Execution Results

- **Backend Non-Integration (`pytest backend/tests/unit backend/tests/api backend/tests/security -q`):** `112 passed` (`77` unit + `24` API + `11` security).
- **Frontend (`pnpm test` in `frontend/`):** `2 test files, 4 passed`.
- **Backend Integration (`backend/tests/integration/`):** `15 tests` collected; not executed in the current session because live Docker services (`postgres`, `minio`, `redis`) were not started.

---

## Remaining Gaps / Future Work
- Live Ollama `generation` / `e2e` evaluation baseline runs (only `retrieval` baselines are checked into `backend/eval/baselines/`).
- Empty scaffolded files (`backend/Dockerfile`, `infrastructure/nginx/nginx.conf`, `infrastructure/monitoring/prometheus/prometheus.yml`) and unimplemented scaffolded domain modules (`audit_events` API, `staff`/`departments` API).
- Potential future retrieval enhancements: MMR diversity selection, HyDE, contextual compression, DB-backed FTS/BM25 for >500 chunks per patient.
