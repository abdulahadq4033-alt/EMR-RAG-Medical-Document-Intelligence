# Ingestion Pipeline

See `../05_DOCUMENT_PROCESSING_PIPELINE.md`. Ingestion stages must be versioned and idempotent. Preserve original object checksum, page-level extraction method, OCR quality, chunker version and embedding model version. Canonical page and chunk content belongs in PostgreSQL; vectors are derived.
