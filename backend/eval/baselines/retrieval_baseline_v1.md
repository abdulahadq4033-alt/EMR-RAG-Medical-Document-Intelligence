# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v1.0.0`
- **Run timestamp (UTC):** `2026-12-10T15:48:30.286203+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `hybrid-rrf-v1` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `824.38 ms`

## Retrieval Evaluation

- **Cases passed:** 30 / 30
- **Recall@8:** 1.0000
- **Precision@8:** 0.3315
- **Hit Rate@8:** 1.0000
- **MRR:** 0.9457
- **nDCG@8:** 0.9399
- **Isolation leakage count:** 0
- **Retrieval latency (mean / p50 / p95 / max ms):** 27.38 / 27.52 / 45.16 / 46.6

## Failed Evaluation Cases

None — all evaluated cases passed.
