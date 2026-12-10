# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v4.0.0`
- **Run timestamp (UTC):** `2026-12-10T17:17:23.715234+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `hybrid-bm25-rrf-v2` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `2281.95 ms`

## Retrieval Evaluation

- **Cases passed:** 54 / 57
- **Recall@8:** 0.9574
- **Precision@8:** 0.2915
- **Hit Rate@8:** 0.9787
- **MRR:** 0.8358
- **nDCG@8:** 0.8562
- **Isolation leakage count:** 0
- **Clarification accuracy:** 1.0
- **Rewrite preservation rate:** 1.0
- **Retrieval latency (mean / p50 / p95 / max ms):** 39.9 / 40.6 / 70.32 / 74.7

## Failed Evaluation Cases

- **`EVAL-ABBR-001`** (`retrieval` / `abbreviation_misspelling` / `retrieval`): Incomplete retrieval recall@8=0.5 (1/2 expected chunks).
- **`EVAL-T20-TABLE-001`** (`retrieval` / `meds_labs_units` / `retrieval`): Incomplete retrieval recall@3=0.0 (0/1 expected chunks).
- **`EVAL-T20-MULTI-001`** (`retrieval` / `multi_evidence` / `retrieval`): Incomplete retrieval recall@5=0.5 (1/2 expected chunks).
