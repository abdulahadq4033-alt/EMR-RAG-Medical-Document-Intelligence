# System Architecture

## 1. Architectural Style: Framework-Independent Modular Monolith

**EMR-RAG-Medical-Document-Intelligence** is implemented as a **modular monolith** in Python (FastAPI) paired with a separate **Celery background worker** process running from the same codebase, a **React + TypeScript** single-page application, and four local backing services (**PostgreSQL 17**, **MinIO**, **Redis 7**, and **ChromaDB**).

### Why a Modular Monolith (and No LangChain / LangGraph)?
1. **Single-machine local-first deployment:** The system is designed to run on a single developer workstation (16 GB RAM / 4 GB VRAM) without distributed service orchestration overhead.
2. **Explicit security & provenance boundaries:** Every database query, authorization check, RRF calculation, context budget cap, and citation lookup is written in plain, inspectable Python (`app/services/`, `app/rag/`, `app/guardrails/`) rather than hidden inside framework abstractions. Although root `requirements.txt` lists `langchain`, `langchainhub`, and `langgraph` declarations, **no application code imports or executes them**.
3. **Synchronous vs. asynchronous decoupling:** FastAPI handles low-latency clinical CRUD, authentication, PDF upload validation, and bounded RAG queries, while Celery + Redis isolate CPU/I/O-heavy PDF parsing, Tesseract OCR, chunking, and embedding generation.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    User["Clinician Browser"] --> FE["React 18 + Vite Frontend\n(:5173, /api proxy)"]
    FE -->|"/api/v1 (Bearer JWT)"| API["FastAPI Backend\n(:8000, app.main:app)"]

    subgraph Core_Infrastructure["Docker / Local Backing Services"]
        PG[("PostgreSQL 17\nemr_intelligence\n21 Tables, 17 FORCE RLS")]
        MinIO[("MinIO Object Store\nPrivate Bucket: emr-documents")]
        Redis[("Redis 7\nBroker DB 0 / Result DB 1")]
        Chroma[("ChromaDB\nPersistent / HTTP Vector Index")]
    end

    API -->|"emr_app role\n(NOBYPASSRLS)"| PG
    API -->|"Put / Stream PDFs"| MinIO
    API -->|"Enqueue ingestion task"| Redis

    Redis --> Worker["Celery Worker\napp.workers.tasks"]
    Worker -->|"Download PDF bytes"| MinIO
    Worker -->|"PyMuPDF + Tesseract OCR\nCanonical Pages & Chunks"| PG
    Worker -->|"SentenceTransformer\n384-dim Embeddings"| Chroma

    subgraph Rag_And_Guardrails["Framework-Independent RAG & Guardrails"]
        InGuard["Input Guardrails\n(query_guard.py)"]
        AuthZ["Patient AuthZ\n(StructuredRetriever)"]
        Planner["Rewriter & Planner\n(8 Task Types)"]
        Retriever["Hybrid BM25 + Chroma\n+ Temporal + Reranker"]
        Ctx["Context Builder &\nConflict Detector"]
        GW["ModelGatewayProtocol\n(Ollama / OpenAI-compatible)"]
        OutGuard["ServerCitationResolver &\nOutput Validator"]
    end

    API --> InGuard --> AuthZ --> Planner --> Retriever
    Retriever <-->|"Revalidate IDs & Load Text"| PG
    Retriever <-->|"Tenant/Patient Filtered Query"| Chroma
    Retriever --> Ctx --> GW --> LLM["Local LLM Runtime\n(Ollama MedGemma 2 E4B / vLLM)"]
    GW --> OutGuard --> PG
```

---

## 3. Framework-Independent Component Relationships

The backend separates responsibilities cleanly into independent protocols and services so components can be tested, swapped, or disabled via configuration without rewriting business logic:

```mermaid
flowchart LR
    Routes["API Routes\n(auth, patients, documents,\nretrieval, queries, health)"] --> Deps["Auth Dependencies\n(get_current_principal,\nRBAC guards)"]
    Routes --> ClinSvc["ClinicalRecordService"]
    Routes --> DocSvc["DocumentService"]
    Routes --> RetSvc["AuthorizedRetrievalService"]
    Routes --> GenSvc["GroundedGenerationService"]

    DocSvc --> ObjStore["ObjectStorageProtocol\n(MinioObjectStorage)"]
    DocSvc --> CeleryDisp["Celery Dispatcher"]

    RetSvc --> InGuard["validate_query_input"]
    RetSvc --> StructRet["StructuredRetriever"]
    RetSvc --> Rewriter["rewrite_medical_query"]
    RetSvc --> Planner["plan_patient_query"]
    RetSvc --> HybRet["HybridRetriever\n(SparseBM25 + VectorIndexService)"]
    RetSvc --> PCRet["ParentChildRetriever\n(Optional)"]
    RetSvc --> Temp["Temporal Analysis &\nSelection"]
    RetSvc --> Rerank["RerankerProtocol\n(CrossEncoderReranker)"]
    RetSvc --> Conflict["detect_bundle_conflicts"]

    GenSvc --> RetSvc
    GenSvc --> CtxBuild["assemble_rag_context"]
    GenSvc --> Gateway["ModelGatewayProtocol\n(Ollama / OpenAI-compatible)"]
    GenSvc --> CiteRes["ServerCitationResolver"]
    GenSvc --> OutVal["validate_generated_output"]

    HybRet --> Emb["EmbeddingAdapterProtocol\n(SentenceTransformer / Hash)"]
    HybRet --> VecIdx["VectorIndexProtocol\n(ChromaVectorIndex)"]
```

---

## 4. Component Responsibilities & Boundaries

| Component | Location | Responsibility | Explicit Boundary / Must Not Do |
|---|---|---|---|
| **React + Vite UI** | `frontend/src/` | Clinician workflows, SOAP/vitals forms, PDF upload/preview, RAG assistant, citation PDF viewer | Never acts as sole authorization boundary; never stores PHI in `localStorage` |
| **FastAPI App** | `backend/app/main.py`, `app/api/` | HTTP routing, Pydantic validation, JWT + RBAC enforcement, security headers, correlation IDs | Never runs PDF extraction/OCR inline on upload requests |
| **PostgreSQL 17** | `app/models/`, `app/database/` | Authoritative store for tenants, users, patients, encounters, SOAP notes, documents, pages, canonical chunks, AI queries, and citations | Runtime app role (`emr_app`) cannot bypass `FORCE RLS` |
| **MinIO** | `app/services/object_storage.py` | Private S3-compatible storage for original PDF binaries | Never exposes public bucket URLs or raw `object_key`s to clients |
| **Redis + Celery** | `app/workers/` | Asynchronous PDF extraction, OCR, chunking, embedding, and vector upsert with retries | Ephemeral broker only; durable job state lives in `processing_jobs` |
| **ChromaDB** | `app/rag/indexing/chroma_store.py` | Derived, rebuildable cosine HNSW vector index keyed by `DocumentChunk.id` | Never stores canonical chunk text or acts as authorization authority |
| **Embedding Adapter** | `app/rag/embeddings/adapter.py` | Isolated sentence embedding (`SentenceTransformerEmbeddingAdapter`) + test hash adapter | Never coupled to the generation LLM runtime |
| **Model Gateway** | `app/ai/gateway/`, `app/ai/providers/` | Provider-neutral JSON generation, timeout handling, GPU fallback, health checks | Never trusted for authorization, citation truth, or medical scope safety |
| **Guardrails** | `app/guardrails/`, `app/rag/validation/` | Deterministic upload, query, citation, numeric, leakage, and scope checks | Never bypassed by prompt instructions |

---

## 5. Key Architectural Decisions

1. **PostgreSQL as Single Source of Truth:** ChromaDB stores only embeddings and IDs (`hospital_id`, `patient_id`, `document_id`, `document_version_id`). Canonical text is always fetched from PostgreSQL after ownership revalidation, and ChromaDB can be wiped and rebuilt deterministically via `python -m app.rag.indexing.rebuild --reset`.
2. **Defense-in-Depth Tenancy (`FORCE RLS` + Composite FKs):** Every query executes under the `emr_app` role (`NOBYPASSRLS`), with `set_config('app.current_hospital_id', ...)` scoped to the database transaction, reinforced by explicit `hospital_id` predicates in repositories and `(hospital_id, id)` composite foreign keys.
3. **Separate Embedding, Reranking, and Generation Models:** Embeddings (`all-MiniLM-L6-v2` / `bge-small-en-v1.5`) and optional cross-encoder reranking (`ms-marco-MiniLM-L-6-v2`) run locally on CPU via `sentence-transformers`, keeping GPU/VRAM available for Ollama (`medgemma2:e4b-q4_K_M`).
4. **Concealment on Cross-Tenant Access:** Cross-tenant or missing patient/document lookups return `404 RESOURCE_NOT_FOUND` rather than `403`, preventing UUID enumeration across hospitals.
5. **Scaffolded Placeholders Present in Repository:** `backend/Dockerfile`, `infrastructure/nginx/nginx.conf`, and `infrastructure/monitoring/prometheus/prometheus.yml` exist as 0-byte placeholders from initial project scaffolding (`project_structure.py`); local development currently runs FastAPI, Celery, and Vite directly against Dockerized Postgres, MinIO, and Redis.
