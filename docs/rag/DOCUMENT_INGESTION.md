# Document Ingestion Pipeline

## 1. Supported Formats & Upload Guardrails

Only **unencrypted PDF documents (`.pdf`)** are supported. Every upload (`POST /api/v1/patients/{patient_id}/documents`) passes through `validate_pdf_upload` (`backend/app/guardrails/document/validator.py`) before storage:

1. **Bounded Streaming Read:** The route reads upload bytes in 64 KiB chunks (`await file.read(65536)`), aborting immediately with `413 PAYLOAD_TOO_LARGE` if total bytes exceed `MAX_UPLOAD_SIZE_BYTES` (default `10,485,760` bytes / 10 MiB).
2. **File Validation:**
   - Rejects empty files (`400 EMPTY_FILE`).
   - Enforces `.pdf` filename extension (`415 UNSUPPORTED_MEDIA_TYPE`).
   - Enforces MIME type in `{"application/pdf", "application/x-pdf"}` (`415 UNSUPPORTED_MEDIA_TYPE`).
   - Verifies `%PDF-` magic header within the first 1024 bytes (`415 INVALID_FILE_SIGNATURE`).
   - Opens with PyMuPDF (`pymupdf.open(stream=content, filetype="pdf")`): rejects unparseable PDFs (`422 INVALID_PDF`), encrypted/password-protected PDFs (`422 ENCRYPTED_PDF_UNSUPPORTED`), 0-page PDFs (`422 INVALID_PDF`), and PDFs exceeding `MAX_PDF_PAGES` (default `50`, `413 PDF_PAGE_LIMIT_EXCEEDED`).
3. **Sanitization & Deduplication:**
   - `sanitize_display_name` strips directory prefixes (Windows/POSIX) and control characters (`[\x00-\x1f\x7f]+`), truncating to 255 characters.
   - Computes SHA-256 (`validated.sha256`); `DocumentRepository.find_version_by_patient_sha256` rejects duplicate uploads **for the same patient** with `409 DUPLICATE_DOCUMENT` (allowing identical files under different patients/tenants).
4. **Private Object Storage & DB Provenance:**
   - `MinioObjectStorage.build_object_key` generates a UUID-backed path `tenants/{hospital_id}/patients/{patient_id}/documents/{document_id}/v{version_number}/{uuid4()}.pdf` (never trusting client filenames).
   - Creates `Document`, `DocumentVersion` (`processing_status="queued"`), and `ProcessingJob` (`idempotency_key="ingest:{version_id}:v1"`, `status="queued"`).
   - If the DB transaction fails, `DocumentService` deletes the uploaded MinIO object. If Redis broker dispatch fails, the API still returns `202 Accepted` because the `ProcessingJob` is durably persisted in PostgreSQL.

---

## 2. Asynchronous Ingestion Pipeline (Celery)

```mermaid
flowchart LR
    T1["ingest_document_version\n(DocumentIngestionProcessor)"] -->|"PyMuPDF + OCR\nUpsert document_pages"| DB1[("document_pages\nversion=extracted")]
    T1 -->|"Celery chain()"| T2["chunk_and_embed_document_version\n(DocumentChunkingService)"]
    T2 -->|"StructureAwareChunker\n+ Embeddings"| DB2[("document_chunks +\ndocument_chunk_pages")]
    T2 -->|"Next in chain"| T3["index_document_version\n(VectorIndexService)"]
    T3 -->|"Upsert vectors\nversion=indexed"| Chroma[("ChromaDB")]
```

---

## 3. Page-by-Page Extraction & Selective OCR

`PdfPageExtractor` (`backend/app/processing/pdf/extractor.py`) processes each PDF page sequentially:

1. **Native Text Extraction:** Calls `page.get_text("text")` via PyMuPDF and normalizes line endings, null bytes, and excessive whitespace via `normalize_extracted_text()`.
2. **Selective OCR Trigger (`_needs_ocr`):** OCR fallback triggers per page **only** when:
   - `len(normalized_text.strip()) < OCR_MIN_CHAR_THRESHOLD` (default `40`), **or**
   - Unicode replacement characters (`\ufffd`) exceed `15%` of characters (`replacement_chars / compact_len > 0.15`).
3. **Tesseract OCR Execution (`backend/app/processing/ocr/tesseract_ocr.py`):**
   - Renders the page to PNG at `OCR_DPI` (default `200`, `alpha=False`).
   - Protects against image decompression bombs (`Image.MAX_IMAGE_PIXELS = 50_000_000`).
   - Runs `check_tesseract_availability()` (resolving `TESSERACT_CMD`, `PATH`, or standard Windows install directories `C:\Program Files\Tesseract-OCR\tesseract.exe`), verifying `--version` and `--list-langs` for `OCR_LANGUAGE` (default `eng`).
   - Executes `pytesseract.image_to_data(..., output_type=Output.DICT, timeout=30)` to extract words and compute mean OCR confidence (`0.00`–`100.00`).
4. **Quality Scoring & Warnings:**
   - `_compute_quality_score` produces a `Decimal` score in `[0.0000, 1.0000]`, penalizing low character counts, `\ufffd` ratio, and OCR confidence (`ocr_confidence / 100.0`).
   - Emits explicit `quality_warnings`: `ocr_fallback_used`, `low_ocr_confidence` (when mean confidence `< 60.00`), `empty_text`, `low_text_volume`, and `replacement_characters_detected`.
   - `DocumentIngestionProcessor._upsert_pages` writes idempotent `DocumentPage` rows keyed by `(document_version_id, page_number)`.

---

## 4. Retry Policy & Idempotency (`retry_policy.py`)

- **Idempotency:** If `job.status == "completed"` and `version.processing_status in ("extracted", "indexed")`, `DocumentIngestionProcessor` skips reprocessing cleanly (`skipped_already_completed=True`). Cancelled jobs are also skipped.
- **Transient Retries (`max_retries=3`):** `ObjectStorageError`, `OcrTimeoutError`, `EmbeddingUnavailableError`, `VectorIndexUnavailableError`, `OperationalError`/`SQLAlchemyError`, `TimeoutError`, and `ConnectionError` trigger exponential backoff (`compute_retry_countdown`: base `2.0s`, cap `60.0s`, +0–25% jitter).
- **Permanent Failures:** `PdfExtractionError`, `OcrUnavailableError`, `OcrExecutionError`, `ObjectNotFoundError`, `EmbeddingError`, `VectorIndexError`, and `PermanentProcessingError` immediately mark the `ProcessingJob` and `DocumentVersion` as `failed` with a safe `error_code` (`PDF_EXTRACTION_FAILED`, `OCR_ENGINE_UNAVAILABLE`, etc.).
