# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v2.0.0`
- **Run timestamp (UTC):** `2026-12-10T16:51:11.998905+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `hybrid-bm25-rrf-v2` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `7747.42 ms`

## Retrieval Evaluation

- **Cases passed:** 43 / 46
- **Recall@3:** 0.9583
- **Precision@3:** 0.5417
- **Hit Rate@3:** 1.0000
- **MRR:** 0.8889
- **nDCG@3:** 0.8955
- **Isolation leakage count:** 0
- **Clarification accuracy:** 1.0
- **Rewrite preservation rate:** 1.0
- **Retrieval latency (mean / p50 / p95 / max ms):** 168.28 / 195.9 / 278.41 / 431.64

## Failed Evaluation Cases

- **`EVAL-MULTI-003`** (`retrieval` / `multi_evidence` / `retrieval`): Incomplete retrieval recall@3=0.5 (1/2 expected chunks).
- **`EVAL-MED-001`** (`retrieval` / `meds_labs_units` / `retrieval`): Incomplete retrieval recall@3=0.5 (1/2 expected chunks).
- **`EVAL-ABBR-001`** (`retrieval` / `abbreviation_misspelling` / `retrieval`): Incomplete retrieval recall@3=0.5 (1/2 expected chunks).
