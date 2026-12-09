# Build Progress

> Update this file only after the implementation has been reviewed and verified. Documentation completion is not implementation completion.

## Current status
- Overall implementation: In progress (Tasks 01–13 implemented; Tasks 14–15 remaining)
- Current phase: Phase 10 — Generation and guardrails (Tasks 12–13 complete; awaiting live Docker integration run)
- Next task: Task 14 — Frontend vertical slice

## Phase checklist
- [x] Phase 0 — Requirements and architecture review (Task 01)
- [x] Phase 1 — Backend foundation (Task 02)
- [x] Phase 2 — PostgreSQL and migrations (Task 03)
- [x] Phase 3 — Identity and tenant skeleton (Task 04)
- [x] Phase 4 — Synthetic EMR records (Tasks 05–06)
- [x] Phase 5 — Document upload and object storage (Task 07)
- [x] Phase 6 — Extraction and OCR (Task 08)
- [x] Phase 7 — Chunking and embeddings (Task 09)
- [x] Phase 8 — ChromaDB indexing and rebuild (Task 10)
- [x] Phase 9 — Authorized retrieval (Task 11)
- [x] Phase 10 — Generation and guardrails (Tasks 12–13)
- [ ] Phase 11 — Frontend vertical slice (Task 14)
- [ ] Phase 12 — Hardening and observability (Task 15)

## Verified tests
- Unit tests (`backend/tests/unit`): 45 passed (`test_config_and_logging.py`, `test_tenant_models.py`, `test_seed_data.py`, `test_clinical_models_and_security.py`, `test_document_validation_and_models.py`, `test_extraction_and_ocr.py`, `test_chunking_and_embeddings.py`, `test_chroma_indexing_and_rebuild.py`, `test_authorized_retrieval.py`, `test_model_gateway_and_generation.py`).
- API tests (`backend/tests/api`): 14 passed (`test_health.py`, `test_document_pages_api.py`, `test_document_chunks_api.py`, `test_retrieval_api.py`, `test_queries_api.py`).
- Security tests (`backend/tests/security`): 3 passed (`test_citation_and_output_guardrails.py`).
- Integration tests (`backend/tests/integration`): Not run in the current session because Docker Desktop (PostgreSQL/MinIO/Redis) was not running; run `alembic upgrade head` and `pytest backend/tests/integration -v` once containers are started.
- Local Tesseract binary check: `check_tesseract_availability()` returned `available=False` (Tesseract executable not installed on local PATH/`TESSERACT_CMD`).

## Approved decisions
- **PostgreSQL schema organization:** Single `public` schema with modular SQLAlchemy models.
- **Tenant-aware relational constraints:** Composite tenant-aware FKs `(hospital_id, id)` plus PostgreSQL RLS.
- **Document chunk-to-page representation:** `document_chunk_pages` junction table supporting multi-page chunks.
- **Authentication/session approach:** JWT bearer tokens with Argon2id password hashing.

## Known open decisions
- Exact model runtime and MedGemma compatibility.
- Embedding model and reranker selection.
- Local Tesseract OCR installation path (`TESSERACT_CMD`) for scanned-page OCR testing against real binaries.

## Next implementation task
Run Task 14 (Frontend vertical slice) from `docs/13_ANTIGRAVITY_TASK_PROMPTS.md`.
