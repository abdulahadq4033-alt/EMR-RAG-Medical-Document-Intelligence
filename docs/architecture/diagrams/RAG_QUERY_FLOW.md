# RAG Query Flow

```mermaid
flowchart TD
  A[Question] --> B[Input validation]
  B --> C[Authenticate and authorize]
  C --> D[Resolve patient scope]
  D --> E[Structured PostgreSQL retrieval]
  D --> F[Scoped vector retrieval]
  F --> G[Fetch canonical chunks from PostgreSQL]
  E --> H[Evidence merge]
  G --> H
  H --> I[Authorization and provenance recheck]
  I --> J[Rerank and assemble context]
  J --> K[Model gateway]
  K --> L[Output schema validation]
  L --> M[Citation and evidence checks]
  M --> N[Answer or abstain]
```
