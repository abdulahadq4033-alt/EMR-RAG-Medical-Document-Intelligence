# Chunking and Embeddings

## 1. Structure-Aware Chunking (`StructureAwareChunker`)

`StructureAwareChunker` (`backend/app/processing/chunking/chunker.py`) segments extracted `DocumentPage` texts into deterministic, provenance-linked `StructuredChunk` objects configured by:

- `CHUNKER_VERSION`: `v1`
- `CHUNK_MAX_CHARS`: `1200` (valid range `200`–`8000`)
- `CHUNK_OVERLAP_CHARS`: `150` (must be strictly `< CHUNK_MAX_CHARS`)
- `CHUNK_PRESERVE_PAGE_BOUNDARIES`: `true` (when `true`, flushes buffer before starting segments from a new page, preventing cross-page chunk mixing while still recording exact spans in `document_chunk_pages`)

### Segmentation Rules (`_segment_page`)
Each page is parsed line-by-line into three segment types:
1. **Headings (`_is_heading_line`):**
   - Markdown headings (`^#{1,4}\s+(.+)$`)
   - Short ALL-CAPS lines (`<= 80` chars, containing letters, no trailing period, not multi-column table text)
   - Colon headings (`^[A-Z][A-Za-z0-9 /&()-]{2,55}:$`)
   - Active headings are tracked as `section_heading` on subsequent chunks and trigger an early flush if the current buffer already exceeds `35%` of `max_chars`.
2. **Tables (`_is_table_line` & `_split_table_preserving_header`):**
   - Detected via pipe delimiters (`|`), tabs (`\t`), or multi-column spacing (`\S {2,}\S`) spanning `>= 2` lines (or single pipe/tab lines).
   - If a table exceeds `max_chars`, `_split_table_preserving_header` splits strictly on row boundaries and **repeats the header row** (and markdown separator row if present) on every resulting piece. Overlap is disabled (`_build_overlap_segment` returns `None`) when the trailing segment is a table so half-rows are never duplicated.
3. **Paragraphs (`_split_oversized_text`):**
   - Contiguous non-heading, non-table lines are grouped into paragraphs.
   - Oversized paragraphs split preferentially on `\n`, `. `, `; `, or word spaces with `overlap_chars` overlap aligned to word boundaries.

---

## 2. Chunk Provenance & Deterministic Metadata Extraction

`DocumentChunkingService` (`backend/app/services/chunking_service.py`) persists chunks idempotently to `document_chunks` and `document_chunk_pages`:
- **Page-Span Provenance:** Every chunk records `page_start`, `page_end`, `char_offset_start`, `char_offset_end`, `text_sha256`, and per-page spans in `document_chunk_pages` (`document_page_id`, `page_number`, `char_offset_start`, `char_offset_end`).
- **Contextual Metadata (`metadata_extractor.py`):** `extract_chunk_contextual_metadata` populates `chunk_metadata` JSONB deterministically with:
  - `has_table` and `table_context_complete` (from `validate_table_row_completeness`)
  - `extraction_methods` (`native_text`, `ocr`) and `quality_warnings`
  - `medical_entities`: canonical entities detected by `extract_medical_entities` plus parsed table test labels
  - Typed clinical dates (`extract_typed_clinical_dates`): `report_date`, `encounter_date`, `measurement_date`, `medication_start_date`, `medication_end_date` (strictly sourced from explicit labeled date patterns or table date columns—never guessed)
  - `parent_document_id`, `document_version_id`, `page_numbers`, `section_heading`

---

## 3. Embedding Architecture (`backend/app/rag/embeddings/adapter.py`)

### Why Embeddings Are Isolated from the LLM
Medical generation models (like MedGemma 2 E4B) are autoregressive decoders optimized for instruction-following, not dense semantic retrieval. Isolating embeddings behind `EmbeddingAdapterProtocol` ensures:
- Embedding vectors remain low-dimensional (`384`) and fast on CPU without competing for 4 GB GPU VRAM.
- Generation models can be upgraded independently without forcing a vector index rebuild.
- Collection names in ChromaDB encode `{prefix}_{model_id}_{dimension}` so incompatible embedding models never mix in the same vector space.

### Implemented Adapters
1. **`SentenceTransformerEmbeddingAdapter` (Production Runtime):**
   - Configured via `EMBEDDING_MODEL_ID` (`BAAI/bge-small-en-v1.5` default in `config.py`; `sentence-transformers/all-MiniLM-L6-v2` in `.env.example`), `EMBEDDING_MODEL_REVISION=main`, `EMBEDDING_DIMENSION=384`, `EMBEDDING_BATCH_SIZE=32`, `EMBEDDING_LOCAL_FILES_ONLY=true`.
   - Applies `preprocess_for_embedding` (whitespace normalization, `EMBEDDING_PREPROCESSING_VERSION=v1`).
   - Lazily loads and caches the `SentenceTransformer` model in `_EMBEDDING_MODEL_CACHE` (thread-safe via `_EMBEDDING_CACHE_LOCK`), computes L2-normalized embeddings (`normalize_embeddings=True`), and validates vector dimensionality on every batch (`EmbeddingError` on mismatch).
2. **`DeterministicHashEmbeddingAdapter` (Testing & Offline Evaluation Only):**
   - Produces deterministic L2-normalized unit vectors (`deterministic-hash-v1`) using counter-mode SHA-256 digests (`hashlib.sha256(normalized + counter.to_bytes(4, "big"))`).
   - **Used exclusively** in unit/integration tests and the evaluation CLI when `--embedder hash` is explicitly selected. It is **not** used as a silent runtime fallback in FastAPI routes or Celery workers; if the SentenceTransformer model is unavailable at runtime, `EmbeddingUnavailableError` is raised and handled cleanly (`HybridRetriever` degrades to lexical BM25 with `vector_retrieval_unavailable`, and Celery retries/fails `chunk_and_embed_document_version`).
