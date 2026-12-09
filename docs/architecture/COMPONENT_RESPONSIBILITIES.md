# Component Responsibilities

| Component | Owns | Interfaces |
|---|---|---|
| Frontend | User interaction and display state | REST API |
| API | Authentication context, validation and orchestration | Domain services |
| Domain services | Business rules | Repositories and other service interfaces |
| Repositories | Persistence operations | SQLAlchemy |
| Processing workers | File extraction and indexing jobs | MinIO, PostgreSQL, ChromaDB |
| RAG orchestrator | Query/retrieval/generation sequence | DB, vector store, model gateway |
| Guardrails | Deterministic policy and validation | API, processing and RAG boundaries |
| Model gateway | Provider/runtime abstraction | Local inference runtime |

Keep business logic out of route handlers. Keep authorization checks close to resource loading and retrieval. Avoid circular imports between domain modules.
