# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v3.0.0`
- **Run timestamp (UTC):** `2026-12-10T17:00:55.722510+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `hybrid-bm25-rrf-v2` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `1571.21 ms`

## Retrieval Evaluation

- **Cases passed:** 50 / 52
- **Recall@8:** 0.9643
- **Precision@8:** 0.2736
- **Hit Rate@8:** 0.9762
- **MRR:** 0.9365
- **nDCG@8:** 0.9280
- **Isolation leakage count:** 0
- **Clarification accuracy:** 1.0
- **Rewrite preservation rate:** 1.0
- **Retrieval latency (mean / p50 / p95 / max ms):** 30.1 / 28.51 / 52.33 / 69.0

## Failed Evaluation Cases

- **`EVAL-T20-TABLE-001`** (`retrieval` / `meds_labs_units` / `retrieval`): Incomplete retrieval recall@3=0.0 (0/1 expected chunks).
- **`EVAL-T20-MULTI-001`** (`retrieval` / `multi_evidence` / `retrieval`): Incomplete retrieval recall@5=0.5 (1/2 expected chunks).
