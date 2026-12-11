# Testing and Automated RAG Evaluation

## 1. Automated Test Suite Summary

| Suite | Location | Count | Execution Scope & Notes |
|---|---|---:|---|
| **Backend Unit Tests** | `backend/tests/unit/` | **77** | Config, logging/redaction, security, models, PDF extraction/OCR, chunking/embeddings, Chroma indexing, query rewriting, BM25/hybrid, parent-child, temporal/contradiction RAG, reranking, model gateway, evaluation metrics & runner. |
| **Backend API Tests** | `backend/tests/api/` | **24** | Auth & SOAP API, document pages/chunks, health & `/metrics`, retrieval API, queries API (uses FastAPI `TestClient` with isolated/in-memory dependencies). |
| **Backend Security Tests** | `backend/tests/security/` | **11** | Citation verification, output guardrails, login rate limiting, secret/PHI redaction, security headers, worker failure observability. |
| **Backend Integration Tests** | `backend/tests/integration/` | **15** | Live PostgreSQL `FORCE RLS`, Alembic migrations, idempotent seeding, MinIO upload/isolation, extraction worker, Chroma rebuild, `pg_dump`/`pg_restore`. **Requires running Docker containers (`postgres`, `minio`, `redis`).** |
| **Frontend Vitest Suite** | `frontend/src/test/` | **4** (2 files) | Protected routing & login (`login-and-routing.test.tsx`), SOAP finalization + vitals & RAG citation rendering (`soap-and-rag.test.tsx`). |

### Running Tests

**Backend Unit + API + Security (no Docker required):**
```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/unit backend/tests/api backend/tests/security -v
```
*(Verified in current workspace: **112 passed**.)*

**Backend Integration Tests (requires Docker `postgres`, `minio`, `redis` + `alembic upgrade head`):**
```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/integration -v
```

**Frontend Vitest Suite:**
```powershell
cd frontend
pnpm test
```
*(Verified in current workspace: **2 test files, 4 passed**.)*

---

## 2. Automated RAG Evaluation Framework (`backend/app/ai/evaluation/`)

Unlike early planning drafts, an automated, local-first RAG evaluation framework **is implemented** in `backend/app/ai/evaluation/` with synthetic versioned datasets under `backend/eval/datasets/`:

- `v1`: 8 documents, 30 cases
- `v2`: 8 documents, 46 cases (adds conversational follow-ups, abbreviations/misspellings, ambiguous clarification, rewrite preservation)
- `v3`: 11 documents, 52 cases (adds parent-child and multi-row clinical table cases)
- `v4`: 17 documents, 57 cases (adds temporal trends, point-in-time queries, and clinical contradiction cases)

### Implemented Capabilities
- **Isolated Workspace (`corpus_loader.py`):** Loads synthetic corpus into `EvalMemorySession` + `chromadb.EphemeralClient()` without touching live Postgres/MinIO.
- **Deterministic Retrieval Metrics (`metrics_retrieval.py`):** `Recall@K`, `Precision@K`, `Hit Rate@K`, `MRR`, `nDCG@K`, `isolation_leakage_count`, `clarification_accuracy`, and `rewrite_preservation_rate`.
- **Deterministic Medical & Citation Checks (`metrics_medical.py`):** Exact clinical fact recall, unit canonicalization/accuracy, negation preservation, cross-patient identity leak checks, unsupported numeric detection, citation precision/recall/page accuracy, abstention accuracy, and contradiction disclosure checks.
- **Separated Stages (`runner.py`):** `--stage retrieval | generation | e2e | all` plus optional advisory `--with-llm-judge` (`llm_judge.py`) and `--baseline <path> --fail-on-regression` (`reporter.py`).

### Running the Evaluation CLI
```powershell
cd backend
..\.venv\Scripts\python.exe -m app.ai.evaluation.cli --dataset v4 --stage retrieval --embedder sentence_transformer
```
Use `--embedder hash` for zero-download deterministic runs, `--rerank` for cross-encoder reranking, or `--parent-child` for parent-child retrieval.

---

## 3. Recorded Retrieval Baselines (`backend/eval/baselines/`)

All 21 baseline/report artifacts in `backend/eval/baselines/` and `backend/eval/reports/` evaluate `stage=retrieval` using `sentence-transformers/all-MiniLM-L6-v2` (`dim=384`):

| Baseline File | Dataset | Retriever Config | Cases Passed | Recall@K | MRR | nDCG@K | Leakage |
|---|---|---|---:|---:|---:|---:|---:|
| `retrieval_baseline_v1.md` | `v1` (30) | `hybrid-rrf-v1` (k=8) | 30/30 | 1.0000 | 0.9457 | 0.9399 | 0 |
| `task17_retrieval_baseline_v2.md` | `v2` (46) | `hybrid-rrf-v1` + `dual_rrf` (k=8) | 46/46 | 1.0000 | 0.9375 | 0.9384 | 0 |
| `task18_top3_hybrid_bm25.md` | `v2` (46) | `hybrid-bm25-rrf-v2` (k=3) | 45/46 | 0.9861 | 0.9537 | 0.9479 | 0 |
| `task18_top8_hybrid_bm25.md` | `v2` (46) | `hybrid-bm25-rrf-v2` (k=8) | 46/46 | 1.0000 | 0.9537 | 0.9552 | 0 |
| `task19_top3_hybrid_rerank.md` | `v2` (46) | `hybrid-bm25-rrf-v2` + CrossEncoder (k=3) | 43/46 | 0.9583 | 0.8889 | 0.8955 | 0 |
| `task19_top8_hybrid_rerank.md` | `v2` (46) | `hybrid-bm25-rrf-v2` + CrossEncoder (k=8) | 46/46 | 1.0000 | 0.8889 | 0.9175 | 0 |
| `task20_v3_flat.md` | `v3` (52) | `hybrid-bm25-rrf-v2` (flat) | 50/52 | 0.9643 | 0.9365 | 0.9280 | 0 |
| `task20_v3_parent_child.md` | `v3` (52) | `parent-child-hybrid-rrf-v1` | 52/52 | 1.0000 | 0.9087 | 0.9228 | 0 |
| `task21_v4_temporal_hybrid.md` | `v4` (57) | `hybrid-bm25-rrf-v2` + temporal | 54/57 | 0.9574 | 0.8358 | 0.8562 | 0 |
| `task21_v4_temporal_parent_child.md` | `v4` (57) | `parent-child-hybrid-rrf-v1` + temporal | 55/57 | 0.9787 | 0.8560 | 0.8769 | 0 |

> **Important Scope Note:** While `generation` and `e2e` evaluation stages (and `--with-llm-judge`) are implemented in `runner.py` and unit-tested with mock gateways (`test_rag_evaluation_runner.py`), **no live Ollama generation or end-to-end evaluation baselines are currently recorded in `backend/eval/baselines/`**.
