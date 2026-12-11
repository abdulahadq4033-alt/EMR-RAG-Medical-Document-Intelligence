# Backend Architecture

## 1. Application Entry Point & Middleware (`backend/app/main.py`)

`create_app(settings: Settings | None = None)` constructs the FastAPI application with OpenAPI documentation mounted at `{API_V1_PREFIX}/docs` (`/api/v1/docs`) and `{API_V1_PREFIX}/openapi.json`.

### Middleware Stack
1. **CORS Middleware (Conditional on `CORS_ORIGINS`):**
   - Explicitly forbids wildcard `"*"` (`Settings.validate_cors_origins`).
   - Defaults to `["http://127.0.0.1:5173", "http://localhost:5173"]`.
   - `allow_credentials=False`, `allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"]`, `allow_headers=["Authorization", "Content-Type", "X-Request-ID"]`, `expose_headers=["X-Request-ID"]`.
2. **`security_and_correlation_middleware`:**
   - Accepts or generates an `X-Request-ID` matching `^[A-Za-z0-9._-]{1,64}$` (otherwise generates `uuid4()`), stores it in `request.state.request_id` and `request_id_ctx` (`ContextVar`).
   - Attaches defensive HTTP headers to every response:
     - `X-Request-ID`
     - `X-Content-Type-Options: nosniff`
     - `X-Frame-Options: DENY`
     - `Referrer-Policy: no-referrer`
     - `Cache-Control: no-store` (for all `/api/v1/*` routes)
   - Records request count, error count, and latency histogram to `metrics_registry` using low-cardinality route templates (`_resolve_route_label`).
   - Emits a structured JSON completion log without PHI or secrets.

### Exception Handlers (`backend/app/core/exceptions.py`)
Registers unified handlers for `AppError`, `StarletteHTTPException`, `RequestValidationError`, and generic `Exception`, all returning the standardized `{"error": {"code", "message", "request_id", "details"}}` JSON envelope.

---

## 2. Layered Backend Package Structure

```text
backend/app/
├── api/
│   ├── dependencies/auth.py     # JWT bearer verification, DB membership/role checks, RLS context
│   └── routes/                  # Thin HTTP adapters: auth, health, patients, documents, retrieval, queries
├── core/
│   ├── config.py                # Pydantic BaseSettings (.env loader & validators)
│   ├── exceptions.py            # AppError & JSON error envelope builders
│   ├── logging.py               # JsonFormatter with ContextVars & secret/PHI redaction
│   ├── metrics.py               # Thread-safe in-process MetricsRegistry (Prometheus & JSON)
│   └── security.py              # Argon2id/scrypt hashing & HS256 JWT signing/verification
├── database/
│   ├── base.py                  # Declarative Base, constraint naming convention, UUID/Timestamp mixins
│   ├── connection.py            # SQLAlchemy 2 Engine, SessionLocal, get_db(), session_scope()
│   ├── seed.py                  # Idempotent synthetic seed CLI (app.database.seed)
│   └── migrations/              # Alembic env.py + 7 migrations (20261209_0001..0007)
├── models/                      # SQLAlchemy ORM models (hospital, identity, clinical, document, rag)
├── modules/                     # Domain repositories & Pydantic schemas (patients, appointments, encounters, documents)
├── services/                    # Business orchestration & transaction boundaries
├── processing/                  # PDF extraction (PyMuPDF), OCR (Tesseract), chunking & metadata
├── rag/                         # Embeddings, ChromaDB index, query planner/rewriter, BM25/hybrid, reranker, context, schemas, citation resolver
├── ai/                          # ModelGatewayProtocol, Ollama/OpenAI-compatible providers, prompt, evaluation framework
├── guardrails/                  # Document upload, input query, and output validation guardrails
└── workers/                     # Celery app, ingestion processor, retry classification, task chain
```

---

## 3. Domain Services & Repositories

- **Repositories (`backend/app/modules/*/repository.py`):**
  - `PatientRepository`, `AppointmentRepository`, `EncounterRepository`, `DocumentRepository`.
  - Every query explicitly filters by `hospital_id` in addition to PostgreSQL Row-Level Security.
  - `PatientRepository.list_for_hospital` escapes `LIKE`/`ILIKE` wildcards (`\`, `%`, `_`) for safe MRN/name search.
- **Services (`backend/app/services/`):**
  - `ClinicalRecordService` (`clinical_service.py`): Patient CRUD, MRN conflict checks, appointment/encounter creation, patient timeline sorting, and SOAP `ClinicalNote` lifecycle (enforcing immutability once `status == "final"` and requiring `subjective`, `assessment`, and `plan` before finalization).
  - `DocumentService` (`document_service.py`): Orchestrates patient authorization, `validate_pdf_upload`, per-patient SHA-256 deduplication, MinIO upload, atomic DB record creation (`Document`, `DocumentVersion`, `ProcessingJob`), cleanup of orphaned MinIO objects on DB failure, and non-fatal Celery enqueueing (`ProcessingJob` remains `queued` in PostgreSQL if Redis publish fails).
  - `DocumentChunkingService` (`chunking_service.py`): Idempotent `DocumentChunk` and `DocumentChunkPage` persistence on retries (updates existing chunks by `chunk_index`, deletes excess chunks after removing `ON DELETE RESTRICT` page links).
  - `VectorIndexService` (`vector_index_service.py`): Batch embeds and upserts chunks to ChromaDB, revalidates Chroma hits against PostgreSQL, and supports deterministic full or single-tenant `rebuild_index`.
  - `AuthorizedRetrievalService` (`retrieval_service.py`): Enforces input guardrails, patient authorization, query rewriting, planning, structured/hybrid/parent-child retrieval, temporal selection, optional reranking, and conflict detection.
  - `GroundedGenerationService` (`rag_generation_service.py`): Orchestrates retrieval, `AiQuery`/`RetrievalRun` persistence, short-circuits (clarification, empty evidence, deterministic demographics), context assembly, `ModelGatewayProtocol` execution, `ServerCitationResolver`, `validate_generated_output`, and `AiResponse`/`AiCitation` persistence.

---

## 4. Background Workers (`backend/app/workers/`)

`celery_app.py` configures Celery (`"emr_intelligence"`) with:
- JSON serialization (`task_serializer="json"`, `accept_content=["json"]`, `result_serializer="json"`), UTC timezone.
- Reliability settings: `task_acks_late=True`, `worker_prefetch_multiplier=1`, `task_reject_on_worker_lost=True`.
- Bounded Redis socket timeouts (`socket_connect_timeout=1`, `socket_timeout=2`).
- Signal hooks (`task_prerun`, `task_postrun`, `task_retry`, `task_failure`) propagating `task_id_ctx` and `X-Request-ID` (`request_id_ctx`) into structured JSON logs.

### Ingestion Task Chain (`tasks.py`)
1. `app.workers.tasks.ingest_document_version(hospital_id, job_id)` runs `DocumentIngestionProcessor.process_job()`. On completion (when not already completed), dispatches a Celery `chain`:
2. `app.workers.tasks.chunk_and_embed_document_version(hospital_id, document_version_id)`
3. `app.workers.tasks.index_document_version(hospital_id, document_version_id)`

All three tasks classify exceptions via `classify_processing_error()` (`retry_policy.py`):
- **Transient errors** (`ObjectStorageError`, `OcrTimeoutError`, `EmbeddingUnavailableError`, `VectorIndexUnavailableError`, `OperationalError`/`SQLAlchemyError`, `TimeoutError`/`ConnectionError`) retry up to `max_retries=3` with bounded exponential backoff (`compute_retry_countdown`: base `2.0s`, cap `60.0s`, up to 25% positive jitter).
- **Permanent errors** (`ObjectNotFoundError`, `OcrUnavailableError`, `OcrExecutionError`, `PdfExtractionError`, `EmbeddingError`, `VectorIndexError`, `PermanentProcessingError`) transition the `DocumentVersion` and `ProcessingJob` to `failed` with a safe `error_code` and do not retry.

---

## 5. Observability (`logging.py` & `metrics.py`)

- **Structured Redacted Logging:** `JsonFormatter` outputs single-line JSON with `timestamp`, `level`, `logger`, `message`, `request_id`, optional `job_id`/`task_id`, `exception_type` (without raw tracebacks containing PHI values), and recursively redacts keys matching `SENSITIVE_KEY_FRAGMENTS` as well as regex-matched Bearer tokens, JWTs, URL passwords, and `key=value` secrets.
- **In-Process Metrics Registry:** Thread-safe `MetricsRegistry` tracks HTTP request counts/errors/latency histograms (by normalized route template, never raw UUID paths), processing stage outcomes, RAG retrieval/generation counts & latencies, model gateway outcomes, and dependency health gauges (`emr_dependency_up`). Exposed via `GET /api/v1/metrics?format=prometheus|json`.
