# Deployment Architecture

```mermaid
flowchart LR
  Browser --> Nginx
  Nginx --> Web[React static frontend]
  Nginx --> API[FastAPI]
  API --> PG[(PostgreSQL volume)]
  API --> Redis[(Redis)]
  API --> MinIO[(MinIO volume)]
  API --> Chroma[(Chroma volume)]
  Redis --> Worker[Celery worker]
  Worker --> PG
  Worker --> MinIO
  Worker --> Chroma
  API --> Model[Local model runtime]
  API --> Metrics[Prometheus / logs]
  Worker --> Metrics
```
