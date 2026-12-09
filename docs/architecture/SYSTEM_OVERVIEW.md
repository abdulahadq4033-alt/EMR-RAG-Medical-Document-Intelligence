# System Overview

The application is a modular monolith with asynchronous document processing. React communicates with FastAPI through versioned REST endpoints. FastAPI coordinates domain services, authorization, PostgreSQL, MinIO, Redis/Celery, ChromaDB and a provider-neutral model gateway.

PostgreSQL is the canonical relational store. MinIO owns original file bytes. ChromaDB is derived and rebuildable. Redis is operational infrastructure. See `../02_SYSTEM_ARCHITECTURE.md` for the main diagram and `diagrams/` for focused flows.
