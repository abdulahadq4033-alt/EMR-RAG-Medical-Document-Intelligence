# EMR Intelligence — Documentation Index

This folder is the engineering blueprint for **EMR-RAG-Medical-Document-Intelligence**. It describes an educational, synthetic-data-only EMR and medical-document intelligence prototype. It is not a diagnostic, prescribing, triage, or clinical decision-support product.

## Start here

1. [Project requirements](01_PROJECT_REQUIREMENTS.md)
2. [System architecture](02_SYSTEM_ARCHITECTURE.md)
3. [Database design](03_DATABASE_DESIGN.md)
4. [Implementation roadmap](12_IMPLEMENTATION_ROADMAP.md)
5. [Antigravity task prompts](13_ANTIGRAVITY_TASK_PROMPTS.md)

## Main specifications

| Document | Purpose |
|---|---|
| `01_PROJECT_REQUIREMENTS.md` | Scope, users, functional and non-functional requirements |
| `02_SYSTEM_ARCHITECTURE.md` | Components, boundaries, flows and architecture decisions |
| `03_DATABASE_DESIGN.md` | Relational model, entities, constraints and tenancy |
| `04_API_SPECIFICATION.md` | REST conventions, endpoint contracts and errors |
| `05_DOCUMENT_PROCESSING_PIPELINE.md` | Upload, extraction, OCR, chunking and indexing |
| `06_RAG_ENGINE_DESIGN.md` | Retrieval, grounding, citations and evaluation |
| `07_GUARDRAIL_ARCHITECTURE.md` | Input, document and output controls |
| `08_SECURITY_ARCHITECTURE.md` | Identity, access, threat model and data protection |
| `09_FRONTEND_DESIGN.md` | UI structure and user workflows |
| `10_TESTING_AND_EVALUATION.md` | Software, security and RAG evaluation |
| `11_DEPLOYMENT_AND_INFRASTRUCTURE.md` | Local deployment and operations |
| `12_IMPLEMENTATION_ROADMAP.md` | Ordered build plan and milestones |
| `13_ANTIGRAVITY_TASK_PROMPTS.md` | Small, reviewable coding tasks |

## Supporting references

- `architecture/` — component design and Mermaid flows
- `database/` — table reference, tenancy, indexing and migrations
- `api/` — API conventions and endpoint reference
- `rag/` — ingestion, chunking, embeddings, retrieval and evaluation
- `security/` — threat model, guardrails and data protection
- `implementation/` — setup, coding, testing and progress workflow

## Source-of-truth rules

- PostgreSQL is authoritative for relational EMR data, document provenance, canonical extracted text, chunks, and application records.
- ChromaDB is a rebuildable retrieval index, not the source of truth.
- MinIO stores original uploaded objects and derived binary artifacts.
- Redis is ephemeral infrastructure for queues, coordination and cache; it is not a durable record store.
- A single PostgreSQL database named `emr_intelligence` is used initially. The six domains are logical groupings, not six databases.
- All patient data in development and evaluation must be synthetic.
- Authorization must be enforced server-side before data retrieval. Frontend filtering is never a security boundary.

## How to use this folder

Read the main specifications before implementation. Give Antigravity one task at a time from `13_ANTIGRAVITY_TASK_PROMPTS.md`. After each task, review the diff, run tests, update `implementation/BUILD_PROGRESS.md`, and only then proceed.

## Status

These documents specify a proposed design. They do not claim that any component has been implemented, tested, clinically validated, or certified. Resolve the explicit open decisions before committing to implementation.
