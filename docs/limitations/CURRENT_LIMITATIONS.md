# Current Limitations

This document records the verified technical, security, operational, and evaluation limitations observed in the `EMR-RAG-Medical-Document-Intelligence` repository as of the current codebase state. Every item below reflects actual source code, configuration defaults, tests, and repository artifacts.

---

## 1. Security & Access Control Limitations

| Area | Current Behavior | Impact & Gap |
| --- | --- | --- |
| **Clinician Panel Isolation** | Access checks enforce `hospital_id` tenant scoping and role checks via `require_roles` / JWT authentication (`backend/app/api/dependencies/auth.py`). | Within the same `hospital_id`, any authenticated user with clinical read roles can query any patient in that hospital. Fine-grained care-team or patient-panel ACLs do not exist. |
| **In-Memory Rate Limiting** | Auth and query rate limiters use per-process Python in-memory dictionaries (`backend/app/api/dependencies/auth.py`). | Rate limits are not shared across multiple Gunicorn/Uvicorn worker processes or containers, and counters reset on process restart. |
| **PostgreSQL Row-Level Security (RLS)** | Tenant RLS policies exist in migrations (`20261209_0007`), and connection helpers set `app.current_hospital_id` when running against PostgreSQL. | RLS behavior cannot be tested on SQLite (which FastAPI does not use anyway), and integration tests in `backend/tests/integration/test_rls_and_backup_restore.py` require a live PostgreSQL instance to verify. |
| **Regex-Based Input Guardrails** | `validate_query_input` (`backend/app/guardrails/input/query_guard.py`) uses deterministic regex patterns and length bounds (`min_length=3`, `max_length=2000`). | Novel, obfuscated, multilingual, or non-matching prompt-injection phrasings are not detected by deterministic regex alone. |
| **Audit Event Read API** | Audit records (`audit_events` table) are written internally to PostgreSQL (`backend/app/models/identity.py`). | There is no exposed `GET /api/v1/audit-events` API endpoint for administrators to query audit logs via REST or the frontend UI. |

---

## 2. Retrieval, Indexing & Context Limitations

| Area | Current Behavior | Impact & Gap |
| --- | --- | --- |
| **In-Memory BM25 Chunk Cap** | `SparseBM25Retriever` (`backend/app/rag/retrieval/sparse.py`) loads up to **500 chunks** per patient from PostgreSQL into Python memory for Okapi BM25 scoring. | Patients with more than 500 chunks will have tail chunks excluded from BM25 lexical scoring unless retrieval moves to PostgreSQL full-text search (`tsvector`/GIN) or ParadeDB/pg_search. |
| **No Runtime Hash Fallback on Model Failure** | `build_embedding_adapter` (`backend/app/rag/embeddings/adapter.py`) always constructs `SentenceTransformerEmbeddingAdapter` using `EMBEDDING_MODEL_ID` (default `BAAI/bge-small-en-v1.5`, `EMBEDDING_LOCAL_FILES_ONLY=true`). `DeterministicHashEmbeddingAdapter` exists only for offline tests and evaluation fixtures. | If the SentenceTransformer model is not pre-cached locally when `EMBEDDING_LOCAL_FILES_ONLY=true`, semantic embedding/indexing fails with `EmbeddingUnavailableError` rather than silently switching vector spaces. |
| **Default Feature Flags Disabled for Advanced Stages** | In `backend/app/core/config.py`, `RERANKER_ENABLED` defaults to `false` and `PARENT_CHILD_RETRIEVAL_ENABLED` defaults to `false`. | Out of the box, cross-encoder reranking (`RERANKER_MODEL_ID=cross-encoder/ms-marco-MiniLM-L-6-v2`) and parent-child hierarchical retrieval are inactive unless explicitly enabled in `.env`. |
| **Unimplemented Retrieval Techniques** | **MMR** (Maximal Marginal Relevance), **HyDE** (Hypothetical Document Embeddings), and **LLM-based contextual compression** do not exist in the codebase. | Result diversity relies solely on source/chunk deduplication, and long chunks are trimmed by character budget (`LLM_MAX_CONTEXT_CHARS`, default `8000`) rather than abstractive compression. |
| **Structured Table Parsing** | `table_parser.py` (`backend/app/rag/context/table_parser.py`) detects markdown/whitespace tabular rows extracted from PDFs/OCR. | Complex nested PDF tables, multi-column scanned forms without clean delimiters, or image-only lab plots may flatten into unstructured text during PyMuPDF (`extractor.py`) / Tesseract OCR extraction. |
| **OCR Runtime Dependency** | Scanned PDF OCR (`backend/app/processing/ocr/tesseract_ocr.py`) depends on system Tesseract OCR (`pytesseract` + `tesseract` binary / `TESSERACT_CMD`). | On hosts without Tesseract installed (`TESSERACT_CMD` or `PATH`), scanned PDFs without embedded text will fail OCR processing during Celery ingestion. |

---

## 3. LLM Runtime, Hardware & Generation Limitations

| Area | Current Behavior | Impact & Gap |
| --- | --- | --- |
| **Unverified Local Model Default** | `LLM_MODEL_VERIFIED` defaults to `false` (with `LLM_MODEL_ID=medgemma-2-e4b-unverified`) in `.env.example` and `backend/app/core/config.py`. | When `LLM_MODEL_VERIFIED=false` (or the Ollama / OpenAI-compatible runtime is unreachable), RAG queries return `model_unavailable` fail-closed responses rather than unverified generations, except `demographic_lookup` which is answered deterministically without an LLM. |
| **Conservative Token & Latency Budgets** | Configured for local 8B-class quantized models on modest hardware (`LLM_NUM_CTX=4096`, `LLM_MAX_TOKENS=1024`). | Strict prompt context size (`LLM_MAX_CONTEXT_CHARS=8000`) limits multi-encounter longitudinal synthesis across dozens of long clinical notes in a single prompt. |
| **Citation Verification Scope** | `ServerCitationResolver` (`backend/app/rag/validation/citation_resolver.py`) and output guardrails (`backend/app/guardrails/output/validator.py`) enforce that cited `chunk_id`s belong to verified PostgreSQL records for the authorized patient/hospital and verify response schema, measurement grounding, and evidence status alignment. | They guarantee source provenance binding, measurement/scope enforcement, and abstention/insufficient-evidence gating, not semantic clinical entailment of every free-text medical inference inside the LLM summary. |
| **Contradiction Detection Scope** | `contradictions.py` (`backend/app/rag/context/contradictions.py`) runs rule-based heuristics (e.g., negation/status/dosage/date conflicts across structured observations and chunk text). | Subtle clinical contradictions phrased purely in narrative prose without matching heuristic patterns may not be flagged automatically. |

---

## 4. Evaluation & Baseline Coverage Limitations

| Area | Current Behavior | Impact & Gap |
| --- | --- | --- |
| **Retrieval-Only Checked-In Baselines** | All 21 evaluation reports under `backend/eval/baselines/` and `backend/eval/reports/` have `stage=retrieval` (`gen=False`, `e2e=False`). | While `backend/app/ai/evaluation/` implements generation and E2E runners (`metrics_medical.py`, `llm_judge.py`, `runner.py`), **no live Ollama generation or end-to-end groundedness baselines** have been executed and committed yet. |
| **Synthetic Evaluation Corpus Scope** | Evaluation datasets (`datasets/v1`–`v4` with 30 to 57 cases) consist of synthetic EMR test cases. | Metrics reflect controlled synthetic scenarios rather than de-identified real hospital EHR distributions. |

---

## 5. Infrastructure, Dependencies & Scaffolded Placeholders

| Artifact / Area | Actual Repository State | Notes |
| --- | --- | --- |
| **`backend/Dockerfile`** | 0 bytes (empty file) | Backend container image build definition has not been authored yet. |
| **`infrastructure/nginx/nginx.conf`** | 0 bytes (empty file) | Reverse proxy / TLS termination config is a placeholder. |
| **`infrastructure/monitoring/prometheus/prometheus.yml`** | 0 bytes (empty file) | Prometheus scrape config is a placeholder, though the backend exposes `/metrics` in Prometheus text format. |
| **Empty Directories** | `scripts/`, `data/synthetic_patients/`, `data/sample_documents/` | Present as repository structure placeholders with no committed scripts or sample files (seed data lives in `backend/app/database/seed.py`). |
| **Unused Packages in `requirements.txt`** | `langchain`, `langchainhub`, `langgraph` (lines 49–51) | Declared in root `requirements.txt`, but unused across all backend Python source and tests. |
| **Implicit Test/Eval Dependency** | `psutil` imported in `backend/app/ai/evaluation/runner.py` | Used for evaluation memory/resource telemetry, but not explicitly pinned in `requirements.txt`. |
| **Unimplemented Domain APIs** | `staff`, `departments`, `diagnoses`, `prescriptions`, `laboratory`, `admissions`, `summaries`, `audit-events` API routes, and `processing/classification`, `processing/extraction` modules | Modeled or mentioned in early planning docs, but not exposed as standalone REST endpoints or processing packages (clinical entities currently live under `patients`, `encounters`, `soap_notes`, `medications`, `labs`, and `documents`). |
| **Integration Tests Require Docker Services** | `backend/tests/integration/` (15 collected tests) | Cannot run in isolation without running PostgreSQL, Redis, and MinIO services (`docker-compose.yml`). |

---

## Related Documentation

- [Future Roadmap](FUTURE_ROADMAP.md)
- [Guardrails](../security/GUARDRAILS.md)
- [Testing Guide](../development/TESTING.md)
- [Build Progress](../development/BUILD_PROGRESS.md)
