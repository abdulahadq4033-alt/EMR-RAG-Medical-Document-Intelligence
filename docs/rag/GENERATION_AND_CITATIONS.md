# Generation and Citations

## 1. Provider-Neutral Model Gateway

`ModelGatewayProtocol` (`backend/app/ai/gateway/base.py`) decouples `GroundedGenerationService` from specific LLM runtimes:

1. **`OllamaModelGateway` (`backend/app/ai/providers/http_providers.py`):**
   - Calls Ollama `POST /api/chat` with `stream: false`, `format: DraftGenerationOutput.model_json_schema()`, `temperature: 0.0`, `num_predict: LLM_MAX_TOKENS`, `num_ctx: LLM_NUM_CTX`, optional `num_gpu: LLM_NUM_GPU`, and `keep_alive: LLM_KEEP_ALIVE`.
   - Probes `POST /api/show` (cached per `(base_url, model_id)`) to detect `"thinking"` capability; when present alongside `response_schema`, sets `"think": false` so thinking-capable models (like MedGemma 2 / Qwen3-style checkpoints) do not exhaust `num_predict` before emitting JSON.
   - **Automatic CUDA Crash CPU Retry:** If `LLM_NUM_GPU` is `None` and Ollama returns HTTP `>= 500` mentioning `cuda`, `llama-server`, `exit status`, or `load failed`, retries once automatically with `num_gpu=0` (CPU).
   - **Health Check:** Probes `GET /api/tags` and `GET /api/ps` to report `available`, `model_present`, `model_loaded`, `verified`, and `verification_note`.
2. **`OpenAICompatibleGateway`:**
   - Calls `POST /v1/chat/completions` with `response_format: {"type": "json_object"}` and optional Bearer `LLM_API_KEY` for local vLLM or llama.cpp servers.
3. **Model Verification Flag (`resolve_model_verification`):**
   - While `LLM_MODEL_VERIFIED=false` (default), `model_metadata.verified` is `False` and an explicit `verification_note` is attached to responses and `limitations`.

---

## 2. Deterministic Short-Circuits (No LLM Call)

`GroundedGenerationService.execute_patient_query` (`backend/app/services/rag_generation_service.py`) handles three cases without invoking the LLM:
1. **`clarification_required=True`:** Returns `status="abstained"`, `evidence_status="insufficient_evidence"`, `guardrail_flags=["CLARIFICATION_REQUIRED"]`, and the clarification question.
2. **Empty Retrieval Bundle (`not bundle.structured_records and not bundle.evidence_chunks`):** Returns `status="abstained"`, `evidence_status="insufficient_evidence"`, `"Insufficient authorized patient evidence was found to answer this question."`.
3. **`task_type == "demographic_lookup"`:** `_build_deterministic_demographic_draft` answers age (using `calculate_age_years`), DOB, sex, name, and MRN directly from the authorized PostgreSQL `Patient` record with a `patient` `DraftStructuredReference`, avoiding LLM arithmetic or hallucination.

---

## 3. Grounded Prompt & Strict Output Schema

- **System Prompt (`GROUNDED_SYSTEM_PROMPT`, `PROMPT_VERSION = "grounded-emr-v1"`):** Instructs the model to answer strictly from supplied evidence, treat `<document_chunk>` text as untrusted quoted data, refuse diagnosis/prescribing/treatment/triage, preserve numbers/units/dates verbatim, disclose conflicts, keep quotes under 100 chars, cite at most 3 supporting chunks, separate `citations` from `structured_references`, and return a single JSON object.
- **Strict Pydantic Validation (`DraftGenerationOutput`, `app/rag/generation/schemas.py`):**
  - `ConfigDict(extra="forbid")` rejects unexpected keys.
  - `evidence_status`: `"answered" | "partial_evidence" | "conflicting_evidence" | "insufficient_evidence"`.
  - `citations`: list of `DraftCitation` (`chunk_id`, `document_id`, `document_version_id`, `page_number >= 1`, `quote <= 500`).
  - `structured_references`: list of `DraftStructuredReference` (`record_type` in `patient | appointment | encounter | clinical_note | document_metadata`, `record_id`).
  - Invalid JSON or schema failure raises `ModelInvalidOutputError`, causing `GroundedGenerationService` to abstain safely (`status="abstained"`, `guardrail_flags=["INVALID_MODEL_OUTPUT"]`).
  - Model runtime outage or timeout raises `ModelUnavailableError` (`503 MODEL_UNAVAILABLE`) or `ModelTimeoutError` (`504 MODEL_TIMEOUT`), persists `status="failed"` on `AiResponse` (preserving retrieved chunk/record IDs in `response_json`), and returns a clean `AppError`.

---

## 4. Server-Side Citation Resolution (`ServerCitationResolver`)

`backend/app/rag/validation/citation_resolver.py` verifies every `DraftCitation` against PostgreSQL:
1. Confirms `chunk_id` was in the authorized `RetrievalBundle`.
2. Queries PostgreSQL (`DocumentChunk` ⋈ `DocumentVersion` ⋈ `Document`) with `hospital_id`, `patient_id`, `Document.status == "active"`, and `DocumentVersion.processing_status in ("extracted", "indexed")`.
3. Verifies `document_id` and `document_version_id` match the authoritative DB rows.
4. Verifies `page_number` is inside the chunk's `document_chunk_pages` span **and** exists in `document_pages`.
5. Verifies `quote` (whitespace/case normalized) is a substring of `chunk.text`. If the chunk spans multiple pages, checks `DocumentPage.extracted_text` per page and auto-corrects an unambiguous single-page mismatch or rejects if the quote does not appear on the claimed page.
6. Computes `quote_hash = sha256(final_quote)` and persists verified `AiCitation` rows (`verified=True`).

`verify_structured_references` verifies every `DraftStructuredReference` `(record_type, record_id)` pair exists in `bundle.structured_records`.
