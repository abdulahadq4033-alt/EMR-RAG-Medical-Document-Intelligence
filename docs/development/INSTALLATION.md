# Installation & Local Development Guide

This guide covers setting up **EMR-RAG-Medical-Document-Intelligence** locally on Windows (PowerShell) or Linux/macOS.

---

## 1. Prerequisites

- **Python 3.12+**
- **Node.js 20+** and **pnpm** (the frontend uses `frontend/pnpm-lock.yaml`)
- **Docker Desktop** (with `docker compose`) for PostgreSQL 17, MinIO, Redis 7, and optional ChromaDB HTTP server
- **Tesseract OCR** binary (optional for native-text PDFs; required for scanned-page OCR fallback)
- **Ollama** (or OpenAI-compatible local runtime) for live LLM answer generation

---

## 2. Python Environment & Dependencies

```powershell
git clone <your-repo-url>
cd EMR-RAG-Medical-Document-Intelligence
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(Note: `backend/requirements.txt` delegates via `-r ../requirements.txt`. If you use the automated evaluation CLI `app.ai.evaluation.cli`, verify `psutil` is installed in `.venv`.)*

---

## 3. Frontend Dependencies

```powershell
cd frontend
pnpm install
cd ..
```

---

## 4. Environment File (`.env`)

Copy `.env.example` to `.env` at the repository root and set strong local-only secrets:

```powershell
Copy-Item .env.example .env
```

Must update before starting the backend:
- `JWT_SECRET_KEY`: minimum 32 bytes; must **not** begin with `CHANGE_ME` outside `APP_ENV=test`.
- `POSTGRES_PASSWORD`: strong password for schema-owner role `emr_admin`.
- `EMR_APP_PASSWORD`: strong password for non-superuser runtime role `emr_app` (`NOBYPASSRLS`).
- `MINIO_ROOT_PASSWORD`: strong password for local MinIO object storage.

Never commit `.env` to Git.

---

## 5. Start Docker Infrastructure

From the repository root:

```powershell
docker compose up -d postgres minio redis
docker compose ps
```

Wait until `emr-postgres` and `emr-redis` report `healthy`.
- PostgreSQL runs on `127.0.0.1:5432` and initializes `emr_app` via `infrastructure/postgres/init/01-init-emr-db.sh`.
- MinIO API runs on `127.0.0.1:9000` (console on `:9001`).
- Redis runs on `127.0.0.1:6379`.
- Optional: start `docker compose up -d chroma` on `127.0.0.1:8010` only if setting `CHROMA_MODE=http`. By default, `CHROMA_MODE=persistent` stores vectors locally in `./data/chroma`.

---

## 6. Apply Database Migrations & Seed Synthetic Data

Run Alembic from `backend/`:

```powershell
cd backend
..\.venv\Scripts\alembic.exe current
..\.venv\Scripts\alembic.exe upgrade head
```

Seed deterministic synthetic hospitals, departments, roles, permissions, users, and memberships (`app.database.seed`):

```powershell
$env:DEV_SEED_PASSWORD = "LocalSyntheticDevPassword123!"
..\.venv\Scripts\python.exe -m app.database.seed
Remove-Item Env:DEV_SEED_PASSWORD
cd ..
```

If `DEV_SEED_PASSWORD` is omitted, seeded users receive `!LOCAL_SEED_LOGIN_DISABLED` and cannot log in via `/auth/login`. Re-running the seed script is idempotent.

---

## 7. Run Backend, Celery Worker & Frontend

Open three terminals:

**Terminal 1 — FastAPI API (`:8000`):**
```powershell
cd backend
..\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```
API docs: `http://127.0.0.1:8000/api/v1/docs`.

**Terminal 2 — Celery Worker:**
```powershell
cd backend
..\.venv\Scripts\celery.exe -A app.workers.celery_app:celery_app worker --loglevel=INFO --pool=solo
```

**Terminal 3 — React + Vite Frontend (`:5173`):**
```powershell
cd frontend
pnpm dev
```
Access the UI at `http://127.0.0.1:5173` (Vite proxies `/api` to `http://127.0.0.1:8000`).

---

## 8. Database Reset (Destructive)

To wipe the local PostgreSQL volume and re-run `01-init-emr-db.sh`:
```powershell
docker compose down -v
docker compose up -d postgres minio redis
cd backend
..\.venv\Scripts\alembic.exe upgrade head
```
Then rebuild ChromaDB if needed: `..\.venv\Scripts\python.exe -m app.rag.indexing.rebuild --reset`.
