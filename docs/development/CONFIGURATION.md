# Configuration Reference

All backend settings are loaded via Pydantic `BaseSettings` (`backend/app/core/config.py`) from the root `.env` file (`case_sensitive=True`). Where `.env.example` specifies a different value from the Python code default, both are noted below.

---

## 1. Application, Security & Observability

| Variable | `config.py` Default | `.env.example` | Notes |
|---|---|---|---|
| `APP_NAME` | `"EMR-RAG Medical Document Intelligence"` | — | Service name in OpenAPI & `/health/live` |
| `APP_VERSION` | `"0.1.0"` | — | API version |
| `APP_ENV` | `"development"` | `development` | When `"test"`, `CHANGE_ME*` JWT check is relaxed |
| `API_V1_PREFIX` | `"/api/v1"` | — | Base URL prefix for all routes |
| `LOG_LEVEL` | `"INFO"` | `INFO` | Allowed: `CRITICAL`, `ERROR`, `WARNING`, `INFO`, `DEBUG` |
| `CORS_ORIGINS` | `["http://127.0.0.1:5173", "http://localhost:5173"]` | — | Wildcard `"*"` is rejected |
| `JWT_SECRET_KEY` | `None` | `CHANGE_ME_...` | Required (`>=32` bytes) for login/auth |
| `JWT_EXPIRE_MINUTES` | `60` | `60` | Range `1..1440` |
| `LOGIN_RATE_LIMIT_MAX_ATTEMPTS` | `10` | — | Per IP+email window (`1..1000`) |
| `LOGIN_RATE_LIMIT_WINDOW_SECONDS` | `60` | — | Sliding window in seconds (`1..3600`) |
| `HEALTH_CHECK_TIMEOUT_SECONDS` | `2.0` | — | Range `0.2..15.0` |

---

## 2. PostgreSQL & Connection Pool

| Variable | `config.py` Default | `.env.example` | Notes |
|---|---|---|---|
| `POSTGRES_HOST` | `"127.0.0.1"` | `127.0.0.1` | — |
| `POSTGRES_PORT` | `5432` | `5432` | — |
| `POSTGRES_DB` | `"emr_intelligence"` | `emr_intelligence` | Single PostgreSQL DB |
| `POSTGRES_USER` | `"emr_admin"` | `emr_admin` | Schema owner for Alembic & seed |
| `POSTGRES_PASSWORD` | `None` | `CHANGE_ME_...` | Required for `alembic_database_url` |
| `EMR_APP_USER` | `"emr_app"` | `emr_app` | Non-superuser `NOBYPASSRLS` runtime role |
| `EMR_APP_PASSWORD` | `None` | `CHANGE_ME_...` | Required for `sqlalchemy_database_url` |
| `DATABASE_URL` | `None` | commented out | Optional explicit runtime URL override |
| `ALEMBIC_DATABASE_URL` | `None` | commented out | Optional explicit migration URL override |
| `DB_POOL_SIZE` | `5` | `5` | SQLAlchemy pool size |
| `DB_MAX_OVERFLOW` | `10` | `10` | SQLAlchemy overflow |
| `DB_POOL_TIMEOUT` | `30` | `30` | Pool wait timeout (s) |
| `DB_POOL_RECYCLE` | `1800` | `1800` | Connection recycle (s) |
| `DB_POOL_PRE_PING` | `True` | `true` | Pre-ping stale connections |
| `DB_ECHO` | `False` | `false` | SQLAlchemy SQL echo |

---

## 3. MinIO, Upload Limits, Redis & Celery

| Variable | `config.py` Default | `.env.example` | Notes |
|---|---|---|---|
| `MINIO_ENDPOINT` | `"127.0.0.1:9000"` | `127.0.0.1:9000` | Compose also uses `MINIO_API_PORT` (`9000`) & `MINIO_CONSOLE_PORT` (`9001`) |
| `MINIO_ROOT_USER` | `"emr_minio_admin"` | `emr_minio_admin` | MinIO access key |
| `MINIO_ROOT_PASSWORD` | `None` | `CHANGE_ME_...` | Required by `MinioObjectStorage` |
| `MINIO_BUCKET` | `"emr-documents"` | `emr-documents` | Private bucket |
| `MINIO_SECURE` | `False` | `false` | TLS toggle |
| `MAX_UPLOAD_SIZE_BYTES` | `10485760` | `10485760` | 10 MiB max PDF upload |
| `MAX_PDF_PAGES` | `50` | `50` | Range `1..500` |
| `CELERY_BROKER_URL` | `"redis://127.0.0.1:6379/0"` | `redis://127.0.0.1:6379/0` | Compose uses `REDIS_PORT=6379` |
| `CELERY_RESULT_BACKEND` | `"redis://127.0.0.1:6379/1"` | `redis://127.0.0.1:6379/1` | Transient Celery results |

---

## 4. Extraction, OCR, Chunking, Embeddings & ChromaDB

| Variable | `config.py` Default | `.env.example` | Notes |
|---|---|---|---|
| `PIPELINE_VERSION` | `"v1"` | `v1` | Recorded on `document_pages` |
| `OCR_MIN_CHAR_THRESHOLD` | `40` | `40` | Page native char threshold triggering OCR |
| `OCR_DPI` | `200` | `200` | Range `72..400` |
| `OCR_LANGUAGE` | `"eng"` | `eng` | Tesseract language pack |
| `TESSERACT_CMD` | `None` | commented out | Explicit path to `tesseract` binary |
| `CHUNKER_VERSION` | `"v1"` | `v1` | Recorded on `document_chunks` |
| `CHUNK_MAX_CHARS` | `1200` | `1200` | Range `200..8000` |
| `CHUNK_OVERLAP_CHARS` | `150` | `150` | Must be `< CHUNK_MAX_CHARS` |
| `CHUNK_PRESERVE_PAGE_BOUNDARIES` | `True` | `true` | Flush buffer at page boundaries |
| `EMBEDDING_MODEL_ID` | `"BAAI/bge-small-en-v1.5"` | `sentence-transformers/all-MiniLM-L6-v2` | `.env.example` selects `all-MiniLM-L6-v2` |
| `EMBEDDING_MODEL_REVISION` | `"main"` | `main` | Model revision |
| `EMBEDDING_DIMENSION` | `384` | `384` | Verified on every embed & vector query |
| `EMBEDDING_PREPROCESSING_VERSION` | `"v1"` | `v1` | Whitespace normalization |
| `EMBEDDING_BATCH_SIZE` | `32` | `32` | Range `1..256` |
| `EMBEDDING_LOCAL_FILES_ONLY` | `True` | `true` | Disables implicit HuggingFace downloads |
| `CHROMA_MODE` | `"persistent"` | `persistent` | `persistent` \| `http` \| `ephemeral` |
| `CHROMA_PERSIST_DIR` | `<PROJECT_ROOT>/data/chroma` | `./data/chroma` | Local persistent directory |
| `CHROMA_HOST` | `"127.0.0.1"` | `127.0.0.1` | Used when `CHROMA_MODE=http` |
| `CHROMA_PORT` | `8000` | `8010` | `.env.example` uses `8010` to avoid FastAPI `:8000` collision |
| `CHROMA_COLLECTION_PREFIX` | `"emr_chunks"` | `emr_chunks` | Prefixed to sanitized model+dim collection name |

---

## 5. LLM Gateway & Advanced RAG Flags

| Variable | `config.py` Default | `.env.example` | Notes |
|---|---|---|---|
| `LLM_PROVIDER` | `"ollama"` | `ollama` | `ollama` \| `openai_compatible` |
| `LLM_BASE_URL` | `"http://127.0.0.1:11434"` | `http://127.0.0.1:11434` | Local runtime URL |
| `LLM_API_KEY` | `None` | commented out | Optional Bearer token for OpenAI-compatible servers |
| `LLM_MODEL_ID` | `"medgemma-2-e4b-unverified"` | `medgemma2:e4b-q4_K_M` | Configured generation model |
| `LLM_MODEL_REVISION` | `"unverified"` | `e4b-q4_K_M` | Recorded in `ai_responses` |
| `LLM_MODEL_VERIFIED` | `False` | `false` | Adds `verification_note` until explicitly verified |
| `LLM_RUNTIME` | `"ollama"` | `ollama` | Runtime label |
| `LLM_TIMEOUT_SECONDS` | `30.0` | `120.0` | Range `1.0..300.0` |
| `LLM_MAX_TOKENS` | `1024` | `1024` | Range `64..8192` |
| `LLM_MAX_CONTEXT_CHARS` | `8000` | `4500` | Range `500..64000` |
| `LLM_TEMPERATURE` | `0.0` | `0.0` | Deterministic sampling |
| `LLM_NUM_GPU` | `None` | commented (`10`) | Optional Ollama GPU layer offload cap (`0` = CPU-only) |
| `LLM_NUM_CTX` | `4096` | `4096` | Ollama context window |
| `LLM_KEEP_ALIVE` | `"10m"` | `10m` | Ollama model residency |
| `PROMPT_VERSION` | `"grounded-emr-v1"` | `grounded-emr-v1` | Recorded in `ai_responses` |
| `QUERY_REWRITE_ENABLED` | `True` | — | Enables `rewrite_medical_query` |
| `QUERY_REWRITE_STRATEGY` | `"dual_rrf"` | — | `original_only` \| `rewritten_only` \| `dual_rrf` |
| `QUERY_REWRITE_USE_LLM` | `False` | — | Enables optional LLM-assisted query rewrite |
| `RETRIEVAL_MODE` | `"hybrid"` | — | `hybrid` \| `dense_only` \| `sparse_only` |
| `RERANKER_ENABLED` | `False` | — | Enables `CrossEncoderReranker` |
| `RERANKER_MODEL_ID` | `"cross-encoder/ms-marco-MiniLM-L-6-v2"` | — | CPU cross-encoder |
| `RERANKER_CANDIDATE_K` | `16` | — | Range `1..50` |
| `RERANKER_DEVICE` | `"cpu"` | — | CPU-isolated |
| `PARENT_CHILD_RETRIEVAL_ENABLED` | `False` | — | Enables `ParentChildRetriever` |
| `CHILD_CHUNK_MAX_CHARS` | `420` | — | Range `150..1200` |
| `CHILD_CHUNK_OVERLAP_CHARS` | `60` | — | Range `0..400` |
| `TEMPORAL_RETRIEVAL_ENABLED` | `True` | — | Temporal intent annotation & ordering |
| `CONTRADICTION_DETECTION_ENABLED` | `True` | — | Clinical conflict detection |
| `TEMPORAL_PRECEDENCE_MODE` | `"neutral_preserve_both"` | — | `neutral_preserve_both` \| `structured_over_unstructured` \| `newer_report_advisory` |

---

## 6. Frontend Environment Variables (`frontend/vite.config.ts`, `api-client.ts`)

- `VITE_API_BASE_URL`: optional override for API root (defaults to `"/api/v1"`).
- `VITE_PROXY_TARGET`: Vite dev server proxy target for `/api` (defaults to `"http://127.0.0.1:8000"`).
