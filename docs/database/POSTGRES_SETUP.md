# PostgreSQL Local Development Setup Guide

This guide covers managing the local Dockerized **PostgreSQL 17** instance (`emr-postgres`, Compose service `postgres`) for `EMR-RAG-Medical-Document-Intelligence`.

> **Important:** This configuration is for **local development and synthetic data only**. Do not reuse local `.env` credentials or default Docker setup in staging or production environments.

---

## 1. Prerequisites

- Docker Desktop (with `docker compose`)
- Python 3.12+ virtual environment with dependencies installed:
  ```powershell
  pip install -r requirements.txt
  ```
- A populated local `.env` file (copied from `.env.example` with strong local-only passwords). Never commit `.env`.

---

## 2. Start PostgreSQL

From the repository root:

```powershell
docker compose up -d postgres
```

Verify container health:

```powershell
docker compose ps
```

Wait until status reports `healthy`. PostgreSQL listens on `127.0.0.1:5432` only (not exposed on external network interfaces).

---

## 3. Stop PostgreSQL

Stop the container while preserving the named volume (`emr_postgres_data`):

```powershell
docker compose stop postgres
```

Or stop and remove the container (still preserving `emr_postgres_data`):

```powershell
docker compose down
```

---

## 4. Inspect Container Logs

View recent logs or follow live logs:

```powershell
docker compose logs --tail=100 postgres
docker compose logs -f postgres
```

---

## 5. Connect to PostgreSQL

Connect via `psql` inside the running container without embedding passwords in commands:

As the administrative/migration role (`emr_admin`):

```powershell
docker exec -it emr-postgres psql -U emr_admin -d emr_intelligence
```

As the non-superuser application runtime role (`emr_app`):

```powershell
docker exec -it emr-postgres psql -h 127.0.0.1 -U emr_app -d emr_intelligence
```

Verify role privileges inside `psql`:

```sql
\du
SELECT current_user, session_user, current_database();
```

---

## 6. Run Alembic Migrations

Run Alembic commands from the `backend/` directory. Alembic uses `POSTGRES_USER` (`emr_admin`) via `Settings.alembic_database_url` in `backend/app/database/migrations/env.py`, while the FastAPI application uses `EMR_APP_USER` (`emr_app`) via `Settings.sqlalchemy_database_url`.

Check current revision:

```powershell
cd backend
alembic current
```

Apply all pending migrations:

```powershell
cd backend
alembic upgrade head
```

Create a new migration after updating SQLAlchemy models (always inspect the generated file before applying):

```powershell
cd backend
alembic revision --autogenerate -m "describe_change"
```

---

## 7. Back Up and Restore the Database

Create a local `backups/` directory (excluded from Git via `.gitignore`) and dump in custom format:

```powershell
mkdir -Force backups
docker exec -t emr-postgres pg_dump -U emr_admin -d emr_intelligence -Fc > backups\emr_intelligence_backup.dump
```

Restore from a custom-format backup into an existing `emr_intelligence` database:

```powershell
Get-Content -Raw -Encoding Byte backups\emr_intelligence_backup.dump | docker exec -i emr-postgres pg_restore -U emr_admin -d emr_intelligence --clean --if-exists
```

Alternatively, for plain SQL backups:

```powershell
docker exec -t emr-postgres pg_dump -U emr_admin -d emr_intelligence > backups\emr_intelligence_backup.sql
Get-Content -Raw backups\emr_intelligence_backup.sql | docker exec -i emr-postgres psql -U emr_admin -d emr_intelligence
```

---

## 8. Reset the Local Database

> **WARNING — DESTRUCTIVE OPERATION:** Resetting the database **permanently deletes all stored tables, schemas, and data** in the `emr_postgres_data` Docker volume. Take a backup first if you need to keep anything.

To wipe the local database volume and re-run initialization scripts (`infrastructure/postgres/init/01-init-emr-db.sh`) from scratch:

```powershell
docker compose down -v
docker compose up -d postgres
```

After `emr-postgres` becomes healthy, re-apply Alembic migrations from `backend/`:

```powershell
cd backend
alembic upgrade head
```

---

## 9. Synthetic Development Seed Data

Seed deterministic synthetic tenants, departments, roles, permissions, users, and memberships from `backend/` (re-running is idempotent and creates no duplicates):

```powershell
cd backend
..\.venv\Scripts\python.exe -m app.database.seed
```

Seeded accounts use `@emr-seed.invalid` synthetic addresses and default to a disabled password marker (`!LOCAL_SEED_LOGIN_DISABLED`) so no credentials exist in source control. If local login testing is needed later, supply a temporary password via environment variable without committing it:

```powershell
$env:DEV_SEED_PASSWORD = "local-only-test-password"
..\.venv\Scripts\python.exe -m app.database.seed
Remove-Item Env:DEV_SEED_PASSWORD
```
