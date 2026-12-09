# System Architecture Diagram

```mermaid
flowchart TB
  User --> UI[React + Vite]
  UI --> Proxy[Nginx]
  Proxy --> API[FastAPI modular monolith]
  API --> Auth[Authentication / authorization]
  API --> PG[(PostgreSQL)]
  API --> S3[(MinIO)]
  API --> Q[(Redis / Celery)]
  Q --> Worker[Processing workers]
  Worker --> PDF[PDF extraction / OCR]
  PDF --> PG
  Worker --> Embed[Embedding adapter]
  Embed --> VDB[(ChromaDB)]
  API --> RAG[RAG orchestrator]
  RAG --> PG
  RAG --> VDB
  RAG --> Guard[Guardrail pipeline]
  RAG --> Gateway[Model gateway]
  Gateway --> LLM[Local generation model]
```
