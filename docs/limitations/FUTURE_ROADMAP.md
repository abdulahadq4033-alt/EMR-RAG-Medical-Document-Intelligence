# Future Roadmap

This document outlines verified engineering improvements and unfinished infrastructure items identified during the audit of `EMR-RAG-Medical-Document-Intelligence`. None of the items below are currently implemented in the application runtime unless explicitly noted as extending an existing hook.

---

## 1. Retrieval & Ranking Enhancements

### 1.1 Maximal Marginal Relevance (MMR)
- **Current State:** Not implemented (`backend/app/rag/retrieval/` deduplicates by `chunk_id` and fuses via Reciprocal Rank Fusion).
- **Planned Improvement:** Add MMR post-fusion diversity selection in the hybrid retriever or context assembler so repetitive follow-up notes do not consume `LLM_MAX_CONTEXT_CHARS` budget while leaving distinct clinical evidence out.

### 1.2 Hypothetical Document Embeddings (HyDE)
- **Current State:** Not implemented.
- **Planned Improvement:** Optionally generate a short hypothetical clinical snippet via `ModelGateway` before dense ChromaDB querying for broad, under-specified clinician questions, gated behind a config flag so latency-sensitive deterministic queries remain unaffected.

### 1.3 LLM-Based Contextual Compression
- **Current State:** Not implemented (chunks are filtered/truncated by character budget in `backend/app/rag/context/builder.py`).
- **Planned Improvement:** Extract only query-relevant sentences from verbose multi-page discharge summaries before prompt assembly, preserving exact `chunk_id` span bindings for `CitationResolver`.

### 1.4 Scalable Database Lexical Search (>500 Chunks/Patient)
- **Current State:** `SparseBM25Retriever` (`backend/app/rag/retrieval/sparse.py`) caps PostgreSQL chunk loading at **500 chunks** per patient and scores them in Python memory.
- **Planned Improvement:** Replace or supplement in-memory BM25 with PostgreSQL `tsvector` + GIN indexes (or ParadeDB `pg_search`) when patient chunk counts exceed 500, ensuring zero tail truncation while retaining database-level `hospital_id` and `patient_id` filtering.

---

## 2. Generation, Verification & Evaluation Baselines

### 2.1 Live LLM Generation & E2E Baselines
- **Current State:** `backend/app/ai/evaluation/` implements retrieval, generation, and end-to-end runners (`metrics_medical.py`, `llm_judge.py`, `runner.py`), but all 21 checked-in baselines in `backend/eval/baselines/` and `backend/eval/reports/` are `stage=retrieval` only.
- **Planned Improvement:** Run `python -m app.ai.evaluation.cli --stage generation` and `--stage e2e` against a verified local Ollama model (e.g., MedGemma 2 E4B once verified in `.env`) and commit baseline reports for regression tracking across prompt and context-budget changes.

### 2.2 Enable Cross-Encoder & Parent-Child Retrieval in Verified Profiles
- **Current State:** Implemented behind `RERANKER_ENABLED=false` and `PARENT_CHILD_RETRIEVAL_ENABLED=false` in `backend/app/core/config.py`.
- **Planned Improvement:** Benchmark latency vs. Recall@K / MRR / groundedness on CPU and GPU hardware and publish tuned deployment presets enabling both features when local compute permits.

### 2.3 Claim-Level Entailment Checking
- **Current State:** Output guardrails (`backend/app/guardrails/output/validator.py`) verify structured output, measurement/scope constraints, evidence status alignment, and `chunk_id` provenance ownership via `ServerCitationResolver`.
- **Planned Improvement:** Add lightweight NLI / sentence-level entailment checks verifying each generated bullet against its cited evidence spans before returning `supported` responses.

---

## 3. Security & Multi-Tenant Hardening

### 3.1 Distributed Redis-Backed Rate Limiting
- **Current State:** Auth and query rate limiting in `backend/app/api/dependencies/auth.py` uses in-process Python dictionaries.
- **Planned Improvement:** Move rate-limit counters to Redis (already present in `docker-compose.yml` for Celery) so limits apply uniformly across multi-worker deployments.

### 3.2 Fine-Grained Patient-Panel / Care-Team ACLs
- **Current State:** Authorization enforces JWT roles (`require_roles`) and `hospital_id` isolation (plus Postgres RLS policies).
- **Planned Improvement:** Introduce care-team / attending-physician relationship checks (`care_team_assignments`) so clinicians can optionally be restricted to assigned patient panels within a hospital.

### 3.3 Audit-Event Query Endpoint & Admin UI
- **Current State:** `audit_events` are persisted in PostgreSQL, with no read API or frontend viewer.
- **Planned Improvement:** Expose `GET /api/v1/audit-events` for `hospital_admin` / `compliance` roles with filters for user, patient, action, and correlation ID, plus an audit view in `frontend/src/pages/ActivityPage.tsx`.

---

## 4. Infrastructure, Packaging & Cleanup

| Item | Action Needed |
| --- | --- |
| **`backend/Dockerfile`** | Author multi-stage Python 3.12+ Dockerfile including Tesseract OCR binary and healthchecks. |
| **`infrastructure/nginx/nginx.conf`** | Add reverse proxy routing `/api/` to FastAPI and static assets to the Vite build with TLS and security headers. |
| **`infrastructure/monitoring/prometheus/prometheus.yml`** | Configure Prometheus scrape job targeting FastAPI `/metrics` (`backend/app/core/metrics.py`). |
| **Dependency Cleanup (`requirements.txt`)** | Remove unused `langchain`, `langchainhub`, and `langgraph` packages; explicitly pin `psutil` (used by `app/ai/evaluation/runner.py`). |
| **Deferred Clinical Modules** | Decide whether to implement or permanently retire scaffolded concepts (`departments`, `staff`, `diagnoses`, `prescriptions`, `admissions`, `summaries`, `processing/classification`, `processing/extraction`). |

---

## Related Documentation

- [Current Limitations](CURRENT_LIMITATIONS.md)
- [Build Progress](../development/BUILD_PROGRESS.md)
- [Retrieval Strategies](../rag/RETRIEVAL_STRATEGIES.md)
- [System Architecture](../architecture/SYSTEM_ARCHITECTURE.md)
