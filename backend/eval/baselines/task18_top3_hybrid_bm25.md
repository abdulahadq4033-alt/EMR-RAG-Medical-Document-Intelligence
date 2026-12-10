# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v2.0.0`
- **Run timestamp (UTC):** `2026-12-10T16:44:33.872840+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `hybrid-bm25-rrf-v2` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `1527.68 ms`

## Retrieval Evaluation

- **Cases passed:** 45 / 46
- **Recall@3:** 0.9861
- **Precision@3:** 0.5602
- **Hit Rate@3:** 1.0000
- **MRR:** 0.9537
- **nDCG@3:** 0.9479
- **Isolation leakage count:** 0
- **Clarification accuracy:** 1.0
- **Rewrite preservation rate:** 1.0
- **Retrieval latency (mean / p50 / p95 / max ms):** 33.11 / 29.45 / 53.55 / 136.41

## Failed Evaluation Cases

- **`EVAL-ABBR-001`** (`retrieval` / `abbreviation_misspelling` / `retrieval`): Incomplete retrieval recall@3=0.5 (1/2 expected chunks).
