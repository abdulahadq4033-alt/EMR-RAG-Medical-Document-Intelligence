# 10 — Testing and Evaluation

## 1. Testing layers

| Layer | What it verifies | Tools |
|---|---|---|
| Unit | Pure functions, validators, chunking and policy logic | Pytest |
| API | Request/response and status behavior | FastAPI TestClient / HTTPX |
| Integration | PostgreSQL, MinIO, Redis, workers and ChromaDB interactions | Pytest + test services |
| Security | RLS, RBAC, tenant and patient isolation | Pytest with app DB role |
| Processing | PDF extraction, OCR fallback, idempotency | Synthetic fixture PDFs |
| RAG | Retrieval relevance, grounding, citations and abstention | Versioned evaluation set |
| UI | Critical user workflows and accessibility | Browser automation later |

## 2. Minimum test suites

- Configuration validation and missing-secret behavior.
- Health endpoint readiness when dependencies are unavailable.
- Patient CRUD authorization.
- Cross-tenant and cross-patient access denial.
- RLS using non-superuser application credentials.
- Upload extension/MIME/signature/size validation.
- Malformed, encrypted and scanned PDF behavior.
- OCR quality and page provenance.
- Repeated task execution produces no duplicate chunks/vectors.
- ChromaDB outage and index rebuild.
- Citation references resolve to exact page/version.
- Forged or unauthorized citation is rejected.
- Prompt injection in user input and uploaded documents.
- Output schema failure and unsupported request refusal.
- Logs do not include secrets or unnecessary patient text.

## 3. RAG evaluation dataset

Use only synthetic documents and synthetic patient records. Each evaluation case should include:
- dataset/case ID,
- synthetic patient ID,
- question,
- expected evidence chunk/page IDs,
- expected answer facts,
- known conflicting or missing facts,
- expected abstention/limitation behavior.

Have a human review the expected evidence. Do not use model-generated labels as the only ground truth.

## 4. Metrics

Retrieval:
- Recall@k
- Precision@k
- MRR
- nDCG

Generation:
- claim support / faithfulness,
- answer completeness,
- citation precision and recall,
- abstention accuracy,
- contradiction disclosure.

System:
- ingestion success rate,
- processing duration,
- OCR fallback rate,
- retry rate,
- query latency,
- memory/VRAM use.

Security:
- unauthorized access success count (must be zero),
- cross-patient retrieval leakage (must be zero),
- invalid citation acceptance (must be zero).

## 5. Acceptance gates

Do not proceed from a phase until:
- tests for the phase pass,
- migrations apply on a clean database,
- authorization tests pass,
- failure states are handled,
- docs and build progress are updated,
- reviewer understands the code and can explain the flow.

## 6. Test data policy

Never place real patient records in fixtures, screenshots, logs or repository history. Generate clearly synthetic data and label it. Avoid using realistic personal contact details that could belong to actual people.
