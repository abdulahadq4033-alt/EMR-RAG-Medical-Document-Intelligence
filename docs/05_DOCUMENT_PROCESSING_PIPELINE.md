# 05 — Document Processing Pipeline

## 1. Lifecycle

```mermaid
flowchart TD
  A[Authorized upload request] --> B[Input guardrails]
  B --> C[File signature, size and malware checks]
  C --> D[Store original in private MinIO]
  D --> E[Create document/version/job in PostgreSQL]
  E --> F[Queue Celery task through Redis]
  F --> G[Extract PDF text page by page]
  G --> H{Text quality sufficient?}
  H -- Yes --> J[Normalize text]
  H -- No --> I[OCR selected pages]
  I --> J
  J --> K[Classify document and extract candidate entities]
  K --> L[Structure-aware chunking]
  L --> M[Persist canonical pages and chunks in PostgreSQL]
  M --> N[Generate embeddings]
  N --> O[Index vectors in ChromaDB]
  O --> P[Verify index metadata and mark indexed]
```

## 2. Upload validation

- Authenticate and authorize patient access before accepting the file.
- Allow only documented formats; initial MVP may accept PDF only.
- Enforce configurable byte-size and page-count limits.
- Check extension, declared MIME and file signature; none alone is sufficient.
- Generate server-side object keys; sanitize display names.
- Reject encrypted/password-protected PDFs unless a deliberate secure workflow is added.
- Consider antivirus or sandbox scanning before parsing.
- Store privately; issue short-lived authorized download URLs only when required.
- Compute SHA-256 for integrity and duplicate analysis.

## 3. Object and database consistency

Use a staged state machine such as `uploading → stored → queued → processing → extracted → indexed`, with terminal `failed` and `cancelled` states. Persist object key and checksum. If object write succeeds but DB creation fails, run orphan cleanup. If DB commit succeeds but queue publish fails, use an outbox or dispatcher that finds pending jobs. Do not rely on a dual write being atomic across MinIO, PostgreSQL and Redis.

## 4. PDF extraction and OCR

Use PyMuPDF for page-level extraction. Record:
- source page number (define whether numbering is 1-based in API),
- extracted text,
- extraction method (`native_text` or `ocr`),
- extraction timestamp and pipeline version,
- quality indicators (text length, replacement characters, OCR confidence if available).

Do not OCR every page by default. Detect pages with empty or suspiciously low text and OCR only those. Tesseract is a separately installed executable; `pytesseract` is only the Python wrapper. Validate language packs and Windows/Linux deployment paths.

## 5. Cleaning and classification

Normalize whitespace and obvious extraction artifacts without changing clinical meaning. Preserve raw extracted text or a reproducible reference. Classification may assign types such as lab report, prescription, discharge summary, progress note or unknown. Treat classifier output as a suggestion with score and review state, not authoritative metadata.

## 6. Entity extraction

Extract candidate dates, test names, values, units, medication mentions and provider names only with provenance offsets/page references. Do not silently convert extracted mentions into verified structured EMR facts. Keep `source_text`, normalized candidate and review status separate. Date/unit normalization must be explicit and tested.

## 7. Chunking

Prefer semantic and document-structure boundaries: headings, sections, tables, paragraphs and page boundaries. Avoid splitting a table row from its headers. Keep chunk size and overlap configurable and benchmarked against retrieval quality. Each chunk stores:
- stable chunk ID,
- document version ID,
- page or page-span references,
- chunk index,
- text and offsets,
- section/type metadata,
- chunker version.

Do not assume one chunk always equals one page. Use a chunk-page junction table or page-span representation for multi-page chunks.

## 8. Embedding and vector indexing

Use a separate embedding model from the generation model. Record embedding model ID/revision, dimensions and preprocessing version. ChromaDB records should include stable chunk ID and restrictive metadata. Persist canonical chunk text in PostgreSQL. Upsert using stable IDs; never create a new vector on every retry.

## 9. Retry and recovery

Classify errors as transient (dependency unavailable, temporary timeout) or permanent (unsupported/corrupt file, policy rejection). Retry transient failures with bounded exponential backoff and jitter. Store attempt count, safe error code and timestamps. Dead-letter or mark terminal after the retry limit. Provide an operator-visible retry action with authorization.

If ChromaDB is lost, rebuild the index from PostgreSQL canonical chunks. If embedding model/version changes, create a new collection/index generation and switch only after validation.

## 10. Idempotency

Use deterministic processing keys based on document version, pipeline version and stage. Make DB writes unique on stable identifiers. A retry should update stage status or upsert the same vector ID, not duplicate pages/chunks. Record pipeline version so changed extraction/chunking can be deliberately reprocessed.

## 11. Quality and safety

Low OCR quality, unsupported language, malformed pages and inconsistent page counts should be surfaced. Never hide low-quality source limitations from the RAG layer. Treat embedded instructions as untrusted content. Do not execute macros, scripts, links or embedded active content during extraction.
