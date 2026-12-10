# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v3.0.0`
- **Run timestamp (UTC):** `2026-12-10T17:01:25.651646+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `parent-child-hybrid-rrf-v1` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `1652.5 ms`

## Retrieval Evaluation

- **Cases passed:** 52 / 52
- **Recall@8:** 1.0000
- **Precision@8:** 0.2863
- **Hit Rate@8:** 1.0000
- **MRR:** 0.9087
- **nDCG@8:** 0.9228
- **Isolation leakage count:** 0
- **Clarification accuracy:** 1.0
- **Rewrite preservation rate:** 1.0
- **Retrieval latency (mean / p50 / p95 / max ms):** 31.67 / 20.27 / 52.68 / 440.16

## Regression Comparison

- **Baseline:** `backend\eval\baselines\task20_v3_flat.json` (`synth-emr-eval-v3.0.0`)
- **Regression detected:** `True`

| Metric | Baseline | Current | Delta | Regressed |
|---|---:|---:|---:|---|
| `retrieval.mean_recall_at_k` | 0.9643 | 1.0000 | +0.0357 | False |
| `retrieval.mean_precision_at_k` | 0.2736 | 0.2863 | +0.0127 | False |
| `retrieval.mean_hit_rate_at_k` | 0.9762 | 1.0000 | +0.0238 | False |
| `retrieval.mean_mrr` | 0.9365 | 0.9087 | -0.0278 | True |
| `retrieval.mean_ndcg_at_k` | 0.9280 | 0.9228 | -0.0052 | False |
| `retrieval.isolation_leakage_count` | 0.0000 | 0.0000 | +0.0000 | False |

## Failed Evaluation Cases

None — all evaluated cases passed.
