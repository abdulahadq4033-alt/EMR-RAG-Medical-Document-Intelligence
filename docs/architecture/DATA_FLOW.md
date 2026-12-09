# Data Flow

## Upload
User → API authentication/authorization → input file checks → MinIO object write → PostgreSQL document/version/job record → Redis/Celery → extraction/OCR → page and chunk persistence → embedding → ChromaDB upsert → PostgreSQL status update.

## Query
User → API input guardrails → identity and patient authorization → structured PostgreSQL retrieval + scoped vector retrieval → PostgreSQL canonical chunk lookup and authorization recheck → reranking → evidence context → model gateway → output schema and citation verification → response and audit event.

## Consistency
No distributed transaction spans PostgreSQL, MinIO, Redis and ChromaDB. Use explicit state transitions, idempotent tasks, retries, reconciliation and rebuild operations.
