# 12 — Implementation Roadmap

## 1. Delivery strategy

Build one end-to-end vertical slice before broadening the feature set. Keep each task small enough to inspect and test. The 48-hour challenge is a prototype milestone, not a production-readiness target.

## 2. Phases

| Phase | Scope | Exit criteria |
|---|---|---|
| 0. Planning | Confirm requirements, schema, threat boundaries and model feasibility | Approved design decisions |
| 1. Backend foundation | FastAPI, settings, logging, health and error handling | App starts; tests pass |
| 2. Database foundation | SQLAlchemy, Alembic, PostgreSQL connection | Clean migration and readiness test |
| 3. Identity/tenant skeleton | Hospitals, users, memberships, roles, departments | Tenant authorization tests |
| 4. Synthetic EMR | Patients, encounters and seed data | Synthetic records queryable |
| 5. Document upload | MinIO, document/version/job records | Authorized upload and status |
| 6. Extraction | PyMuPDF, OCR fallback, page provenance | Fixture PDFs processed |
| 7. Chunking/embedding | Canonical chunks, embedding adapter | Repeatable chunk output |
| 8. Vector index | Chroma upsert, metadata and rebuild | Index can be rebuilt |
| 9. RAG retrieval | Patient scope, hybrid retrieval, reranking | Retrieval evaluation passes |
| 10. Generation/guardrails | Model gateway, grounded output, citation checks | Invalid citations rejected |
| 11. Frontend | Patient, document and query workflows | Vertical slice usable |
| 12. Hardening | Security, monitoring, backup, performance | Defined acceptance gates pass |

## 3. Suggested 48-hour scope

Prioritize phases 1–10 in a narrow form and a minimal UI:
- one synthetic hospital,
- a few synthetic users/patients,
- PDF upload,
- extraction and optional OCR,
- chunk persistence,
- one embedding model,
- Chroma retrieval,
- one local generation model if hardware/runtime supports it,
- citations and safe abstention.

Defer full RBAC administration, complex clinical ontology, production observability dashboards, sophisticated contradiction reasoning and multi-hospital operational workflows.

## 4. Dependency order

Do not implement RAG before patient and document ownership are defined. Do not index chunks before provenance is stored. Do not generate answers before retrieval authorization and citation validation exist. Do not add a frontend feature before its API contract is agreed.

## 5. Review gates

At each phase:
1. Read the task prompt.
2. Ask Antigravity for a plan before edits.
3. Review proposed files and dependencies.
4. Approve implementation.
5. Run tests and inspect diff.
6. Manually verify acceptance criteria.
7. Update `implementation/BUILD_PROGRESS.md`.

## 6. Risks

- Model does not fit available RAM/VRAM or has poor latency.
- OCR quality is inadequate for complex scans/tables.
- Chroma metadata filtering is misconfigured.
- Cross-tenant relationships are not enforced.
- Document and vector dual writes become inconsistent.
- 48-hour scope expands beyond a testable vertical slice.
- Medical-looking generated text is mistaken for clinical advice.

Mitigate by measuring early, using synthetic fixtures, preserving source provenance, implementing deny-by-default authorization and explicitly labeling the system as educational.
