# 11 — Deployment and Infrastructure

## 1. Local-first topology

Use Docker Compose for infrastructure dependencies where practical. On Windows, Docker Desktop with WSL2 is a common development option. Local model inference may run natively or in a dedicated container depending on runtime/GPU compatibility.

```mermaid
flowchart LR
  Browser --> Nginx
  Nginx --> Frontend
  Nginx --> API[FastAPI]
  API --> PG[(PostgreSQL)]
  API --> Redis[(Redis)]
  API --> MinIO[(MinIO)]
  API --> Chroma[(ChromaDB)]
  Redis --> Worker[Celery worker]
  Worker --> MinIO
  Worker --> PG
  Worker --> Chroma
  API --> Model[Local model runtime]
```

## 2. Services

| Service | Purpose | Persistence |
|---|---|---|
| frontend | React static app/dev server | Build artifact |
| api | FastAPI | Stateless |
| worker | Celery tasks | Stateless; task state in DB/Redis |
| postgres | Authoritative records | Named volume + backups |
| redis | Broker/cache | Ephemeral or configured persistence |
| minio | Uploaded objects | Named volume + backups |
| chroma | Vector index | Named volume; rebuildable |
| nginx | Reverse proxy | Config |
| prometheus/grafana | Monitoring, later phase | Optional volumes |

## 3. Configuration

Use environment variables and typed settings. Maintain `.env.example` with placeholders. Never commit real secrets. Suggested variable groups:
- application environment and log level,
- database URL,
- Redis URL,
- MinIO endpoint/access/secret/bucket,
- Chroma endpoint/persist path,
- model provider/base URL/model ID,
- embedding model ID/revision,
- upload limits,
- worker concurrency and retry limits.

Do not publish internal database, Redis, MinIO or Chroma ports to public interfaces. Expose only the reverse proxy/API needed for local development.

## 4. Health checks

Separate liveness from readiness:
- liveness: process responds;
- readiness: required dependencies are reachable and migrations are compatible.

A model runtime outage should not necessarily make patient CRUD unready, but RAG readiness should report model capability separately.

## 5. Volumes and backup

Persist PostgreSQL data, MinIO objects and any required Chroma data. Back up PostgreSQL and MinIO. Document restore steps and test them. Chroma can be rebuilt from canonical chunks, but record collection/model versions for deterministic rebuilds. See [BACKUP_AND_RECOVERY.md](operations/BACKUP_AND_RECOVERY.md) for verified backup, restore, and ChromaDB rebuild procedures.

## 6. Resource constraints

The target machine has 16 GB RAM and 4 GB VRAM. Do not run every service and a large model at maximum concurrency. Start with low worker concurrency, small batches, bounded PDF page count and conservative model context. Monitor RAM, VRAM and disk. Use CPU fallback only after measuring latency. Do not assume MedGemma 2 E4B will fit or run acceptably until a specific runtime, quantization and model artifact are tested.

## 7. Observability

Add structured logs with request/job correlation IDs. Metrics should include queue depth, task duration/failure, API latency, database pool saturation, OCR time, embedding time, retrieval latency and model latency. Avoid logging raw document text, prompts containing patient data, tokens or secrets.

## 8. Deployment stages

1. Developer local environment.
2. Repeatable Docker Compose environment.
3. Staging-like synthetic environment with backups and monitoring.
4. Production deployment only after security, privacy, legal, operational and clinical-safety review. This documentation does not establish compliance.
