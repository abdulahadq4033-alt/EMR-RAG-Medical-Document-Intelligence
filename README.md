# EMR-RAG-Medical-Document-Intelligence

A local-first, multi-tenant Electronic Medical Records (EMR) and clinical document intelligence system built with FastAPI, PostgreSQL (with Row-Level Security), MinIO, Redis/Celery, ChromaDB, React/TypeScript, and a provider-neutral local LLM gateway (targeting Ollama / MedGemma 2 E4B).

> **Educational & Synthetic-Data Boundary:** This repository is a local-first prototype designed exclusively for **synthetic patient data**. It is **not** a certified medical device, diagnostic engine, prescribing tool, or clinical decision-support system, and must **never** be used with real Protected Health Information (PHI) or in production clinical care without independent security, privacy, legal, and clinical validation.

---

## Table of Contents

- [1. Problem Statement](#1-problem-statement)
- [2. Project Objectives](#2-project-objectives)
- [3. Key Features](#3-key-features)
- [4. Technology Stack](#4-technology-stack)
- [5. System Architecture](#5-system-architecture)
- [6. Complete RAG Pipeline](#6-complete-rag-pipeline)
- [7. Retrieval Architecture & Hybrid Search](#7-retrieval-architecture--hybrid-search)
- [8. Reciprocal Rank Fusion (RRF)](#8-reciprocal-rank-fusion-rrf)
- [9. Query Planning & Task Types](#9-query-planning--task-types)
- [10. Embedding & Vector Database Architecture](#10-embedding--vector-database-architecture)
- [11. Context Assembly & Context Budgeting](#11-context-assembly--context-budgeting)
- [12. LLM Generation Architecture](#12-llm-generation-architecture)
- [13. Evidence Validation & Citation Resolution](#13-evidence-validation--citation-resolution)
- [14. Guardrails & Security Architecture](#14-guardrails--security-architecture)
- [15. Patient-Level Authorization & Tenant Isolation](#15-patient-level-authorization--tenant-isolation)
- [16. Frontend Capabilities](#16-frontend-capabilities)
- [17. Backend Architecture](#17-backend-architecture)
- [18. Database Architecture](#18-database-architecture)
- [19. Installation Instructions](#19-installation-instructions)
- [20. Environment Configuration](#20-environment-configuration)
- [21. Local Model Setup & Execution](#21-local-model-setup--execution)
- [22. Running Backend, Worker & Frontend](#22-running-backend-worker--frontend)
- [23. Testing & Evaluation Instructions](#23-testing--evaluation-instructions)
- [24. Known Limitations](#24-known-limitations)
- [25. Future Improvements](#25-future-improvements)
- [26. Project Directory Structure](#26-project-directory-structure)
- [27. Documentation Index](#27-documentation-index)

---

## 1. Problem Statement

Clinical records are fragmented across structured relational charts (patient demographics, encounters, vitals, SOAP notes) and unstructured PDF attachments (laboratory panels, discharge summaries, prescriptions, imaging reports, scanned pages). Standard naive RAG pipelines fail in clinical settings for four reasons:

1. **Cross-tenant & cross-patient leakage:** Vector databases lack relational authorization guarantees; filtering solely in a vector store risks leaking records across hospitals or patients.
2. **Loss of provenance:** Naive text splitting strips page numbers, table headers, units, and clinical dates, making answers impossible to verify against source PDFs.
3. **Silent hallucinations & fabricated citations:** Language models can invent measurements, alter units/negations, fabricate page citations, or silently pick one value when documents disagree.
4. **External cloud dependency:** Clinical prototypes require local-first execution without sending records to third-party inference APIs.

---

## 2. Project Objectives

- **Authoritative relational core:** Keep PostgreSQL (`emr_intelligence`) as the single source of truth for EMR records, document provenance, canonical extracted pages, canonical chunks, queries, and verified citations.
- **Zero-trust vector retrieval:** Treat ChromaDB strictly as a rebuildable, derived retrieval index; authorize every patient request in PostgreSQL *before* retrieval and revalidate every vector hit against PostgreSQL *before* context assembly.
- **Framework-independent, verifiable RAG:** Implement deterministic query planning, medical query rewriting, Okapi BM25 + dense hybrid retrieval with Reciprocal Rank Fusion, temporal ordering, contradiction detection, and strict server-side citation verification without LangChain or LangGraph dependencies in application code.
- **Safety by deterministic guardrails:** Enforce input scope restrictions, PDF upload limits, strict Pydantic JSON output schemas, numeric/unit grounding checks, and explicit abstention when evidence is missing or invalid.
- **Local hardware feasibility:** Run locally on consumer workstation hardware (e.g., 16 GB RAM / 4 GB VRAM) with configurable context budgets, CPU-isolated embeddings/reranking, and Ollama / OpenAI-compatible local runtimes.

---

## 3. Key Features

- **Multi-Tenant EMR Core:** Hospitals, departments, RBAC roles (`platform_admin`, `hospital_admin`, `doctor`, `nurse`, `records_staff`, `auditor`), patients, appointments, encounters, and immutable-once-finalized SOAP clinical notes with structured vitals (`clinical_notes`).
- **Asynchronous PDF Ingestion Pipeline:** Multipart PDF upload validation (size, `.pdf` extension, MIME, `%PDF-` signature, encryption rejection, page count cap, SHA-256 deduplication), private MinIO storage, Celery + Redis execution with bounded exponential backoff retries, PyMuPDF native text extraction, selective Tesseract OCR fallback (`pytesseract`), and quality scoring.
- **Structure-Aware Chunking & Provenance:** Section heading detection, table-header preservation across splits, multi-page span tracking via `document_chunk_pages`, and deterministic extraction of medical entities and typed clinical dates (`report_date`, `encounter_date`, `measurement_date`, `medication_start_date`, `medication_end_date`).
- **Hybrid Retrieval & Advanced RAG Modules:**
  - Safe medical query rewriting (`QUERY_REWRITE_STRATEGY=dual_rrf`, spelling correction, abbreviation expansion, conversational anaphora resolution, clarification short-circuit).
  - Deterministic query planner with 8 task types (`demographic_lookup` handled deterministically without LLM calls).
  - Okapi BM25 sparse search (`SparseBM25Retriever`) + ChromaDB dense cosine search (`ChromaVectorIndex`) fused via Reciprocal Rank Fusion (`hybrid-bm25-rrf-v2`).
  - Optional CPU cross-encoder reranking (`cross-encoder/ms-marco-MiniLM-L-6-v2`, disabled by default).
  - Optional parent-child chunk retrieval (`parent-child-hybrid-rrf-v1`, disabled by default).
  - Temporal intent detection (`latest`, `previous`, `trend`, `point_in_time`) and non-silent clinical contradiction detection (`neutral_preserve_both` default).
- **Grounded Generation & Guardrails:** Provider-neutral `ModelGatewayProtocol` (`OllamaModelGateway`, `OpenAICompatibleGateway`), XML-delimited context budgeting, strict `DraftGenerationOutput` JSON validation, `ServerCitationResolver`, numeric/scope/leakage output guardrails, and persisted audit trail (`ai_queries`, `retrieval_runs`, `ai_responses`, `ai_citations`).
- **Observability & Operations:** Structured JSON logging with automatic secret/PHI redaction, request/job/task correlation IDs, dependency health probes (`/api/v1/health/live`, `/api/v1/health/ready`, `/api/v1/health/dependencies`, `/api/v1/ai/health`), and low-cardinality Prometheus/JSON metrics (`/api/v1/metrics`).
- **Clinical Frontend (React + TypeScript):** Split-screen login, hospital overview, patient directory, patient profile (Timeline/Encounters, SOAP Notes & Vitals editor, PDF Upload & Inspector with extracted pages/chunks), MedGemma RAG Assistant with verified citation PDF viewer, Processing Activity monitor, and Settings diagnostics.
- **Automated RAG Evaluation Framework:** Synthetic versioned datasets (`v1`–`v4`, up to 57 cases), isolated `EvalMemorySession` + ephemeral ChromaDB workspace, deterministic retrieval metrics (`Recall@K`, `Precision@K`, `Hit Rate@K`, `MRR`, `nDCG@K`, zero leakage), deterministic medical/citation checks, optional local LLM-as-a-judge, and baseline regression comparison.

---

## 4. Technology Stack

| Layer | Technologies Used (Verified) |
|---|---|
| **Backend API** | Python 3.12+, FastAPI (`>=0.115,<1.0`), Uvicorn, Pydantic v2 & `pydantic-settings` |
| **Database & Migrations** | PostgreSQL 17, SQLAlchemy 2 (`psycopg[binary]`), Alembic (`>=1.14,<2.0`) |
| **Security & Auth** | Custom HS256 JWT (`hmac`/`hashlib`), Argon2id (`argon2-cffi`), scrypt (seed password hashing) |
| **Object Storage** | MinIO (`minio>=7.2,<8.0`, private S3-compatible bucket `emr-documents`) |
| **Async Workers** | Celery (`>=5.4,<6.0`), Redis (`7-alpine`, broker DB 0 / backend DB 1) |
| **PDF & OCR** | PyMuPDF (`pymupdf>=1.24`), PyTesseract (`pytesseract>=0.3.13`), Pillow (`>=10.0`), Tesseract OCR binary |
| **Embeddings & Reranking** | `sentence-transformers>=3.0` (`BAAI/bge-small-en-v1.5` default in code / `sentence-transformers/all-MiniLM-L6-v2` in `.env.example`; optional `cross-encoder/ms-marco-MiniLM-L-6-v2`) |
| **Vector Index** | ChromaDB (`chromadb>=1.1,<2.0`, persistent/HTTP/ephemeral; uses internal `chroma.sqlite3` for local persistence) |
| **LLM Gateway** | `httpx>=0.27` calling local Ollama (`/api/chat`, `/api/tags`, `/api/ps`, `/api/show`) or OpenAI-compatible `/v1/chat/completions` (e.g., `medgemma2:e4b-q4_K_M`) |
| **Frontend** | React 18, TypeScript 5.7, Vite 5.4, React Router 6, Tailwind CSS 3.4, Radix UI, React Hook Form + Zod, Lucide icons, Sonner |
| **Testing & Evaluation** | Pytest, `pytest-asyncio`, Vitest + Testing Library (`jsdom`), custom `app.ai.evaluation` CLI (`psutil` used by runner) |

> **Note on `requirements.txt`:** Root `requirements.txt` includes `langchain`, `langchainhub`, and `langgraph` declarations at the bottom, and `backend/requirements.txt` includes `-r ../requirements.txt`. However, **no application, RAG, worker, or test file imports or uses LangChain or LangGraph**—the entire pipeline is implemented directly in Python.

---

## 5. System Architecture

The backend is structured as a **modular monolith** in FastAPI (`backend/app/`) paired with an asynchronous Celery worker process sharing the same codebase. PostgreSQL is the authoritative system of record; MinIO stores raw PDFs; Redis handles transient job queues; ChromaDB stores rebuildable chunk vectors.

```mermaid
flowchart TB
    User["Authenticated Clinician (Browser)"] --> FE["React 18 + Vite UI (:5173)"]
    FE -->|"/api/v1 (Bearer JWT)"| API["FastAPI Modular Monolith (:8000)"]

    subgraph Data_Stores["Authoritative & Derived Storage"]
        PG[("PostgreSQL 17\nemr_intelligence\n(21 Tables, 17 with FORCE RLS)")]
        MinIO[("MinIO Private Bucket\nemr-documents")]
        Chroma[("ChromaDB Vector Index\nDerived & Rebuildable")]
        Redis[("Redis 7\nEphemeral Broker & Result Backend")]
    end

    API -->|"emr_app (NOBYPASSRLS)\nset_config(app.current_hospital_id)"| PG
    API -->|"Upload / Stream PDF bytes"| MinIO
    API -->|"Enqueue ingestion task"| Redis

    Redis --> Worker["Celery Worker\napp.workers.tasks"]
    Worker -->|"Read PDF bytes"| MinIO
    Worker -->|"PyMuPDF + Tesseract OCR\nStructureAwareChunker"| PG
    Worker -->|"SentenceTransformer\nEmbeddings (384-dim)"| Chroma

    subgraph RAG_Runtime["Authorized RAG & Guardrails"]
        InputGuard["Input Guardrails & Patient Auth"]
        Rewriter["Query Rewriter & Planner"]
        Hybrid["Structured + BM25 + Chroma RRF"]
        Context["Context Budgeter & Conflict Detector"]
        Gateway["ModelGatewayProtocol\n(Ollama / OpenAI-compatible)"]
        OutputGuard["Citation Resolver & Output Guardrails"]
    end

    API --> InputGuard --> Rewriter --> Hybrid
    Hybrid <-->|"Revalidate IDs & Fetch Text"| PG
    Hybrid <-->|"Filtered Cosine Search"| Chroma
    Hybrid --> Context --> Gateway --> LLM["Local LLM Runtime\n(e.g., Ollama MedGemma 2 E4B)"]
    Gateway --> OutputGuard --> PG
```

See [docs/architecture/SYSTEM_ARCHITECTURE.md](docs/architecture/SYSTEM_ARCHITECTURE.md) and [docs/architecture/BACKEND_ARCHITECTURE.md](docs/architecture/BACKEND_ARCHITECTURE.md) for component responsibilities and package boundaries.

---

## 6. Complete RAG Pipeline

The end-to-end RAG execution spans two decoupled pipelines: **asynchronous document ingestion** and **synchronous patient-scoped query answering**.

```mermaid
flowchart LR
    subgraph Ingestion["Async Document Ingestion (Celery)"]
        U1["POST /patients/{id}/documents"] --> V1["PDF Guardrails\n(.pdf, %PDF-, size, pages, SHA-256)"]
        V1 --> M1["Put PDF in MinIO\nCreate Document + Version + Job"]
        M1 --> W1["Task 1: PyMuPDF Extraction\n+ Selective Tesseract OCR"]
        W1 --> W2["Task 2: StructureAwareChunker\n+ Metadata + Embeddings"]
        W2 --> W3["Task 3: Upsert Vectors\nto ChromaDB"]
    end

    subgraph Query["Sync Patient-Scoped RAG Query"]
        Q1["POST /patients/{id}/queries"] --> G1["validate_query_input()\n+ Patient Auth (404 if denied)"]
        G1 --> R1["rewrite_medical_query()\n+ plan_patient_query()"]
        R1 -->|"clarification_required"| C1["Short-circuit: Abstained\nAsk Clarification"]
        R1 -->|"demographic_lookup"| D1["Deterministic Patient\nDemographic Draft (No LLM)"]
        R1 -->|"Clinical / Doc Tasks"| H1["Structured PG + Hybrid BM25/Chroma\n+ Temporal + Rerank + Conflicts"]
        H1 -->|"No Evidence"| E1["Short-circuit: Abstained\nInsufficient Evidence"]
        H1 --> B1["assemble_rag_context()\n(XML tags, char budget)"]
        B1 --> L1["ModelGateway.generate()\nStrict JSON DraftGenerationOutput"]
        L1 --> S1["ServerCitationResolver\n+ validate_generated_output()"]
        S1 --> P1["Persist AiQuery, RetrievalRun,\nAiResponse, AiCitation"]
    end
```

---

## 7. Retrieval Architecture & Hybrid Search

Retrieval is orchestrated by `AuthorizedRetrievalService` (`backend/app/services/retrieval_service.py`) and combines four mechanisms:

1. **Structured PostgreSQL Retrieval (`StructuredRetriever`, `structured.py`):**
   Queries `patients` (with exact `calculate_age_years`), `appointments`, `encounters`, `documents` (metadata), and `clinical_notes` (SOAP sections + `vitals_json`) strictly scoped by `hospital_id` and `patient_id`.
2. **Sparse Lexical Retrieval (`SparseBM25Retriever`, `sparse.py`):**
   Loads up to 500 active, `extracted`/`indexed` `DocumentChunk` rows for the authorized patient from PostgreSQL and scores them in memory using **Okapi BM25** (`k1=1.5`, `b=0.75`, Robertson–Sparck Jones IDF). Clinical tokenization preserves numbers, decimals, ratios (`128/78`), units (`mg/dl`), and ion notation (`k+`), applies 2x term weighting to `section_heading` and `display_name`/`document_type`, and applies a `1.1x` boost when a chunk's `document_type` matches `plan.preferred_document_types`.
3. **Dense Vector Retrieval (`ChromaVectorIndex` + `VectorIndexService`):**
   Embeds the query via `EmbeddingAdapterProtocol`, queries ChromaDB with mandatory `$and` metadata filters (`hospital_id`, `patient_id`, and optional `document_id`), and **revalidates every returned `chunk_id` in PostgreSQL** (`Document.status == "active"`, `DocumentVersion.processing_status in ("extracted", "indexed")`), discarding stale or unauthorized hits and loading canonical text from PostgreSQL.
4. **Optional Extensions:**
   - **Parent-Child Retrieval (`ParentChildRetriever`):** Controlled by `PARENT_CHILD_RETRIEVAL_ENABLED` (default `false`). Dynamically splits parent chunks into `~420`-char child spans (preserving table headers), scores children via BM25 + cosine similarity, fuses via RRF, and rolls up to deduplicated parent `DocumentChunk` records.
   - **Temporal Retrieval (`temporal.py`):** Controlled by `TEMPORAL_RETRIEVAL_ENABLED` (default `true`). Classifies temporal intent (`none`, `latest`, `previous`, `trend`, `point_in_time`), annotates chunks with strictly source-backed clinical dates, and adjusts ordering without sacrificing relevance.
   - **Cross-Encoder Reranking (`CrossEncoderReranker`):** Controlled by `RERANKER_ENABLED` (default `false`). When enabled, scores already-authorized candidates using `cross-encoder/ms-marco-MiniLM-L-6-v2` on CPU (`RERANKER_DEVICE=cpu`) with graceful fallback (`reranker_unavailable`) if unavailable.

> **Retrieval Techniques Status:** Hybrid BM25 + dense search, RRF, query rewriting/expansion, cross-encoder reranking (optional), and parent-child retrieval (optional) are **implemented**. **MMR (Maximal Marginal Relevance)**, **HyDE (Hypothetical Document Embeddings)**, and **LLM contextual compression** are **not implemented** and are documented as potential future improvements.

---

## 8. Reciprocal Rank Fusion (RRF)

`HybridRetriever` (`RETRIEVER_VERSION = "hybrid-bm25-rrf-v2"`, replacing the earlier `hybrid-rrf-v1` iteration) merges dense ChromaDB rankings and sparse Okapi BM25 rankings using Reciprocal Rank Fusion keyed by stable PostgreSQL `chunk_id`:

$$\text{RRF}(d) = \sum_{r \in R(d)} \frac{1}{k + \max(1, r)}$$

where $k = 60$ and $r$ is the 1-based rank of chunk $d$ in each retrieval list (`vector` and `lexical`).

Additionally, when `QUERY_REWRITE_STRATEGY=dual_rrf` (default), `AuthorizedRetrievalService` executes retrieval for both the **original normalized query** and the **rewritten query** (`candidate_top_k = min(25, max(fetch_k, fetch_k * 2))`) and fuses both ranked `HybridRetrievalResult` lists through a second RRF pass (`merge_hybrid_results_rrf`, also with $k=60$). Ties break deterministically by `-chunk_index` and descending score.

See [docs/rag/HYBRID_RETRIEVAL_AND_RRF.md](docs/rag/HYBRID_RETRIEVAL_AND_RRF.md) for mathematical details and graceful vector-outage fallback behavior.

---

## 9. Query Planning & Task Types

`plan_patient_query` (`backend/app/rag/retrieval/planner.py`) deterministically classifies every validated query into one of **8 `QueryTaskType` values** using ordered keyword rules (`_TASK_RULES`) and demographic regex matching (`_DEMOGRAPHIC_RE`):

| # | `QueryTaskType` | Trigger Keywords / Pattern | `retrieve_unstructured` | Preferred Document Types |
|---|---|---|---|---|
| 1 | `cross_document_comparison` | `compare`, `comparison`, `conflict`, `discrepancy`, `differ`, `between documents` | `True` | — |
| 2 | `lab_result_summary` | `lab`, `laboratory`, `glucose`, `hba1c`, `hemoglobin`, `sodium`, `potassium`, `creatinine`, `panel`, `test result` | `True` | `lab_report` |
| 3 | `medication_lookup` | `medication`, `medications`, `prescription`, `prescribed`, `dose`, `dosage`, `drug`, `mg`, `tablet` | `True` | `prescription` |
| 4 | `encounter_summary` | `encounter`, `visit`, `chief complaint`, `assessment`, `discharge`, `admission`, `progress note`, `soap`, `subjective`, `objective`, `plan`, `vitals` | `True` | `discharge_summary`, `progress_note` |
| 5 | `timeline_summary` | `timeline`, `history`, `chronological`, `recent`, `appointments`, `over time` | `True` | — |
| 6 | `document_lookup` | `document`, `pdf`, `report`, `upload`, `page`, `scan` | `True` | — |
| 7 | `demographic_lookup` | `age`, `how old`, `dob`, `date of birth`, `sex`, `gender`, `mrn`, `patient's name`, `demographics` (when not matched by rules 1–6) | `False` | — (handled deterministically from `Patient`) |
| 8 | `general_record_summary` | Default fallback when no specific rule matches | `True` | — |

*(Note: Early project design notes referenced seven clinical retrieval task types; the implementation adds `demographic_lookup` as an eighth deterministic task type so age, DOB, sex, name, and MRN lookups never require vector retrieval or LLM inference.)*

Prior to planning, `rewrite_medical_query` (`rewriter.py`) performs deterministic spelling correction, clinical abbreviation expansion, entity/temporal extraction, and conversational follow-up resolution (`conversation_history`), returning `clarification_required=True` if an anaphoric reference (`"it"`, `"that dose"`, `"previous value"`) cannot be resolved safely.

---

## 10. Embedding & Vector Database Architecture

- **Strict Isolation from LLM:** Embeddings are handled by `EmbeddingAdapterProtocol` (`backend/app/rag/embeddings/adapter.py`), completely decoupled from the generation model gateway.
- **Production Adapter (`SentenceTransformerEmbeddingAdapter`):**
  - Default in `Settings` (`config.py`): `BAAI/bge-small-en-v1.5` (384 dimensions).
  - Default in `.env.example`: `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions, used in all recorded `backend/eval/baselines/` runs).
  - Preprocessing (`preprocess_for_embedding`): deterministic whitespace normalization (`EMBEDDING_PREPROCESSING_VERSION=v1`), L2-normalized vectors (`normalize_embeddings=True`), `EMBEDDING_LOCAL_FILES_ONLY=true` to avoid unexpected runtime downloads.
- **Deterministic Hash Fallback (`DeterministicHashEmbeddingAdapter`):**
  - Generates deterministic 384-dim unit vectors from SHA-256 digests (`deterministic-hash-v1`).
  - **Only** used in unit/integration tests and offline evaluation (`--embedder hash`); it is **not** silently substituted in production API endpoints if the SentenceTransformer model is missing.
- **ChromaDB Storage (`ChromaVectorIndex`):**
  - Collection naming: `{CHROMA_COLLECTION_PREFIX}_{sanitized_model_id}_{dimension}` (e.g., `emr_chunks_sentence-transformers_all-MiniLM-L6-v2_384`), configured with `hnsw:space: cosine`.
  - Modes (`CHROMA_MODE`): `persistent` (`CHROMA_PERSIST_DIR=./data/chroma`, backed internally by ChromaDB's `chroma.sqlite3`), `http` (`CHROMA_HOST:CHROMA_PORT`), or `ephemeral` (tests/eval).
  - **No canonical text in ChromaDB:** Only `ids` (`DocumentChunk.id`), `embeddings`, and restrictive scalar `metadatas` are stored. Full deterministic rebuild is available via `python -m app.rag.indexing.rebuild --reset`.

---

## 11. Context Assembly & Context Budgeting

`assemble_rag_context` (`backend/app/rag/context/builder.py`) serializes retrieved evidence into bounded XML-tagged blocks within `LLM_MAX_CONTEXT_CHARS` (default `8000` in `config.py`; `4500` in `.env.example`):

- **Structured Records:** `<structured_record type="..." id="..." source_kind="structured_emr_record" status="..." timestamp="...">` containing canonical JSON (`json.dumps(rec.data, sort_keys=True)`).
- **Document Chunks:** `<document_chunk chunk_id="..." document_id="..." document_version_id="..." document_type="..." pages="..." report_date="..." document_created_at="..." encounter_date="..." measurement_date="..." med_start_date="..." med_end_date="..." entities="..." extraction_methods="..." quality_warnings="..." section="...">`.
- **Task-Aware Prioritization:** For document-centric tasks (`lab_result_summary`, `medication_lookup`, `document_lookup`, `cross_document_comparison`), the patient demographic anchor is included first, followed by `evidence_chunks`, and then remaining structured records if character budget remains.
- **Inherited Limitations & Contradictions:** Automatically appends warnings for vector outage (`vector_retrieval_unavailable`), OCR usage (`ocr_fallback_used`, `low_ocr_confidence`), incomplete table fragments (`validate_table_row_completeness`), context truncation, and `<detected_conflict>` blocks from `detect_bundle_conflicts`.

---

## 12. LLM Generation Architecture

- **Provider-Neutral Gateway (`backend/app/ai/gateway/base.py`, `backend/app/ai/providers/http_providers.py`):**
  - `OllamaModelGateway` (`LLM_PROVIDER=ollama`, default `http://127.0.0.1:11434`): calls `/api/chat` with `stream: false`, `format: <JSON schema>`, `temperature: 0.0`, `num_predict`, `num_ctx`, optional `num_gpu` offload cap, `keep_alive`, and `/api/show` capability check to disable `think` mode (`think: false`) on thinking-capable models so reasoning tokens do not exhaust `num_predict`. Includes an automatic CPU retry (`num_gpu=0`) if Ollama returns a CUDA/runner crash when `LLM_NUM_GPU` is unset.
  - `OpenAICompatibleGateway` (`LLM_PROVIDER=openai_compatible`): calls `/v1/chat/completions` with `response_format: {"type": "json_object"}` for local vLLM or llama.cpp servers.
- **Explicit Model Verification Gate:** `resolve_model_verification` marks any model with `LLM_MODEL_VERIFIED=false` (the default for `medgemma2:e4b-q4_K_M` / `medgemma-2-e4b-unverified`) with an explicit `verification_note` surfaced in `model_metadata` and response `limitations`.
- **Grounded Prompt & Strict Output Schema (`backend/app/ai/prompts/grounded_emr.py`, `backend/app/rag/generation/schemas.py`):**
  - `GROUNDED_SYSTEM_PROMPT` (`grounded-emr-v1`) instructs the model to treat `<document_chunk>` text as untrusted quoted data, avoid diagnosis/prescribing/triage, separate `citations` (chunks) from `structured_references` (EMR records), and emit a single JSON object validated strictly (`extra="forbid"`) against `DraftGenerationOutput`.
  - **Evidence Statuses:** `answered`, `partial_evidence`, `conflicting_evidence`, `insufficient_evidence`.
  - **Deterministic Short-Circuits:** Ambiguous queries (`clarification_required`), zero-evidence bundles (`no_matching_evidence_found`), and `demographic_lookup` queries bypass LLM generation completely.

---

## 13. Evidence Validation & Citation Resolution

Every model-proposed citation and structured reference is verified server-side before being returned or persisted (`backend/app/rag/validation/citation_resolver.py`):

1. **Bundle Membership Check:** `cite.chunk_id` must exist in the authorized `RetrievalBundle` returned for that request.
2. **PostgreSQL Ownership & Status Check:** Queries `document_chunks` joined to `document_versions` and `documents` under `app.current_hospital_id`, enforcing `hospital_id`, `patient_id`, `Document.status == "active"`, and `DocumentVersion.processing_status in ("extracted", "indexed")`.
3. **Version & Page Span Verification:** Verifies `cite.document_id == document.id`, `cite.document_version_id == version.id`, `cite.page_number` is within the chunk's `document_chunk_pages` span, and the page exists in `document_pages`.
4. **Quote & Multi-Page Verification:** Normalizes whitespace/case and verifies `cite.quote` is a substring of `chunk.text`. For multi-page chunks, resolves/verifies `page_number` against `DocumentPage.extracted_text`.
5. **Structured Reference Verification:** `verify_structured_references` accepts only `(record_type, record_id)` pairs present in `bundle.structured_records`.

---

## 14. Guardrails & Security Architecture

Guardrails are enforced deterministically across four layers (never relying on system prompts alone):

| Layer | Module | Enforced Controls |
|---|---|---|
| **Document Upload** | `app/guardrails/document/validator.py` | Rejects empty payloads, >`MAX_UPLOAD_SIZE_BYTES` (10 MiB), non-`.pdf` extension, non-PDF MIME, missing `%PDF-` magic header, encrypted/password-protected PDFs, 0-page or >`MAX_PDF_PAGES` (50) PDFs; sanitizes `display_name`; deduplicates via per-patient SHA-256; enforces Pillow `MAX_IMAGE_PIXELS = 50_000_000` during OCR. |
| **Input Query** | `app/guardrails/input/query_guard.py` | Strips control characters, enforces 3–2000 char bounds, rejects diagnostic/prescribing/treatment/triage queries (`UNSUPPORTED_CLINICAL_TASK`), and blocks known prompt-injection/bypass phrasing (`QUERY_POLICY_VIOLATION`). |
| **Rewrite Preservation** | `app/rag/retrieval/rewriter.py` | Verifies rewritten queries preserve all numbers, units, ISO dates, years, negations, and medical entities, invent no new numbers/dates, and pass `validate_query_input()`; falls back to original query on violation. |
| **Output Validation** | `app/guardrails/output/validator.py` | Rejects diagnostic/prescribing/triage phrasing (`SCOPE_VIOLATION_*`), internal DB URIs or MinIO `tenants/...` keys (`INTERNAL_ARTIFACT_LEAKAGE`), unauthorized UUIDs (`UNAUTHORIZED_IDENTIFIER_IN_ANSWER`), unsupported numeric measurements (`UNSUPPORTED_NUMERIC_CLAIM`), missing verified evidence (`MISSING_VERIFIED_EVIDENCE`), rejected citations (`INVALID_CITATIONS_REJECTED`, downgrading `answered` → `partial_evidence`), and silent conflict resolution (`UNRESOLVED_CONTRADICTION_DETECTED`, forcing `conflicting_evidence`). Hard failures force `status="abstained"` and `evidence_status="insufficient_evidence"`. |

See [docs/security/GUARDRAILS.md](docs/security/GUARDRAILS.md) for the full 16-control security audit and limitation analysis.

---

## 15. Patient-Level Authorization & Tenant Isolation

Tenant and patient isolation is enforced in depth at every layer:

1. **JWT & Active Membership Verification (`app/api/dependencies/auth.py`):** Every protected endpoint requires a valid HS256 Bearer JWT (`sub`, `hospital_id`, `exp`). `get_current_principal` queries PostgreSQL to confirm `User.status == "active"`, `Hospital.status == "active"`, and `UserHospitalMembership.status == "active"`, then loads tenant-scoped `Role` records.
2. **Role-Based Access Control (RBAC):**
   - `CLINICAL_READ_ROLES`: `platform_admin`, `hospital_admin`, `doctor`, `nurse`, `records_staff` (`auditor` is denied clinical access).
   - `CLINICAL_WRITE_ROLES`: `platform_admin`, `hospital_admin`, `doctor`, `nurse`, `records_staff`.
   - `DOCUMENT_UPLOAD_ROLES`: `platform_admin`, `hospital_admin`, `doctor`, `records_staff` (`nurse` cannot upload documents).
3. **PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`):** All 17 tenant-owned tables enforce `hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid`. The runtime application role `emr_app` has `NOSUPERUSER` and `NOBYPASSRLS` (`01-init-emr-db.sh`). Every service/dependency sets `SELECT set_config('app.current_hospital_id', :hid, true)` inside the transaction.
4. **Composite Tenant Foreign Keys:** Child tables reference `(hospital_id, parent_id)` with `ON DELETE RESTRICT`, making cross-tenant foreign keys impossible at the schema level.
5. **Authorize Before Retrieval:** `AuthorizedRetrievalService` calls `StructuredRetriever.require_authorized_patient(hospital_id, patient_id)` *before* query rewriting, BM25 search, or ChromaDB querying (returning `404 RESOURCE_NOT_FOUND` on cross-tenant or missing patient IDs to prevent ID enumeration).
6. **Vector Revalidation:** ChromaDB metadata filtering is treated as an optimization only; `VectorIndexService.revalidate_candidates` verifies every `chunk_id` in PostgreSQL before context assembly.

---

## 16. Frontend Capabilities

Located in `frontend/src/` (React 18 + TypeScript + Tailwind CSS + Radix UI, themed with a calm "Sakura" clinical design system):

- **Authentication & Session (`LoginPage.tsx`, `AuthContext.tsx`):** Split-screen login with Zod validation, quick-fill buttons for synthetic seed accounts, Bearer token stored in `window.sessionStorage` (never `localStorage` for PHI), automatic 401 session clear, and role-derived UI flags (`canWriteClinical`, `canUploadDocuments`).
- **Clinical Overview (`OverviewPage.tsx`):** Live KPIs (patients, clinical PDFs, SOAP notes, encounters, MedGemma gateway status) and recent activity feeds.
- **Patient Directory & Chart (`PatientsPage.tsx`, `PatientProfilePage.tsx`):** Searchable/paginated patient registry, patient creation (`CreatePatientDialog`), encounter creation (`CreateEncounterDialog`), chronological timeline, **SOAP Notes & Structured Vitals editor** (`SoapNotesPanel` with draft/final locking), **PDF Upload & Document Inspector** (`PatientDocumentsPanel` with XHR upload progress, job polling, inline authorized PDF iframe preview, extracted pages, and indexed chunks), and patient RAG query history.
- **MedGemma RAG Assistant (`AssistantPage.tsx`, `CitationViewerDialog.tsx`):** Patient-scoped question composer, `top_k` & structured-EMR toggles, gateway health indicator, evidence status/guardrail badges, verified quotes, structured record references, query history replay, and a side-by-side Citation Viewer Dialog streaming the authorized PDF page alongside extracted page text.
- **Processing Activity & Settings (`ActivityPage.tsx`, `SettingsPage.tsx`):** Auto-refreshing Celery job monitor, hospital document list, session/tenant diagnostics, and live `/health/ready` + `/ai/health` probes.

---

## 17. Backend Architecture

`backend/app/` separates HTTP routing, dependencies, domain services, repositories, document processing, RAG engine, AI gateway, guardrails, and Celery workers:

- `app/main.py`: `create_app()` factory, strict CORS, security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`), `X-Request-ID` correlation, request timing/metrics, and centralized exception handlers (`app/core/exceptions.py`).
- `app/api/routes/`: `auth.py`, `health.py`, `patients.py`, `documents.py`, `retrieval.py`, `queries.py` mounted under `API_V1_PREFIX=/api/v1`.
- `app/services/`: `clinical_service.py`, `document_service.py`, `object_storage.py`, `chunking_service.py`, `vector_index_service.py`, `retrieval_service.py`, `rag_generation_service.py`.
- `app/modules/`: `patients/`, `appointments/`, `encounters/`, `documents/` (repositories and Pydantic v2 schemas).
- `app/workers/`: `celery_app.py`, `ingestion.py`, `retry_policy.py`, `tasks.py`.

---

## 18. Database Architecture

- **PostgreSQL 17 (`emr_intelligence`, single `public` schema, 7 Alembic migrations `20261209_0001`–`20261209_0007`):**
  - **4 Global/Catalog Tables:** `hospitals`, `users`, `roles`, `permissions`.
  - **17 Tenant-Scoped RLS Tables:** `departments`, `user_roles`, `staff_profiles`, `patients`, `appointments`, `encounters`, `clinical_notes`, `documents`, `document_versions`, `processing_jobs`, `document_pages`, `document_chunks`, `document_chunk_pages`, `ai_queries`, `retrieval_runs`, `ai_responses`, `ai_citations`.
  - *(Note: `user_hospital_memberships` is tenant-linked without RLS so `/auth/login` and `get_current_principal` can resolve active memberships before setting `app.current_hospital_id`.)*
- **MinIO (`emr-documents`):** Stores immutable PDF binaries under server-generated keys (`tenants/{hospital_id}/patients/{patient_id}/documents/{document_id}/v{version}/{uuid4}.pdf`).
- **ChromaDB:** Stores derived 384-dim embeddings and scalar IDs/metadata only.
- **SQLite:** Used **only internally by ChromaDB** (`chroma.sqlite3` in `CHROMA_PERSIST_DIR`) for local persistent metadata/segments; **not** used as an application relational database.

See [docs/architecture/DATABASE_ARCHITECTURE.md](docs/architecture/DATABASE_ARCHITECTURE.md) for the complete ER diagram, table inventory, and backup/restore runbook.

---

## 19. Installation Instructions

### Prerequisites

- **Python 3.12+**
- **Node.js 20+** and **pnpm** (the frontend uses `pnpm-lock.yaml` / `pnpm-workspace.yaml`)
- **Docker Desktop** (with `docker compose`) for PostgreSQL 17, MinIO, Redis 7, and optional HTTP ChromaDB
- **Tesseract OCR** binary (optional for native-text PDFs; required for scanned-page OCR fallback)
- **Ollama** (optional for retrieval-only tests; required for live local LLM generation)

### 1. Clone and Create Python Virtual Environment

```powershell
git clone <your-repo-url>
cd EMR-RAG-Medical-Document-Intelligence
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(Note: If running the automated evaluation CLI `app.ai.evaluation.cli`, ensure `psutil` is installed in the environment if not already present transitively.)*

### 2. Install Frontend Dependencies

```powershell
cd frontend
pnpm install
cd ..
```

### 3. Configure Environment & Start Infrastructure

```powershell
Copy-Item .env.example .env
# Edit .env to replace CHANGE_ME_* placeholders and set a >=32-byte JWT_SECRET_KEY
docker compose up -d postgres minio redis
```

*(Add `chroma` to `docker compose up -d` if setting `CHROMA_MODE=http`; by default `CHROMA_MODE=persistent` writes locally to `CHROMA_PERSIST_DIR=./data/chroma`.)*

### 4. Apply Alembic Migrations & Seed Synthetic Data

```powershell
cd backend
..\.venv\Scripts\alembic.exe upgrade head

# Seed synthetic hospitals, departments, roles, permissions, and users
# Supply DEV_SEED_PASSWORD only locally if you want to log in with seeded accounts:
$env:DEV_SEED_PASSWORD = "LocalSyntheticDevPassword123!"
..\.venv\Scripts\python.exe -m app.database.seed
Remove-Item Env:DEV_SEED_PASSWORD
cd ..
```

Seeded synthetic accounts (`SYNTH-HOSP-A` and `SYNTH-HOSP-B`):
- `synthetic.admin@emr-seed.invalid` (`hospital_admin`, `SYNTH-HOSP-A`)
- `synthetic.doctor.north@emr-seed.invalid` (`doctor`, `SYNTH-HOSP-A`)
- `synthetic.nurse.north@emr-seed.invalid` (`nurse`, `SYNTH-HOSP-A`)
- `synthetic.records.north@emr-seed.invalid` (`records_staff`, `SYNTH-HOSP-A`)
- `synthetic.doctor.south@emr-seed.invalid` (`doctor`, `SYNTH-HOSP-B`)

---

## 20. Environment Configuration

Copy `.env.example` to `.env` at the repository root (`backend/app/core/config.py` reads `.env` from the project root). Key variable groups:

- **Application & Security:** `APP_ENV`, `LOG_LEVEL`, `JWT_SECRET_KEY` (required, >=32 bytes, cannot start with `CHANGE_ME` outside `APP_ENV=test`), `JWT_EXPIRE_MINUTES` (`60`), `CORS_ORIGINS` (explicit origins only, wildcard `*` rejected).
- **PostgreSQL:** `POSTGRES_HOST`, `POSTGRES_PORT` (`5432`), `POSTGRES_DB` (`emr_intelligence`), `POSTGRES_USER` (`emr_admin`), `POSTGRES_PASSWORD`, `EMR_APP_USER` (`emr_app`), `EMR_APP_PASSWORD`, pool settings (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, etc.).
- **MinIO & Upload Limits:** `MINIO_ENDPOINT` (`127.0.0.1:9000`), `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `MINIO_BUCKET` (`emr-documents`), `MINIO_SECURE` (`false`), `MAX_UPLOAD_SIZE_BYTES` (`10485760`), `MAX_PDF_PAGES` (`50`).
- **Redis & Celery:** `CELERY_BROKER_URL` (`redis://127.0.0.1:6379/0`), `CELERY_RESULT_BACKEND` (`redis://127.0.0.1:6379/1`).
- **Extraction & OCR:** `PIPELINE_VERSION` (`v1`), `OCR_MIN_CHAR_THRESHOLD` (`40`), `OCR_DPI` (`200`), `OCR_LANGUAGE` (`eng`), `TESSERACT_CMD` (optional explicit binary path).
- **Chunking & Embeddings:** `CHUNKER_VERSION` (`v1`), `CHUNK_MAX_CHARS` (`1200`), `CHUNK_OVERLAP_CHARS` (`150`), `CHUNK_PRESERVE_PAGE_BOUNDARIES` (`true`), `EMBEDDING_MODEL_ID` (`sentence-transformers/all-MiniLM-L6-v2` in `.env.example`; `BAAI/bge-small-en-v1.5` default in `config.py`), `EMBEDDING_DIMENSION` (`384`), `EMBEDDING_LOCAL_FILES_ONLY` (`true`).
- **ChromaDB:** `CHROMA_MODE` (`persistent`), `CHROMA_PERSIST_DIR` (`./data/chroma`), `CHROMA_HOST`, `CHROMA_PORT` (`8010` in `.env.example` / `docker-compose.yml`), `CHROMA_COLLECTION_PREFIX` (`emr_chunks`).
- **Local LLM & Advanced RAG Flags:** `LLM_PROVIDER` (`ollama`), `LLM_BASE_URL` (`http://127.0.0.1:11434`), `LLM_MODEL_ID` (`medgemma2:e4b-q4_K_M` in `.env.example`), `LLM_MODEL_VERIFIED` (`false`), `LLM_TIMEOUT_SECONDS`, `LLM_MAX_TOKENS` (`1024`), `LLM_MAX_CONTEXT_CHARS` (`4500` in `.env.example`, `8000` in `config.py`), `LLM_TEMPERATURE` (`0.0`), `LLM_NUM_GPU`, `LLM_NUM_CTX` (`4096`), `QUERY_REWRITE_ENABLED` (`true`), `QUERY_REWRITE_STRATEGY` (`dual_rrf`), `RETRIEVAL_MODE` (`hybrid`), `RERANKER_ENABLED` (`false`), `PARENT_CHILD_RETRIEVAL_ENABLED` (`false`), `TEMPORAL_RETRIEVAL_ENABLED` (`true`), `CONTRADICTION_DETECTION_ENABLED` (`true`), `TEMPORAL_PRECEDENCE_MODE` (`neutral_preserve_both`).

See [docs/development/CONFIGURATION.md](docs/development/CONFIGURATION.md) for the complete reference table.

---

## 21. Local Model Setup & Execution

1. **Embedding Model (Offline Cache):**
   Because `EMBEDDING_LOCAL_FILES_ONLY=true` by default, pre-cache `sentence-transformers/all-MiniLM-L6-v2` (or `BAAI/bge-small-en-v1.5`) once before running offline:
   ```powershell
   .\.venv\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"
   ```
2. **Ollama + MedGemma 2 E4B:**
   Install Ollama locally and pull/verify the configured model ID matching `LLM_MODEL_ID`:
   ```powershell
   ollama serve
   ollama pull medgemma2:e4b-q4_K_M
   ```
   On 4 GB VRAM GPUs, configure `LLM_NUM_GPU=10` (partial offload) or `LLM_NUM_GPU=0` (CPU-only) in `.env` if needed. Keep `LLM_MODEL_VERIFIED=false` until you complete independent runtime, license, and hardware validation.
3. **Optional Cross-Encoder Reranker:**
   If enabling `RERANKER_ENABLED=true`, pre-cache `cross-encoder/ms-marco-MiniLM-L-6-v2`.

See [docs/development/LOCAL_MODEL_SETUP.md](docs/development/LOCAL_MODEL_SETUP.md) for details.

---

## 22. Running Backend, Worker & Frontend

Run each process in its own terminal from the repository root:

**1. FastAPI Backend (`:8000`):**
```powershell
cd backend
..\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```
OpenAPI docs are served at `http://127.0.0.1:8000/api/v1/docs`.

**2. Celery Worker (Document Extraction, Chunking & Chroma Indexing):**
```powershell
cd backend
..\.venv\Scripts\celery.exe -A app.workers.celery_app:celery_app worker --loglevel=INFO --pool=solo
```
*(Use `--pool=solo` on Windows.)*

**3. React + Vite Frontend (`:5173`):**
```powershell
cd frontend
pnpm dev
```
Vite proxies `/api` requests to `http://127.0.0.1:8000` (configurable via `VITE_PROXY_TARGET`).

---

## 23. Testing & Evaluation Instructions

### Backend Tests (Unit, API, Security)
```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/unit backend/tests/api backend/tests/security -v
```
Verified in this repository: **112 passed** (`77` unit + `24` API + `11` security).

### Backend Integration Tests (Requires Docker Containers)
Start `postgres`, `minio`, and `redis`, apply `alembic upgrade head`, then run:
```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/integration -v
```
*(Contains **15** integration tests verifying PostgreSQL `FORCE RLS`, Alembic migrations, idempotent seeding, MinIO upload/isolation, worker extraction, chunking, ChromaDB rebuild, and `pg_dump`/`pg_restore`.)*

### Frontend Tests
```powershell
cd frontend
pnpm test
```
Verified in this repository: **2 test files, 4 tests passed** (`login-and-routing.test.tsx`, `soap-and-rag.test.tsx`).

### Automated RAG Evaluation CLI
Run retrieval evaluation against the synthetic datasets (`v1`–`v4`) without needing live Postgres or Ollama:
```powershell
cd backend
..\.venv\Scripts\python.exe -m app.ai.evaluation.cli --dataset v4 --stage retrieval --embedder sentence_transformer
```
Use `--embedder hash` for zero-model-download deterministic tests, `--stage generation` or `--stage e2e` when Ollama is running, `--rerank`, `--parent-child`, or `--baseline <path.json> --fail-on-regression`.

See [docs/development/TESTING.md](docs/development/TESTING.md) for recorded baseline evaluation numbers (`Recall@8`, `MRR`, `nDCG@8`, zero leakage).

---

## 24. Known Limitations

- **Synthetic Data Only / Not Clinically Validated:** Not HIPAA/GDPR-certified, not clinically validated, and `LLM_MODEL_VERIFIED` defaults to `false`.
- **Single-Host Operational Constraints:** In-memory login rate limiter (`_LOGIN_ATTEMPTS` dict) and in-process `MetricsRegistry` reset on process restart and do not share state across multiple API workers.
- **Unfinished Scaffolded Infrastructure & Modules:**
  - `backend/Dockerfile`, `infrastructure/nginx/nginx.conf`, and `infrastructure/monitoring/prometheus/prometheus.yml` are currently empty (0-byte) placeholder files.
  - Modules listed in early scaffolding (`staff`, `departments` CRUD, `diagnoses`, `prescriptions`, `laboratory`, `admissions`, `summaries`, `audit` event query API `/audit-events`, `processing/classification`, `processing/extraction`) are not implemented; implemented domain modules are `patients`, `appointments`, `encounters` (including `clinical_notes`), and `documents`.
- **Retrieval & Reranking Tradeoffs:**
  - `SparseBM25Retriever` loads up to `max_patient_chunks=500` active chunks per patient into Python memory per query; large patient histories beyond 500 chunks are truncated.
  - Cross-encoder reranking (`RERANKER_ENABLED=false`) and parent-child retrieval (`PARENT_CHILD_RETRIEVAL_ENABLED=false`) are disabled by default after benchmarking tradeoffs (cross-encoder added CPU latency and slightly lower Recall@3 on `v2`; parent-child improved recall on `v3`/`v4` with an MRR dip on `v3`).
- **Evaluation Baselines:** Recorded JSON/Markdown baselines in `backend/eval/baselines/` cover `stage=retrieval` only; `generation` and `e2e` stages are implemented and unit-tested with mock gateways, with no live Ollama generation baseline checked into `backend/eval/baselines/`.
- **OCR Host Dependency:** Scanned PDF OCR requires the external Tesseract executable (`TESSERACT_CMD` or `PATH`); `pytesseract` alone will raise `OcrUnavailableError`.
- **In-Process BM25 & Output Regex Guardrails:** Numeric measurement verification checks number presence in the retrieved corpus (`_find_unsupported_measurements`), and scope/injection regexes are deterministic first-line defenses rather than semantic classifiers.

See [docs/limitations/CURRENT_LIMITATIONS.md](docs/limitations/CURRENT_LIMITATIONS.md) for the complete technical analysis.

---

## 25. Future Improvements

- Implement **Maximal Marginal Relevance (MMR)** for evidence diversity, **HyDE** (if benchmarked beneficial), and **contextual compression** for tight VRAM/context budgets.
- Benchmark and record live local Ollama `generation` and `e2e` baselines across `v1`–`v4` evaluation datasets.
- Implement append-only `audit_events` persistence and `/api/v1/audit-events` endpoint, plus `/api/v1/departments` lookup endpoints for appointment scheduling UI.
- Complete `backend/Dockerfile`, `infrastructure/nginx/nginx.conf`, and `infrastructure/monitoring/prometheus/prometheus.yml` for containerized full-stack deployment.
- Move rate limiting to Redis for multi-worker deployments and add an explicit database-backed BM25/FTS index (`tsvector` / GIN) if patient chunk counts scale beyond 500 chunks.

See [docs/limitations/FUTURE_ROADMAP.md](docs/limitations/FUTURE_ROADMAP.md).

---

## 26. Project Directory Structure

```text
EMR-RAG-Medical-Document-Intelligence/
├── .env.example                       # Local environment template
├── .gitignore
├── docker-compose.yml                 # PostgreSQL 17, MinIO, Redis 7, ChromaDB
├── LICENSE
├── project_structure.py               # Initial directory scaffold helper
├── README.md
├── requirements.txt                   # Root Python dependencies
├── backend/
│   ├── alembic.ini
│   ├── Dockerfile                     # (Empty placeholder)
│   ├── pytest.ini
│   ├── requirements.txt               # References ../requirements.txt
│   ├── app/
│   │   ├── main.py                    # FastAPI app, middleware, exception handlers
│   │   ├── ai/
│   │   │   ├── evaluation/            # Automated RAG evaluation framework & CLI
│   │   │   ├── gateway/               # ModelGatewayProtocol & runtime metadata
│   │   │   ├── prompts/               # grounded-emr-v1 prompt template
│   │   │   └── providers/             # OllamaModelGateway & OpenAICompatibleGateway
│   │   ├── api/
│   │   │   ├── dependencies/          # JWT auth, tenant membership, RBAC
│   │   │   └── routes/                # auth, health, patients, documents, retrieval, queries
│   │   ├── core/                      # config, exceptions, logging (redacted JSON), metrics, security
│   │   ├── database/                  # connection, base, idempotent seed, Alembic migrations (0001–0007)
│   │   ├── guardrails/                # document/, input/, output/ validators
│   │   ├── models/                    # hospital, identity, clinical, document, rag ORM models
│   │   ├── modules/                   # patients/, appointments/, encounters/, documents/ schemas & repos
│   │   ├── processing/                # pdf/ (PyMuPDF), ocr/ (Tesseract), chunking/ (StructureAwareChunker)
│   │   ├── rag/                       # embeddings/, indexing/, retrieval/, reranking/, context/, generation/, validation/
│   │   ├── services/                  # Domain & RAG orchestration services
│   │   └── workers/                   # Celery app, ingestion processor, retry policy, tasks
│   ├── eval/
│   │   ├── baselines/                 # Recorded retrieval baselines (v1–v4, Tasks 16–21)
│   │   ├── datasets/                  # Synthetic evaluation corpora & cases (v1–v4)
│   │   └── reports/                   # Comparison & ablation evaluation reports
│   └── tests/                         # unit/ (77), api/ (24), security/ (11), integration/ (15)
├── data/
│   └── chroma/                        # Default local persistent ChromaDB directory
├── docs/                              # Comprehensive technical documentation
├── frontend/
│   ├── package.json                   # React 18, Vite, Tailwind, Radix UI, Vitest
│   ├── vite.config.ts
│   └── src/
│       ├── components/                # assistant/, brand/, common/, documents/, patients/, ui/
│       ├── context/                   # AuthContext
│       ├── layouts/                   # ClinicalShell, ProtectedRoute
│       ├── pages/                     # Login, Overview, Patients, PatientProfile, Assistant, Activity, Settings
│       ├── services/                  # Typed fetch/XHR API clients
│       ├── test/                      # Vitest + Testing Library specs
│       └── types/                     # TypeScript API contracts
└── infrastructure/
    ├── monitoring/prometheus/prometheus.yml  # (Empty placeholder)
    ├── nginx/nginx.conf                      # (Empty placeholder)
    └── postgres/init/01-init-emr-db.sh       # Creates emr_app (NOBYPASSRLS) & grants
```

---

## 27. Documentation Index

Start with [docs/README.md](docs/README.md) or jump directly to any subsystem:

- **Architecture:** [System Architecture](docs/architecture/SYSTEM_ARCHITECTURE.md) · [Backend Architecture](docs/architecture/BACKEND_ARCHITECTURE.md) · [Data Flow](docs/architecture/DATA_FLOW.md) · [Database Architecture](docs/architecture/DATABASE_ARCHITECTURE.md)
- **RAG Engine:** [RAG Overview](docs/rag/RAG_OVERVIEW.md) · [Document Ingestion](docs/rag/DOCUMENT_INGESTION.md) · [Chunking & Embeddings](docs/rag/CHUNKING_AND_EMBEDDINGS.md) · [Retrieval Strategies](docs/rag/RETRIEVAL_STRATEGIES.md) · [Hybrid Retrieval & RRF](docs/rag/HYBRID_RETRIEVAL_AND_RRF.md) · [Query Planning](docs/rag/QUERY_PLANNING.md) · [Context Assembly](docs/rag/CONTEXT_ASSEMBLY.md) · [Generation & Citations](docs/rag/GENERATION_AND_CITATIONS.md)
- **Security & Guardrails:** [Guardrails](docs/security/GUARDRAILS.md) · [Authorization & Tenant Isolation](docs/security/AUTHORIZATION_AND_TENANT_ISOLATION.md) · [Data Privacy & PHI](docs/security/DATA_PRIVACY_AND_PHI.md) · [Evidence Validation](docs/security/EVIDENCE_VALIDATION.md)
- **API:** [API Reference](docs/api/API_REFERENCE.md) · [Request/Response Formats](docs/api/REQUEST_RESPONSE_FORMATS.md) · [Error Handling](docs/api/ERROR_HANDLING.md)
- **Development:** [Installation](docs/development/INSTALLATION.md) · [Configuration](docs/development/CONFIGURATION.md) · [Local Model Setup](docs/development/LOCAL_MODEL_SETUP.md) · [Testing & Evaluation](docs/development/TESTING.md) · [Build Progress](docs/development/BUILD_PROGRESS.md)
- **Limitations & Roadmap:** [Current Limitations](docs/limitations/CURRENT_LIMITATIONS.md) · [Future Roadmap](docs/limitations/FUTURE_ROADMAP.md)
