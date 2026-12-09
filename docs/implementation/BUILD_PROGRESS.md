# Build Progress

> Update this file only after the implementation has been reviewed and verified. Documentation completion is not implementation completion.

## Current status
- Overall implementation: Not started
- Current phase: Phase 0 — design review
- Next task: Antigravity Task 01 — repository and environment audit

## Phase checklist
- [ ] Phase 0 — Requirements and architecture review
- [ ] Phase 1 — Backend foundation
- [ ] Phase 2 — PostgreSQL and migrations
- [ ] Phase 3 — Identity and tenant skeleton
- [ ] Phase 4 — Synthetic EMR records
- [ ] Phase 5 — Document upload and object storage
- [ ] Phase 6 — Extraction and OCR
- [ ] Phase 7 — Chunking and embeddings
- [ ] Phase 8 — ChromaDB indexing and rebuild
- [ ] Phase 9 — Authorized retrieval
- [ ] Phase 10 — Generation and guardrails
- [ ] Phase 11 — Frontend vertical slice
- [ ] Phase 12 — Hardening and observability

## Verified tests
- None yet.

## Approved decisions
- **PostgreSQL schema organization:** Single `public` schema with modular SQLAlchemy models.
- **Tenant-aware relational constraints:** Composite tenant-aware FKs `(hospital_id, id)` plus PostgreSQL RLS.
- **Document chunk-to-page representation:** `document_chunk_pages` junction table supporting multi-page chunks.
- **Authentication/session approach:** JWT bearer tokens with Argon2id password hashing.

## Known open decisions
- Exact model runtime and MedGemma compatibility.
- Embedding model and reranker selection.

## Next implementation task
Run Task 01 from `13_ANTIGRAVITY_TASK_PROMPTS.md`. Do not mark it complete until the audit has actually been run and reviewed.
