# 06 — RAG Engine Design

## 1. Objective and boundary

Provide patient-scoped information retrieval over authorized structured EMR records and indexed document evidence. The system summarizes what the stored synthetic records say; it does not infer a diagnosis, prescribe, triage or determine treatment.

## 2. Query flow

```mermaid
sequenceDiagram
  participant U as User
  participant API as FastAPI
  participant G as Input Guardrails
  participant A as Authorization
  participant DB as PostgreSQL
  participant V as ChromaDB
  participant R as Reranker
  participant L as Model Gateway
  participant O as Output Validator
  U->>API: Patient-scoped question
  API->>G: Validate request and intent
  G-->>API: Accepted / rejected
  API->>A: Verify user, tenant and patient scope
  A->>DB: Resolve permitted scope
  DB-->>A: Authorized context
  API->>DB: Retrieve structured records
  API->>V: Vector/lexical candidate retrieval with scope filters
  V-->>API: Candidate chunk IDs
  API->>DB: Revalidate candidate ownership and fetch canonical text
  DB-->>API: Authorized canonical evidence
  API->>R: Rerank evidence
  R-->>API: Ranked evidence
  API->>L: Evidence-constrained generation
  L-->>API: Structured draft answer
  API->>O: Validate schema, citations and support
  O-->>API: Verified answer / insufficient evidence
  API-->>U: Answer, limitations and citations
```

## 3. Query planning

Classify requests into supported information tasks such as:
- document lookup,
- timeline summary,
- recorded lab-result summary,
- medication mention lookup,
- encounter summary,
- cross-document comparison.

Reject or safely redirect diagnostic, treatment, prescribing or emergency-triage requests. Intent classification is not a security control; authorization is deterministic and separate.

## 4. Structured retrieval

Use parameterized SQLAlchemy queries scoped by hospital and patient. Retrieve only fields required for the question. Include source timestamps and record status. Distinguish structured clinician-entered records from extracted document mentions.

## 5. Unstructured retrieval

- Create query embeddings using the same embedding model/version as the collection.
- Apply mandatory tenant/patient/document-version filters where supported.
- Use lexical search (for example PostgreSQL full-text search) alongside vector search if benchmarked.
- Merge candidates with a documented method such as reciprocal rank fusion.
- Fetch canonical chunk text and provenance from PostgreSQL.
- Re-check authorization and tenant ownership before admitting evidence into model context.
- Never trust ChromaDB metadata as the sole access-control authority.

## 6. Reranking and context assembly

Rerank only authorized candidates. Deduplicate near-identical chunks and avoid overrepresenting one document. Context should include stable evidence IDs, document type, version, page number, source date and extraction quality. Respect model context limits and retain an evidence-to-output mapping.

## 7. Grounded generation contract

The model should:
- answer only from supplied evidence,
- distinguish explicit record facts from extracted mentions,
- preserve units and dates as written,
- state when records conflict,
- disclose missing or low-quality evidence,
- avoid unsupported clinical interpretation,
- return a strict structured object.

The prompt is not a security boundary. Validate output independently.

## 8. Citation contract

A citation must resolve to:
- authorized document,
- exact document version,
- valid page or page span,
- canonical chunk,
- optional short quote/hash.

The server must verify each ID and page relation. Remove or reject invalid citations. A model-generated page number is never trusted without lookup.

## 9. Contradiction handling

Do not choose one value silently. Identify competing source records, their timestamps, document versions and quality. Report the discrepancy neutrally and cite each source. Distinguish a true contradiction from different measurement dates, units, contexts or corrected reports.

## 10. Insufficient evidence

Return a clear status such as `insufficient_evidence`, `partial_evidence`, `conflicting_evidence` or `answered`. Do not fill gaps from general model knowledge. State which information was not found or which source could not be read.

## 11. Evaluation

Build a synthetic, reviewed question/evidence set. Measure:
- Recall@k and Precision@k,
- MRR or nDCG for ranking,
- citation precision and citation recall,
- claim support / faithfulness,
- answer completeness,
- abstention correctness,
- cross-patient leakage (must be zero),
- latency and resource use.

Keep retrieval evaluation separate from generation evaluation. Record dataset version, model version, embedding version, chunker version and prompt version.
