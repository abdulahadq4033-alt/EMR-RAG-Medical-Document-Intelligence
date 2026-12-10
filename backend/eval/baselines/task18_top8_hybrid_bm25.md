# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v2.0.0`
- **Run timestamp (UTC):** `2026-12-10T16:44:52.685356+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `hybrid-bm25-rrf-v2` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `1422.55 ms`

## Retrieval Evaluation

- **Cases passed:** 46 / 46
- **Recall@8:** 1.0000
- **Precision@8:** 0.3090
- **Hit Rate@8:** 1.0000
- **MRR:** 0.9537
- **nDCG@8:** 0.9552
- **Isolation leakage count:** 0
- **Clarification accuracy:** 1.0
- **Rewrite preservation rate:** 1.0
- **Retrieval latency (mean / p50 / p95 / max ms):** 30.81 / 27.05 / 55.27 / 63.49

## Failed Evaluation Cases

None — all evaluated cases passed.
