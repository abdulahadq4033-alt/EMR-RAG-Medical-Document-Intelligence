# Retrieval Strategies

This document catalogs every retrieval strategy in `backend/app/rag/`, distinguishing **what is implemented and active**, **what is implemented and configurable**, and **what is not implemented**.

---

## 1. Implemented & Active Strategies

### A. Structured PostgreSQL Retrieval (`StructuredRetriever`)
- **File:** `backend/app/rag/retrieval/structured.py`
- **Role:** Fetches authoritative relational EMR records strictly scoped by `(hospital_id, patient_id)`:
  - `patient` (includes deterministic `calculate_age_years` computed against `encounter_date` if `encounter_id` is provided, else current UTC date)
  - `appointment`, `encounter`, `document_metadata`, and `clinical_note` (SOAP sections + `vitals_json` with formatted `blood_pressure`)
- **Tagging:** Every record is wrapped as a `StructuredRecordItem` with `source_kind="structured_emr_record"`, keeping clinician-entered records distinct from extracted PDF chunks.

### B. Okapi BM25 Sparse Retrieval (`SparseBM25Retriever`)
- **File:** `backend/app/rag/retrieval/sparse.py`
- **Role:** Replaced earlier `ILIKE` substring matching in `hybrid-rrf-v1` with true lexical ranking (`hybrid-bm25-rrf-v2`).
- **Details:**
  - Queries up to `max_patient_chunks=500` active, `extracted`/`indexed` `DocumentChunk` rows for the authorized patient from PostgreSQL.
  - `tokenize_clinical_sparse()` preserves numbers, decimals, ratios (`128/78`), units (`mg/dl`), `%`, ion symbols (`k+`), and splits underscore/hyphen/dot subtokens.
  - Applies 2x term-frequency weighting to `section_heading` and `display_name`/`document_type`.
  - Scores using Okapi BM25 (`k1=1.5`, `b=0.75`, non-negative Robertson–Sparck Jones IDF) and applies a `1.1x` multiplier if `document_type` is in `plan.preferred_document_types`.

### C. Dense Vector Retrieval (`ChromaVectorIndex` + `VectorIndexService`)
- **Files:** `backend/app/rag/indexing/chroma_store.py`, `backend/app/services/vector_index_service.py`
- **Role:** Semantic cosine similarity retrieval over chunk embeddings (`hnsw:space: cosine`).
- **Details:** Filters ChromaDB via `$and` over `hospital_id`, `patient_id` (and optional `document_id`), then **revalidates every returned `chunk_id` in PostgreSQL** (`Document.status == "active"`, `DocumentVersion.processing_status in ("extracted", "indexed")`), discarding stale or unauthorized hits and loading canonical text from PostgreSQL.

### D. Query Rewriting + `dual_rrf` (`rewrite_medical_query`)
- **File:** `backend/app/rag/retrieval/rewriter.py`
- **Status:** Enabled by default (`QUERY_REWRITE_ENABLED=true`, `QUERY_REWRITE_STRATEGY=dual_rrf`, `QUERY_REWRITE_USE_LLM=false`).
- **Role:** Corrects common clinical misspellings, expands abbreviations (`bp` → `blood pressure`, `a1c` → `HbA1c`, `scr` → `serum creatinine`), resolves conversational follow-ups from `conversation_history`, and merges original + rewritten query retrieval rankings via RRF.

### E. Temporal Retrieval (`analyze_temporal_query`, `select_and_order_temporal_chunks`)
- **File:** `backend/app/rag/context/temporal.py`
- **Status:** Enabled by default (`TEMPORAL_RETRIEVAL_ENABLED=true`).
- **Role:** Classifies temporal intent (`none`, `latest`, `previous`, `trend`, `point_in_time`), attaches strictly source-backed dates (`measurement_date`, `encounter_date`, `medication_start_date`, `medication_end_date`, `report_date`, `document_created_at`), and preserves multi-date diversity for `trend`/`previous` queries or recency/target-date preference without dropping high-RRF matches.

---

## 2. Implemented & Configurable (Disabled by Default)

### F. Cross-Encoder Reranking (`CrossEncoderReranker`)
- **File:** `backend/app/rag/reranking/cross_encoder.py`
- **Configuration:** `RERANKER_ENABLED=false`, `RERANKER_MODEL_ID=cross-encoder/ms-marco-MiniLM-L-6-v2`, `RERANKER_CANDIDATE_K=16`, `RERANKER_DEVICE=cpu`, `RERANKER_LOCAL_FILES_ONLY=true`.
- **Pipeline Position:** Runs **after** patient authorization, DB chunk revalidation, RRF fusion, and temporal selection (`AuthorizedRetrievalService.retrieve_patient_context`, lines 328–342). Falls back to pre-rerank RRF order with warning `"reranker_unavailable"` if loading/inference fails.
- **Why Disabled by Default:** Recorded benchmarks on dataset `v2` (`backend/eval/baselines/task19_top3_hybrid_rerank.md` vs `task18_top8_hybrid_bm25.md`) showed CPU cross-encoder reranking increased mean retrieval latency from `30.8 ms` to `165.8 ms`–`168.3 ms` while lowering `MRR` (`0.9537` → `0.8889`) and `Recall@3` (`0.9861` → `0.9583`) on exact clinical keyword/table queries.

### G. Parent-Child Retrieval (`ParentChildRetriever`)
- **File:** `backend/app/rag/context/parent_child.py`
- **Configuration:** `PARENT_CHILD_RETRIEVAL_ENABLED=false`, `CHILD_CHUNK_MAX_CHARS=420`, `CHILD_CHUNK_OVERLAP_CHARS=60`.
- **How It Works:** When enabled (with `retrieval_mode="hybrid"`), splits authorized parent `DocumentChunk` rows dynamically into ~420-char child spans (`split_parent_text_into_child_texts`, repeating table headers), scores children using BM25 + dense cosine similarity (`_CHILD_VEC_CACHE`), fuses child rankings via RRF, and rolls up to deduplicated parent `DocumentChunk` records (`PARENT_CHILD_RETRIEVER_VERSION = "parent-child-hybrid-rrf-v1"`).
- **Why Disabled by Default:** Evaluated on `v3` and `v4`: on `v4` it improved `Recall@8` (`0.9574` → `0.9787`) and `MRR` (`0.8358` → `0.8560`), while on `v3` it improved `Recall@8` (`0.9643` → `1.0000`) with a slight `MRR` dip (`0.9365` → `0.9087`) and `662 ms` max cold-cache latency (`task21_v4_temporal_parent_child.md`). Kept opt-in via configuration.

---

## 3. Techniques NOT Implemented (Verified Absent)

| Technique | Status | Notes |
|---|---|---|
| **Maximal Marginal Relevance (MMR)** | **Not Implemented** | No diversity-penalized vector reselection exists; deduplication occurs by `chunk_id` (and parent rollout in `ParentChildRetriever`). Classified as a future improvement. |
| **HyDE (Hypothetical Document Embeddings)** | **Not Implemented** | Generating hypothetical medical documents via LLM risks clinical hallucination leakage into retrieval; not used. |
| **LLM Contextual Compression** | **Not Implemented** | Context bounding uses deterministic character-budget truncation (`assemble_rag_context`) rather than secondary LLM summarization/compression. |
| **PostgreSQL `ILIKE` Chunk Search** | **Replaced** | Replaced by `SparseBM25Retriever` in `hybrid-bm25-rrf-v2`; `ILIKE` is used only in `PatientRepository` for MRN/name directory search. |
