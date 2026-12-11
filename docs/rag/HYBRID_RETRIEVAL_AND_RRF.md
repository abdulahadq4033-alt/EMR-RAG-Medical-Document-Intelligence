# Hybrid Retrieval and Reciprocal Rank Fusion (RRF)

## 1. Why Hybrid Retrieval?

Clinical queries fail under single-mode retrieval for complementary reasons:
- **Dense-only retrieval** struggles with exact drug names, dosages (`500 mg`), lab abbreviations (`HbA1c`, `eGFR`), reference numbers, and document filenames/identifiers.
- **Sparse-only retrieval** struggles with synonyms and paraphrased clinical descriptions (`"high blood sugar"` vs `"fasting glucose"`).

`HybridRetriever` (`backend/app/rag/retrieval/hybrid.py`, `RETRIEVER_VERSION = "hybrid-bm25-rrf-v2"`) combines both signals inside strict tenant and patient boundaries.

---

## 2. Hybrid Retrieval Pipeline Diagram

```mermaid
flowchart TD
    Plan["QueryPlan (normalized_question, search_terms,\npreferred_document_types)"] --> Split{"RETRIEVAL_MODE\n(hybrid / dense_only / sparse_only)"}

    Split -->|"hybrid or sparse_only"| Sparse["SparseBM25Retriever\nLoad <=500 active patient chunks from PG"]
    Sparse --> Tok["tokenize_clinical_sparse()\n2x heading & doc title, 1.1x preferred_doc_type"]
    Tok --> BM25["BM25Scorer (k1=1.5, b=0.75)\nRanked Lexical Candidates"]

    Split -->|"hybrid or dense_only"| Embed["EmbeddingAdapterProtocol.embed_query()"]
    Embed --> Chroma["ChromaVectorIndex.query_patient_chunks()\nwhere $and: hospital_id, patient_id (+document_id)"]
    Chroma --> Reval["VectorIndexService.revalidate_candidates()\nVerify active Document + extracted/indexed Version in PG"]
    Reval --> VecRank["Ranked Vector Candidates"]

    BM25 --> RRF["Reciprocal Rank Fusion (k=60)\nKeyed by stable PostgreSQL chunk_id"]
    VecRank --> RRF
    RRF -->|"If QUERY_REWRITE_STRATEGY == dual_rrf"| Dual["Second-Stage RRF: merge_hybrid_results_rrf()\nFuses rewritten query + original query results"]
    Dual --> Out["Top-K RetrievedEvidenceChunk tuple"]
```

---

## 3. PostgreSQL Vector-Hit Revalidation (`VectorIndexService.revalidate_candidates`)

ChromaDB is never trusted as the authorization or lifecycle authority:
1. ChromaDB returns `VectorCandidate(chunk_id, distance, score, metadata)`.
2. `VectorIndexService.revalidate_candidates` (`backend/app/services/vector_index_service.py`) sets `app.current_hospital_id` in PostgreSQL and queries `DocumentChunk` joined to `DocumentVersion` and `Document` with:
   - `DocumentChunk.hospital_id == hospital_id`
   - `DocumentChunk.id.in_(candidate_ids)`
   - `Document.hospital_id == hospital_id`
   - `Document.patient_id == patient_id`
   - `Document.status == "active"`
   - `DocumentVersion.processing_status.in_(("extracted", "indexed"))`
3. Any candidate missing from PostgreSQL (deleted, archived, failed, or cross-tenant/cross-patient) is silently discarded, and **canonical chunk text** + `DocumentChunkPage` page links are loaded from PostgreSQL.

---

## 4. Reciprocal Rank Fusion (RRF)

Both single-query hybrid fusion (`HybridRetriever.retrieve`) and dual-query fusion (`merge_hybrid_results_rrf`) use standard RRF with `rrf_k = 60`:

$$\text{RRF}(d) = \sum_{r \in \text{ranks}(d)} \frac{1}{60 + \max(1, r)}$$

- **Why RRF?** Dense cosine scores (`[0, 1]`) and Okapi BM25 scores (unbounded positive floats) live on incompatible scales. RRF relies strictly on 1-based ranks, avoiding brittle score normalization.
- **Deterministic Tie-Breaking:** Sorted by `(item.rrf_score, -item.chunk_index)` descending (`reverse=True`).
- **Dual-Query RRF (`dual_rrf`):** In `AuthorizedRetrievalService`, when `QUERY_REWRITE_STRATEGY="dual_rrf"` and the rewritten query differs from the original query, retrieval runs for both `orig_plan` and `rewritten_plan` (`candidate_top_k = min(25, max(fetch_k, fetch_k * 2))`), and `merge_hybrid_results_rrf` fuses them while retaining the highest observed `vector_score` and `lexical_score` per `chunk_id`.

---

## 5. Graceful Vector Outage Degradation

If `EmbeddingAdapterProtocol.embed_query()` raises `EmbeddingError` or `VectorIndexService.query_and_revalidate()` raises `VectorIndexUnavailableError`, `HybridRetriever` catches the exception, appends `"vector_retrieval_unavailable"` to `HybridRetrievalResult.warnings`, and completes using `SparseBM25Retriever` results alone. `assemble_rag_context` automatically surfaces this limitation to the generation model and user response.

*(Historical note: An earlier iteration `hybrid-rrf-v1` used PostgreSQL `ILIKE` term matching; it was replaced in Task 18 by `SparseBM25Retriever` under `RETRIEVER_VERSION = "hybrid-bm25-rrf-v2"`.)*
