# Architecture Decisions

## ADR-001: Modular monolith initially
**Decision:** One FastAPI codebase with domain modules and separate worker process.
**Reason:** Lower operational complexity and easier local development.
**Revisit when:** Independent scaling, deployment ownership or reliability isolation is demonstrated as necessary.

## ADR-002: One PostgreSQL database
**Decision:** One database, `emr_intelligence`, with six logical domains.
**Reason:** Cross-domain transactions and foreign keys are straightforward.
**Initial schema:** Prefer one schema until namespace-level isolation provides concrete value.

## ADR-003: PostgreSQL is source of truth
Canonical records, document provenance and chunk text live in PostgreSQL. ChromaDB can be rebuilt.

## ADR-004: MinIO for file bytes
Original documents remain outside relational rows; PostgreSQL stores metadata and object keys.

## ADR-005: Asynchronous document processing
OCR and embedding are background tasks to prevent request timeouts.

## ADR-006: Replaceable AI providers
Generation, embedding and reranking are separate interfaces. No model is assumed clinically reliable.

## ADR-007: Security before retrieval
Authorization is deterministic and occurs before evidence is assembled for the model.
