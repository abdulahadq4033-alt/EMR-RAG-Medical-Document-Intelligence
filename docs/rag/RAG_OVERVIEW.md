# RAG Overview

## 1. Design Philosophy

The EMR-RAG engine (`backend/app/rag/`, `backend/app/processing/`, `backend/app/services/retrieval_service.py`, `backend/app/services/rag_generation_service.py`) is built from **plain, deterministic Python modules** without LangChain or LangGraph orchestration. Every stage—from PDF validation through citation verification—is explicitly typed, logged without PHI, and independently testable.

### Core Invariants
1. **Authorize Before Retrieval:** Patient ownership within the authenticated hospital tenant is verified in PostgreSQL *before* query rewriting, BM25 scoring, or ChromaDB search.
2. **PostgreSQL Owns Canonical Text:** ChromaDB stores only derived embeddings and scalar IDs. Every vector hit is revalidated against active PostgreSQL records before context assembly.
3. **Deterministic Rules Outside the LLM:** Query guardrails, spelling/abbreviation normalization, task planning, RRF scoring, temporal selection, table completeness checks, contradiction detection, citation verification, and numeric claim checks run deterministically in Python.
4. **No Silent Fabrication:** Missing evidence, ambiguous pronouns, invalid model JSON, or hard guardrail violations result in explicit `abstained` / `insufficient_evidence` responses rather than best-guess answers.

---

## 2. End-to-End RAG Execution Pipeline

```mermaid
flowchart TD
    Q["User Question + patient_id"] --> IG["1. Input Guardrails\n(validate_query_input)"]
    IG --> AUTH["2. Patient Authorization\n(require_authorized_patient)"]
    AUTH --> RW["3. Medical Query Rewriter\n(spelling, abbrev, history anaphora)"]
    RW -->|"clarification_required=true"| CLAR["Abstain & Ask Clarification"]
    RW --> PLAN["4. Query Planner\n(8 QueryTaskTypes)"]
    PLAN -->|"demographic_lookup"| DEM["Deterministic Patient\nDemographic Draft (No LLM)"]
    PLAN -->|"Clinical / Document Query"| RET["5. Multi-Source Retrieval\nStructured PG + Sparse BM25 + Dense Chroma"]
    RET --> REVAL["6. DB Ownership Revalidation\n+ RRF Fusion (k=60)"]
    REVAL --> TEMP["7. Temporal Annotation &\nSelection (if enabled)"]
    TEMP --> RERANK["8. Optional Cross-Encoder\nReranker (if enabled)"]
    RERANK --> CONF["9. Contradiction Detection\n(neutral_preserve_both)"]
    CONF -->|"No Evidence"| EMPTY["Abstain: insufficient_evidence"]
    CONF --> CTX["10. Context Budgeting\n(LLM_MAX_CONTEXT_CHARS)"]
    CTX --> LLM["11. ModelGateway.generate()\n(Strict JSON DraftGenerationOutput)"]
    LLM --> CITE["12. ServerCitationResolver\n+ Output Guardrails"]
    CITE --> PERSIST["13. Persist AiQuery, RetrievalRun,\nAiResponse, AiCitation"]
```

---

## 3. Feature Implementation Matrix

| Capability | Status in Codebase | Module / Configuration |
|---|---|---|
| PDF Validation, MinIO Storage & Celery Chain | **Implemented** | `app/guardrails/document/validator.py`, `app/workers/tasks.py` |
| PyMuPDF Native Text + Selective Tesseract OCR | **Implemented** | `app/processing/pdf/extractor.py`, `app/processing/ocr/tesseract_ocr.py` |
| Structure-Aware Chunking & Table Header Preservation | **Implemented** | `app/processing/chunking/chunker.py`, `metadata_extractor.py` |
| Isolated SentenceTransformer Embeddings + Hash Test Adapter | **Implemented** | `app/rag/embeddings/adapter.py` |
| ChromaDB Indexing, Filtering & Rebuild CLI | **Implemented** | `app/rag/indexing/chroma_store.py`, `rebuild.py`, `vector_index_service.py` |
| Structured PostgreSQL Retrieval | **Implemented** | `app/rag/retrieval/structured.py` |
| Local Okapi BM25 Sparse Retrieval | **Implemented** | `app/rag/retrieval/sparse.py` |
| Hybrid Retrieval & RRF (`hybrid-bm25-rrf-v2`) | **Implemented** | `app/rag/retrieval/hybrid.py` |
| Medical Query Rewriting & `dual_rrf` Fusion | **Implemented** | `app/rag/retrieval/rewriter.py`, `retrieval_service.py` |
| Deterministic Query Planner (8 Task Types) | **Implemented** | `app/rag/retrieval/planner.py` |
| Temporal Intent & Contradiction Detection | **Implemented** | `app/rag/context/temporal.py`, `contradictions.py` |
| Table-Aware Parsing & Completeness Validation | **Implemented** | `app/rag/context/table_parser.py` |
| Cross-Encoder Reranking (`ms-marco-MiniLM-L-6-v2`) | **Implemented (Disabled by default)** | `app/rag/reranking/cross_encoder.py` (`RERANKER_ENABLED=false`) |
| Parent-Child Retrieval (`parent-child-hybrid-rrf-v1`) | **Implemented (Disabled by default)** | `app/rag/context/parent_child.py` (`PARENT_CHILD_RETRIEVAL_ENABLED=false`) |
| Grounded Generation & Server Citation Verification | **Implemented** | `app/services/rag_generation_service.py`, `citation_resolver.py` |
| Automated RAG Evaluation Framework (v1–v4) | **Implemented (Retrieval baselines recorded)** | `app/ai/evaluation/`, `backend/eval/` |
| Maximal Marginal Relevance (MMR) | **Not Implemented** | Proposed future improvement |
| HyDE (Hypothetical Document Embeddings) | **Not Implemented** | Proposed future improvement |
| LLM Contextual Compression | **Not Implemented** | Proposed future improvement |
