# 02 — System Architecture

## 1. Architectural style

Use a **modular monolith** for the initial application: one FastAPI backend with explicit domain modules and service boundaries. Run background workers as separate processes from the same codebase. Do not split into microservices until measured scaling or ownership requirements justify it.

## 2. High-level architecture

```mermaid
flowchart TB
  U[Authorized user] --> FE[React + Vite UI]
  FE --> NX[Nginx reverse proxy]
  NX --> API[FastAPI modular monolith]
  API --> AUTH[Authentication and authorization]
  API --> PG[(PostgreSQL: emr_intelligence)]
  API --> OBJ[(MinIO: private object storage)]
  API --> REDIS[(Redis)]
  REDIS --> CW[Celery workers]
  CW --> PDF[PDF extraction and OCR]
  PDF --> CHUNK[Classification, extraction and chunking]
  CHUNK --> PG
  CHUNK --> EMB[Embedding service]
  EMB --> VDB[(ChromaDB vector index)]
  API --> RAG[RAG orchestration]
  RAG --> PG
  RAG --> VDB
  RAG --> GW[Model gateway]
  GW --> LLM[Local generation model]
  RAG --> IG[Input / retrieval / output guardrails]
  API --> OBS[Logs, metrics and traces]
  CW --> OBS
  RAG --> OBS
```

## 3. Component responsibilities

| Component | Responsibility | Must not do |
|---|---|---|
| React UI | User workflows, status, evidence display | Enforce authorization as sole boundary |
| Nginx | TLS termination in deployed environments, proxy and request limits | Decide patient access |
| FastAPI | API contracts, orchestration, auth dependencies | Run long OCR tasks inline |
| Domain services | Business rules for patients, encounters, documents, audit | Bypass repository authorization |
| PostgreSQL | Authoritative records, metadata, canonical text/chunks, audit | Store vector index as only copy |
| MinIO | Original files and binary artifacts | Act as public bucket |
| Redis/Celery | Queue and execute asynchronous jobs | Become source of truth |
| ChromaDB | Approximate vector retrieval | Decide authorization |
| Model gateway | Provider abstraction, timeout, health and model version | Promise clinical correctness |
| Guardrails | Deterministic validation and evidence checks | Rely only on prompt wording |

## 4. Backend module boundaries

Suggested package boundaries:
- `modules/identity`: users, roles, memberships and permissions.
- `modules/hospitals`: tenants, departments and settings.
- `modules/patients`: patient demographics and identifiers.
- `modules/clinical`: appointments, encounters, notes and diagnoses.
- `modules/medications`: medication catalog and prescriptions.
- `modules/laboratory`: test catalog and results.
- `modules/documents`: document lifecycle and access.
- `modules/audit`: immutable-style append-only audit events.
- `processing`: extraction, OCR, classification, entity extraction and chunking.
- `rag`: query planning, retrieval, reranking, context and citations.
- `ai`: model gateway, providers, prompt templates and evaluation.
- `guardrails`: input, document and output controls.

Keep cross-domain dependencies explicit. Domain services should not import each other's internal ORM implementation arbitrarily; expose service/repository interfaces.

## 5. Data ownership

PostgreSQL owns canonical business data, document metadata, document versions, extracted pages, canonical chunks, query records and citation records. MinIO owns original file bytes. ChromaDB is derived and rebuildable. Redis data is ephemeral.

A vector record should carry stable identifiers and restrictive metadata (for example tenant, patient, document version and chunk IDs), but authorization must be checked against authoritative data before retrieval and/or before evidence is admitted to the model context.

## 6. Model gateway

Expose a provider-neutral interface for:
- `generate(...)`
- `embed(...)` (or a separate embedding interface)
- `health_check()`
- model/provider metadata
- timeouts and cancellation
- structured output mode where supported

Generation, embedding and reranking are separate capabilities. Do not assume the generation model is suitable for embeddings. Record model ID, revision, quantization/runtime and prompt version with evaluation/query metadata.

## 7. Synchronous and asynchronous work

Synchronous API work: authentication, authorization, metadata CRUD, upload initiation, job status, query orchestration within bounded timeouts.

Asynchronous work: PDF extraction, OCR, classification, entity extraction, chunking, embedding and index updates. Use Celery with bounded retries and idempotency keys.

## 8. Failure boundaries

- MinIO write succeeds but DB transaction fails: clean up orphan object asynchronously or use a staged upload record.
- DB record exists but queue publish fails: transactional outbox or periodic pending-job dispatcher.
- ChromaDB unavailable: mark indexing as pending/failed; keep canonical chunks; retry/rebuild.
- Model unavailable: return controlled service-unavailable/insufficient-service response; do not fabricate an answer.
- Worker crashes: job lease/visibility timeout and idempotent retry.

## 9. Architecture principles

1. Deny by default.
2. Authorize before retrieval.
3. Preserve provenance.
4. Treat documents and model outputs as untrusted.
5. Keep deterministic rules outside the LLM.
6. Make vector indexes rebuildable.
7. Keep the MVP deployable on one machine.
8. Measure before adding distributed complexity.
