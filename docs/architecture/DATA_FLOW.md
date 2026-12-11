# Data Flow

This document traces the exact runtime execution flows implemented in the repository.

---

## 1. Asynchronous Document Ingestion Flow

```mermaid
sequenceDiagram
    autonumber
    participant UI as React UI / Client
    participant API as FastAPI (documents.py)
    participant Guard as validate_pdf_upload
    participant MinIO as MinIO (emr-documents)
    participant PG as PostgreSQL (emr_app + RLS)
    participant Redis as Redis / Celery
    participant W as Celery Worker (tasks.py)
    participant Ext as PyMuPDF + Tesseract OCR
    participant Chk as StructureAwareChunker + Embedder
    participant Chroma as ChromaDB

    UI->>API: POST /api/v1/patients/{patient_id}/documents (multipart PDF)
    API->>API: require_document_upload (JWT + active membership + role)
    API->>API: Stream upload up to MAX_UPLOAD_SIZE_BYTES (+1 overflow guard)
    API->>PG: Verify patient belongs to principal.hospital_id (else 404)
    API->>Guard: Check non-empty, size, .pdf, MIME, %PDF- header, non-encrypted, page_count <= MAX_PDF_PAGES
    Guard-->>API: ValidatedPdf (sha256, page_count, sanitized display_name)
    API->>PG: Check duplicate sha256 for (hospital_id, patient_id) (else 409)
    API->>MinIO: put_object(tenants/{hid}/patients/{pid}/documents/{did}/v1/{uuid}.pdf)
    API->>PG: Insert Document, DocumentVersion (queued), ProcessingJob (queued) & commit
    Note over API,MinIO: If DB commit fails, MinIO object is deleted
    API->>Redis: Enqueue ingest_document_version(hospital_id, job_id)
    API-->>UI: 202 Accepted (document_id, document_version_id, processing_job_id, queued)

    Redis->>W: Deliver ingest_document_version
    W->>PG: Mark ProcessingJob=running, DocumentVersion=processing
    W->>MinIO: get_object(object_key)
    W->>Ext: extract_pages(pdf_bytes, expected_page_count)
    loop Each PDF Page
        Ext->>Ext: PyMuPDF page.get_text("text") + normalize
        alt chars < OCR_MIN_CHAR_THRESHOLD (40) or >15% replacement chars
            Ext->>Ext: Render PNG at OCR_DPI (200) & run Tesseract OCR
        end
    end
    W->>PG: Upsert DocumentPage rows, set Version=extracted, Job=completed
    W->>Redis: Chain chunk_and_embed_document_version -> index_document_version

    Redis->>W: Deliver chunk_and_embed_document_version
    W->>Chk: StructureAwareChunker.chunk_pages() + SentenceTransformer.embed_texts()
    W->>PG: Idempotently upsert DocumentChunk + DocumentChunkPage rows

    Redis->>W: Deliver index_document_version
    W->>PG: Load DocumentChunk rows for version
    W->>Chk: Recompute/encode vectors via EmbeddingAdapterProtocol
    W->>Chroma: upsert_chunks(ids=chunk_id, embeddings, scalar metadata only)
    W->>PG: Update chunk embedding_* columns & Version=indexed
```

---

## 2. End-to-End RAG Query Execution Flow

```mermaid
sequenceDiagram
    autonumber
    participant UI as React Assistant
    participant API as FastAPI (queries.py)
    participant Auth as Auth + Patient AuthZ
    participant Guard as Input Guard & Rewriter
    participant Plan as plan_patient_query
    participant Ret as Hybrid / BM25 / Chroma
    participant PG as PostgreSQL (RLS)
    participant Ctx as Context & Conflict Engine
    participant GW as ModelGatewayProtocol
    participant Val as CitationResolver & OutputGuard

    UI->>API: POST /api/v1/patients/{patient_id}/queries
    API->>Auth: require_clinical_read (JWT + hospital + role)
    API->>Guard: validate_query_input(question)
    API->>Auth: require_authorized_patient(hospital_id, patient_id)
    Auth->>PG: SELECT patient WHERE hospital_id & id (404 if missing)
    API->>Guard: rewrite_medical_query(question, history)
    alt Ambiguous anaphor with no entity
        API->>PG: Persist AiQuery, RetrievalRun, AiResponse (abstained)
        API-->>UI: 200 OK (clarification_required=true, status=abstained)
    end
    API->>Plan: Classify task_type (8 types) + extract search_terms
    alt task_type == "demographic_lookup"
        API->>PG: Fetch Patient structured record
        API->>API: _build_deterministic_demographic_draft() (No LLM)
    else Clinical / Document Query
        API->>PG: StructuredRetriever.retrieve() (if include_structured_records)
        API->>Ret: Hybrid or Parent-Child retrieval (original & rewritten dual_rrf)
        Ret->>PG: SparseBM25Retriever (active patient chunks, max 500)
        Ret->>Ret: ChromaVectorIndex.query_patient_chunks()
        Ret->>PG: VectorIndexService.revalidate_candidates() + fetch canonical text
        Ret->>Ret: RRF fusion -> Temporal annotation/selection -> Optional CrossEncoder rerank
        Ret->>Ctx: detect_bundle_conflicts() + filter_relevant_conflicts()
        alt No structured_records and no evidence_chunks
            API->>PG: Persist AiResponse (abstained, insufficient_evidence)
            API-->>UI: 200 OK (status=abstained)
        end
        API->>Ctx: assemble_rag_context(bundle, max_context_chars)
        API->>GW: generate(GROUNDED_SYSTEM_PROMPT + user prompt + JSON schema)
        GW-->>API: DraftGenerationOutput (validated strictly)
    end
    API->>Val: ServerCitationResolver.resolve_and_verify() + verify_structured_references()
    API->>Val: validate_generated_output() (scope, leakage, numeric support, conflicts)
    API->>PG: Persist AiResponse + verified AiCitation rows
    API-->>UI: 200 OK (PatientQueryResponse)
```

---

## 3. Clinical Chart & SOAP Note Flow

1. Clinician signs in via `POST /api/v1/auth/login` → backend verifies Argon2id/scrypt hash, checks active `UserHospitalMembership`, resolves roles under RLS, and issues an HS256 JWT stored in browser `sessionStorage`.
2. Clinician views/creates patients (`/api/v1/patients`), schedules appointments (`/api/v1/patients/{id}/appointments`), logs encounters (`/api/v1/patients/{id}/encounters`), and authors SOAP notes with structured vitals (`POST /api/v1/patients/{id}/clinical-notes`, `PATCH /api/v1/clinical-notes/{note_id}`).
3. If `encounter_id` is omitted on SOAP note creation, `ClinicalRecordService.create_clinical_note` automatically creates a linked `Encounter` (`status="finished"` if note is `final`, else `"in_progress"`).
4. Once a SOAP note is finalized (`status="final"`), `ClinicalNote` becomes immutable (`409 STATE_CONFLICT` on subsequent `PATCH`). AI-generated RAG answers are persisted separately in `ai_responses` and are **never** written to `clinical_notes`.
