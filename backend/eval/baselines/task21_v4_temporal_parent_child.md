# EMR-RAG Automated Evaluation Report

- **Dataset version:** `synth-emr-eval-v4.0.0`
- **Run timestamp (UTC):** `2026-12-10T17:17:59.048861+00:00`
- **Stage:** `retrieval`
- **Retriever / Chunker:** `parent-child-hybrid-rrf-v1` / `v1`
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`)
- **Generation model:** `retrieval-only` (provider=`none`)
- **Total wall time:** `2288.93 ms`

## Retrieval Evaluation

- **Cases passed:** 55 / 57
- **Recall@8:** 0.9787
- **Precision@8:** 0.2986
- **Hit Rate@8:** 1.0000
- **MRR:** 0.8560
- **nDCG@8:** 0.8769
- **Isolation leakage count:** 0
- **Clarification accuracy:** 1.0
- **Rewrite preservation rate:** 1.0
- **Retrieval latency (mean / p50 / p95 / max ms):** 40.03 / 25.87 / 60.86 / 662.39

## Regression Comparison

- **Baseline:** `backend\eval\baselines\task21_v4_temporal_hybrid.json` (`synth-emr-eval-v4.0.0`)
- **Regression detected:** `False`

| Metric | Baseline | Current | Delta | Regressed |
|---|---:|---:|---:|---|
| `retrieval.mean_recall_at_k` | 0.9574 | 0.9787 | +0.0213 | False |
| `retrieval.mean_precision_at_k` | 0.2915 | 0.2986 | +0.0071 | False |
| `retrieval.mean_hit_rate_at_k` | 0.9787 | 1.0000 | +0.0213 | False |
| `retrieval.mean_mrr` | 0.8358 | 0.8560 | +0.0202 | False |
| `retrieval.mean_ndcg_at_k` | 0.8562 | 0.8769 | +0.0207 | False |
| `retrieval.isolation_leakage_count` | 0.0000 | 0.0000 | +0.0000 | False |

## Failed Evaluation Cases

- **`EVAL-ABBR-001`** (`retrieval` / `abbreviation_misspelling` / `retrieval`): Incomplete retrieval recall@8=0.5 (1/2 expected chunks).
- **`EVAL-T20-MULTI-001`** (`retrieval` / `multi_evidence` / `retrieval`): Incomplete retrieval recall@5=0.5 (1/2 expected chunks).
