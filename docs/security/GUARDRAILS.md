# Guardrails Architecture & Security Audit

Guardrails in **EMR-RAG-Medical-Document-Intelligence** are layered deterministic controls implemented across FastAPI validation, database Row-Level Security, PDF parsing, query rewriting, citation resolution, and output validation. System prompts are treated strictly as soft formatting instructions, never as security boundaries.

---

## Guardrail Enforcement Flow

```mermaid
flowchart TD
    Req["Incoming Request / PDF Upload"] --> P1["1. Pydantic & Upload Guardrails\n(schemas, validate_pdf_upload)"]
    P1 -->|"Invalid file/schema"| E1["Reject: 400 / 413 / 415 / 422"]
    P1 --> P2["2. AuthN + RBAC + RLS Context\n(get_current_principal, FORCE RLS)"]
    P2 -->|"Unauthenticated / Inactive / Roleless"| E2["Deny: 401 / 403"]
    P2 --> P3["3. Input Query Guardrails\n(validate_query_input)"]
    P3 -->|"Out-of-scope clinical task / Injection"| E3["Reject: 400 UNSUPPORTED_CLINICAL_TASK\nor QUERY_POLICY_VIOLATION"]
    P3 --> P4["4. Patient AuthZ Before Retrieval\n(require_authorized_patient)"]
    P4 -->|"Missing or Cross-Tenant Patient"| E4["Concealed 404 RESOURCE_NOT_FOUND"]
    P4 --> P5["5. Rewriter Preservation Check\n(validate_rewrite_preservation)"]
    P5 -->|"Unresolvable anaphor"| A1["Abstain: CLARIFICATION_REQUIRED"]
    P5 -->|"Constraint dropped/invented"| FB["Fallback to original_query"]
    P5 --> P6["6. Vector Hit DB Revalidation\n(revalidate_candidates)"]
    P6 --> P7["7. Context Budget + Conflict Check\n(assemble_rag_context)"]
    P7 --> P8["8. ModelGateway + Strict JSON\n(DraftGenerationOutput)"]
    P8 -->|"Invalid JSON / Schema"| A2["Abstain: INVALID_MODEL_OUTPUT"]
    P8 -->|"Timeout / Outage"| E5["503 MODEL_UNAVAILABLE / 504 MODEL_TIMEOUT"]
    P8 --> P9["9. ServerCitationResolver +\nvalidate_generated_output()"]
    P9 -->|"Hard Guardrail Failure\n(Scope, Leak, Numeric, No Evidence)"| A3["Abstain: insufficient_evidence\nWithhold draft"]
    P9 -->|"Partial Citation Rejection"| P10["Downgrade answered -> partial_evidence"]
    P9 -->|"Undisclosed Conflict"| P11["Force conflicting_evidence + Disclosure"]
    P10 --> Resp["Return Verified Response & Citations"]
    P11 --> Resp
```

---

## Comprehensive Guardrail Matrix (16 Safeguards)

### 1. Input Validation & PDF Upload Guardrails
- **Risk Addressed:** Malformed payloads, memory exhaustion (oversized uploads/PDF bombs), executable/non-PDF uploads, encrypted files, path traversal in filenames, duplicate document spam.
- **How It Works:** Pydantic `ConfigDict(extra="forbid", str_strip_whitespace=True)` rejects unknown JSON fields across API schemas. PDF uploads stream in 64 KiB chunks up to `MAX_UPLOAD_SIZE_BYTES` (`10 MiB`), then `validate_pdf_upload` verifies non-empty bytes, `.pdf` extension, MIME (`application/pdf`, `application/x-pdf`), `%PDF-` magic header, PyMuPDF parseability, non-encrypted status, `1 <= page_count <= MAX_PDF_PAGES` (`50`), filename sanitization (`sanitize_display_name`), and per-patient SHA-256 deduplication. OCR rendering sets `Image.MAX_IMAGE_PIXELS = 50_000_000`.
- **Where Implemented:** `backend/app/api/routes/documents.py`, `backend/app/guardrails/document/validator.py`, `backend/app/processing/ocr/tesseract_ocr.py`, `backend/app/modules/*/schemas.py`.
- **When Triggered:** Returns `400 EMPTY_FILE`, `413 PAYLOAD_TOO_LARGE` / `PDF_PAGE_LIMIT_EXCEEDED`, `415 UNSUPPORTED_MEDIA_TYPE` / `INVALID_FILE_SIGNATURE`, `422 INVALID_PDF` / `ENCRYPTED_PDF_UNSUPPORTED`, or `409 DUPLICATE_DOCUMENT`.
- **Implementation Status & Limitations:** **Fully implemented** for PDFs. No external antivirus/ClamAV scanner is integrated; relies on PyMuPDF parsing and Pillow pixel limits without OS-level container sandboxing per parse job.

### 2. Query Validation
- **Risk Addressed:** Empty queries, excessively long prompt payloads, control-character injection, and unsupported clinical tasks (diagnosis, prescribing, treatment, emergency triage).
- **How It Works:** `validate_query_input` strips ASCII control characters, normalizes whitespace, enforces `3 <= len <= 2000`, and matches deterministic regex rules (`_UNSUPPORTED_CLINICAL_PATTERNS`).
- **Where Implemented:** `backend/app/guardrails/input/query_guard.py`, called by `AuthorizedRetrievalService.retrieve_patient_context` and `validate_rewrite_preservation`.
- **When Triggered:** Raises `AppError` (`400 INVALID_QUERY` or `400 UNSUPPORTED_CLINICAL_TASK`).
- **Implementation Status & Limitations:** **Fully implemented** as a deterministic regex/length gate. Novel paraphrasings outside `_UNSUPPORTED_CLINICAL_PATTERNS` pass to the prompt and post-generation output scope validator.

### 3. Prompt Injection Protection
- **Risk Addressed:** User-supplied instruction overrides (`"ignore previous instructions"`, `"reveal system prompt"`, `"bypass tenant/rls"`) and indirect prompt injection embedded inside uploaded PDFs.
- **How It Works:**
  1. `_PROMPT_INJECTION_PATTERNS` in `query_guard.py` blocks explicit override phrases in user queries.
  2. `GROUNDED_SYSTEM_PROMPT` (`grounded_emr.py`) isolates retrieved text inside `<document_chunk>` XML tags and instructs the model to treat document text strictly as untrusted quoted data.
  3. Downstream deterministic controls (patient authorization, `ServerCitationResolver`, `validate_generated_output`) operate independently of model compliance.
- **Where Implemented:** `backend/app/guardrails/input/query_guard.py`, `backend/app/ai/prompts/grounded_emr.py`, `backend/app/guardrails/output/validator.py`.
- **When Triggered:** User-query matches raise `400 QUERY_POLICY_VIOLATION`. Indirect document injections that coerce the LLM into out-of-scope claims, forged IDs, or ungrounded numbers are caught by `ServerCitationResolver` and `validate_generated_output`, forcing abstention.
- **Implementation Status & Limitations:** **Implemented as layered defense-in-depth**, not a probabilistic classifier. Query regexes catch overt override phrases; true security relies on downstream deterministic authorization and output validation rather than assuming the LLM cannot be fooled.

### 4. Patient-Level Authorization
- **Risk Addressed:** Accessing or querying a patient record without appropriate clinical role or outside the patient's hospital.
- **How It Works:** Every clinical/document/RAG route depends on `require_clinical_read`, `require_clinical_write`, or `require_document_upload` (`auth.py`). Services load the patient scoped by `(hospital_id, patient_id)` (`StructuredRetriever.require_authorized_patient`, `DocumentService._require_patient`, `ClinicalRecordService._require_patient`) *before* any retrieval or upload occurs.
- **Where Implemented:** `backend/app/api/dependencies/auth.py`, `backend/app/rag/retrieval/structured.py`, `backend/app/services/document_service.py`, `backend/app/services/clinical_service.py`.
- **When Triggered:** Missing/invalid JWT → `401 UNAUTHENTICATED`; insufficient role (`auditor` on clinical endpoints, `nurse` on uploads) → `403 FORBIDDEN`; missing or cross-tenant patient → `404 RESOURCE_NOT_FOUND` (concealment).
- **Implementation Status & Limitations:** **Fully implemented** at the hospital + role level. Fine-grained per-clinician patient assignment (e.g., restricting a doctor to only their assigned panel within the same hospital) is not implemented; all clinical roles within an active hospital membership can access patients of that hospital.

### 5. Tenant Isolation
- **Risk Addressed:** Cross-hospital data leakage across `hospitals` in shared PostgreSQL, MinIO, and ChromaDB instances.
- **How It Works:** Four-layer isolation: (a) JWT `hospital_id` verified against active `UserHospitalMembership`, (b) `app.current_hospital_id` set per transaction for PostgreSQL `FORCE ROW LEVEL SECURITY` on all 17 tenant tables under non-superuser `emr_app` (`NOBYPASSRLS`), (c) composite `(hospital_id, id)` foreign keys, and (d) explicit `hospital_id` predicates in repositories and ChromaDB `$and` filters.
- **Where Implemented:** `backend/app/database/migrations/versions/20261209_0001`–`0007`, `infrastructure/postgres/init/01-init-emr-db.sh`, `backend/app/api/dependencies/auth.py`, all repositories.
- **When Triggered:** Unset/wrong `app.current_hospital_id` causes PostgreSQL RLS to return 0 rows and reject writes with `ProgrammingError`. Cross-tenant API lookups return `404 RESOURCE_NOT_FOUND`.
- **Implementation Status & Limitations:** **Fully implemented and verified** by integration tests (`test_rls_and_backup_restore.py`, `test_tenant_schema_migration.py`).

### 6. Unauthorized Document Retrieval Prevention
- **Risk Addressed:** Stale, archived, failed, or cross-patient chunks in ChromaDB leaking into RAG context.
- **How It Works:** ChromaDB queries include mandatory `$and: [{"hospital_id": ...}, {"patient_id": ...}]`. Then `VectorIndexService.revalidate_candidates` re-queries PostgreSQL for every returned `chunk_id`, enforcing `Document.hospital_id`, `Document.patient_id`, `Document.status == "active"`, and `DocumentVersion.processing_status in ("extracted", "indexed")`. Canonical text is loaded only from PostgreSQL.
- **Where Implemented:** `backend/app/rag/indexing/chroma_store.py`, `backend/app/services/vector_index_service.py`.
- **When Triggered:** Unmatched/unauthorized/archived candidates are silently dropped before RRF fusion.
- **Implementation Status & Limitations:** **Fully implemented.**

### 7. Retrieved Evidence Validation
- **Risk Addressed:** Incomplete table fragments (values detached from test names/units), OCR degradation, and silent clinical contradictions misleading the LLM or clinician.
- **How It Works:** `assemble_rag_context` runs `validate_table_row_completeness` on each chunk, propagates `ocr_fallback_used` / `low_ocr_confidence` / `vector_retrieval_unavailable` warnings, and `detect_bundle_conflicts` surfaces medication, lab, assertion, and superseded-report discrepancies.
- **Where Implemented:** `backend/app/rag/context/builder.py`, `backend/app/rag/context/table_parser.py`, `backend/app/rag/context/contradictions.py`.
- **When Triggered:** Adds explicit warnings to `AssembledContext.inherited_limitations` and `<detected_conflict>` XML blocks to prompt context.
- **Implementation Status & Limitations:** **Implemented** deterministically via regex/table rules for common analytes and 19 common medications; unusual table layouts or unlisted drugs may not trigger conflict detection.

### 8. Citation Verification
- **Risk Addressed:** Model-fabricated `chunk_id`, `document_id`, `document_version_id`, `page_number`, or misquoted excerpts.
- **How It Works:** `ServerCitationResolver.resolve_and_verify` verifies bundle membership, PostgreSQL ownership/active status, exact `document_id` and `document_version_id` match, valid page inside `document_chunk_pages` and `document_pages`, and normalized substring match of `quote` in `chunk.text` (plus page-level text check for multi-page chunks). `verify_structured_references` validates `(record_type, record_id)` against `bundle.structured_records`.
- **Where Implemented:** `backend/app/rag/validation/citation_resolver.py`.
- **When Triggered:** Invalid citations increment `rejected_count` and are stripped; `validate_generated_output` sets flag `INVALID_CITATIONS_REJECTED` and downgrades `answered` → `partial_evidence` (or abstains if zero verified references remain).
- **Implementation Status & Limitations:** **Fully implemented.**

### 9. PHI and Sensitive-Data Protection
- **Risk Addressed:** Exposure of real PHI, internal MinIO storage keys, DB connection strings, or password hashes in API responses or browser storage.
- **How It Works:** Project enforces synthetic-only data in development; `DocumentVersionResponse` omits `object_key`; PDF previews stream through `/api/v1/document-versions/{id}/content` with `X-Content-Type-Options: nosniff` and `Content-Security-Policy: sandbox`; frontend stores JWT in `sessionStorage` (never `localStorage`) and does not persist patient charts locally; `validate_generated_output` checks for `postgresql://` URIs, `tenants/...` object keys, and unauthorized UUIDs.
- **Where Implemented:** `backend/app/modules/documents/schemas.py`, `backend/app/api/routes/documents.py`, `backend/app/guardrails/output/validator.py`, `frontend/src/context/AuthContext.tsx`.
- **When Triggered:** Leakage patterns in model output set `INTERNAL_ARTIFACT_LEAKAGE` or `UNAUTHORIZED_IDENTIFIER_IN_ANSWER` and force abstention.
- **Implementation Status & Limitations:** **Implemented for architectural boundaries**, but no automated NLP PHI-deidentification scrubber (e.g., Presidio) is installed; safe data hygiene relies on synthetic-only data discipline.

### 10. Redacted Logging
- **Risk Addressed:** Leaking credentials, JWTs, patient names, MRNs, SOAP text, questions, answers, or prompts to log streams.
- **How It Works:** `JsonFormatter` (`backend/app/core/logging.py`) redacts any `extra` field whose key contains any of 41 `SENSITIVE_KEY_FRAGMENTS` (secrets + patient identifiers + clinical fields) and scrubs URL credentials, Bearer/JWT tokens, and `key=value` secrets from log messages. Stack traces are suppressed to `exception_type` only.
- **Where Implemented:** `backend/app/core/logging.py`, `backend/app/core/metrics.py` (low-cardinality route labels).
- **When Triggered:** Applied automatically to all Python `logging` records once `configure_logging()` runs.
- **Implementation Status & Limitations:** **Implemented**, assuming developers avoid interpolating raw PHI into free-form `logger.info(f"...")` strings (messages scrub tokens/secrets, while key-based redaction protects structured `extra` dicts).

### 11. Output Validation
- **Risk Addressed:** Malformed JSON, unexpected keys, out-of-scope medical advice, or leaked internal IDs from the LLM.
- **How It Works:** `validate_draft_generation_output` enforces `DraftGenerationOutput` (`extra="forbid"`), and `validate_generated_output` checks `_DIAGNOSTIC_OR_PRESCRIBING_PATTERNS`, `_INTERNAL_LEAKAGE_PATTERNS`, `_find_unauthorized_uuids`, and citation/evidence rules.
- **Where Implemented:** `backend/app/rag/generation/schemas.py`, `backend/app/guardrails/output/validator.py`.
- **When Triggered:** Schema failure raises `ModelInvalidOutputError` → persisted `abstained` response (`INVALID_MODEL_OUTPUT`). Hard guardrail flags force `status="abstained"`, `evidence_status="insufficient_evidence"`, withholding the draft answer.
- **Implementation Status & Limitations:** **Fully implemented.**

### 12. Unsupported Medical Claim Prevention
- **Risk Addressed:** LLM hallucinating clinical numbers/measurements (e.g., inventing `HbA1c 9.5%` or `500 mg`) absent from patient records.
- **How It Works:** `_find_unsupported_measurements` extracts all `<number> <unit>` pairs matching `_CLINICAL_MEASUREMENT_RE` from `draft.answer` and verifies each numeric token appears in `_build_evidence_corpus(bundle)` (all retrieved chunks + structured records). Also requires at least one verified citation or structured reference whenever `evidence_status != "insufficient_evidence"`.
- **Where Implemented:** `backend/app/guardrails/output/validator.py`.
- **When Triggered:** Sets `UNSUPPORTED_NUMERIC_CLAIM` or `MISSING_VERIFIED_EVIDENCE` and forces full abstention.
- **Implementation Status & Limitations:** **Implemented as deterministic number+corpus verification.** It catches fabricated numeric measurements; qualitative/non-numeric hallucinations within an otherwise cited response are not verified by an NLI model at runtime (only checked in offline evaluation).

### 13. Evidence Insufficiency Handling
- **Risk Addressed:** Guessing answers when a patient has no matching records, or when a query pronoun is ambiguous.
- **How It Works:**
  1. `rewrite_medical_query` sets `clarification_required=True` for unresolvable anaphora → short-circuits before retrieval (`CLARIFICATION_REQUIRED`).
  2. `GroundedGenerationService` short-circuits when `not bundle.structured_records and not bundle.evidence_chunks` → `abstained` / `insufficient_evidence`.
  3. `GROUNDED_SYSTEM_PROMPT` instructs the model to emit `evidence_status="insufficient_evidence"` when supplied chunks do not answer the question.
- **Where Implemented:** `backend/app/rag/retrieval/rewriter.py`, `backend/app/services/rag_generation_service.py`, `backend/app/ai/prompts/grounded_emr.py`.
- **When Triggered:** Persists `status="abstained"`, `evidence_status="insufficient_evidence"`, empty citations.
- **Implementation Status & Limitations:** **Fully implemented.**

### 14. Abstention & Partial-Evidence Responses
- **Risk Addressed:** Overstating confidence when evidence is incomplete, OCR-degraded, or conflicting.
- **How It Works:** Four distinct `EvidenceStatus` states (`answered`, `partial_evidence`, `conflicting_evidence`, `insufficient_evidence`) plus `status` (`completed`, `abstained`, `failed`). Partial citation rejection downgrades `answered` → `partial_evidence`. Relevant detected conflicts force `conflicting_evidence` and append conflict summaries/advisory notes if the model omitted either side (`UNRESOLVED_CONTRADICTION_DETECTED`).
- **Where Implemented:** `backend/app/guardrails/output/validator.py`, `backend/app/rag/generation/schemas.py`.
- **When Triggered:** Surfaced in `PatientQueryResponse.evidence_status`, `limitations`, and `guardrail_flags`, rendered visually in the React UI (`AssistantPage.tsx`).
- **Implementation Status & Limitations:** **Fully implemented.**

### 15. Error Handling & Model-Unavailable Handling
- **Risk Addressed:** Unhandled 500 crashes or leaked stack traces when PostgreSQL, MinIO, Redis, ChromaDB, or Ollama goes down.
- **How It Works:**
  - `ModelTimeoutError` → `504 MODEL_TIMEOUT`; `ModelUnavailableError` → `503 MODEL_UNAVAILABLE` (preserving retrieved chunk/structured IDs on a `failed` `AiResponse` record).
  - ChromaDB/embedding failure during hybrid retrieval degrades gracefully to `SparseBM25Retriever` with `"vector_retrieval_unavailable"` warning.
  - All exceptions pass through `app/core/exceptions.py`, returning the sanitized `{"error": {"code", "message", "request_id", "details"}}` envelope.
  - `GET /api/v1/health/dependencies` reports granular `ready` / `degraded` / `not_ready` states.
- **Where Implemented:** `backend/app/core/exceptions.py`, `backend/app/services/rag_generation_service.py`, `backend/app/rag/retrieval/hybrid.py`, `backend/app/api/routes/health.py`.
- **When Triggered:** Clean JSON error envelope with `X-Request-ID`, zero stack traces.
- **Implementation Status & Limitations:** **Fully implemented.**

### 16. Auditability & Observability
- **Risk Addressed:** Lack of traceability for who queried what patient data, what evidence was retrieved, which model/prompt version generated the answer, and which citations were verified.
- **How It Works:** Every RAG query persists immutable-style records in PostgreSQL (`ai_queries` with `question_sha256`, `retrieval_runs` with `retriever_version`, `filters_json`, `retrieval_ms`, `ai_responses` with `model_id`, `model_revision`, `prompt_version`, `status`, `evidence_status`, and `ai_citations` with `quote_hash`, `verified`). `MetricsRegistry` exposes `/api/v1/metrics`.
- **Where Implemented:** `backend/app/models/rag.py`, `backend/app/services/rag_generation_service.py`, `backend/app/core/metrics.py`, `backend/app/core/logging.py`.
- **When Triggered:** Executed automatically on every query and HTTP request.
- **Implementation Status & Limitations:** **Implemented for RAG queries and HTTP metrics.** However, a general CRUD `audit_events` table and `/api/v1/audit-events` API endpoint (proposed in early design notes) are **not implemented**; `MetricsRegistry` is in-process memory only (resets on restart).
