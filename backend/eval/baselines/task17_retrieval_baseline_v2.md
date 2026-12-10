# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v2.0.0`
- **Run timestamp (UTC):** `2026-12-10T16:37:59.761549+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `hybrid-rrf-v1` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `1521.74 ms`

## Retrieval Evaluation

- **Cases passed:** 46 / 46
- **Recall@8:** 1.0000
- **Precision@8:** 0.3090
- **Hit Rate@8:** 1.0000
- **MRR:** 0.9375
- **nDCG@8:** 0.9384
- **Isolation leakage count:** 0
- **Clarification accuracy:** 1.0
- **Rewrite preservation rate:** 1.0
- **Retrieval latency (mean / p50 / p95 / max ms):** 32.96 / 28.53 / 64.4 / 70.73

## Failed Evaluation Cases

None — all evaluated cases passed.
