# Error Handling

All API errors are normalized by centralized exception handlers in `backend/app/core/exceptions.py` into a single JSON envelope without stack traces, database URLs, or internal storage keys.

---

## 1. Standard Error Envelope

```json
{
  "error": {
    "code": "RESOURCE_NOT_FOUND",
    "message": "Patient record was not found.",
    "request_id": "e17f9c42-9c83-4e20-b6f8-0a91b2c3d4e5",
    "details": []
  }
}
```

Every error response also includes security headers (`X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`).

---

## 2. Implemented Error Codes & HTTP Status Mappings

| HTTP Status | Error `code` | Trigger Conditions |
|---|---|---|
| `400` | `INVALID_QUERY` | Query shorter than 3 chars or longer than 2000 chars |
| `400` | `UNSUPPORTED_CLINICAL_TASK` | Query asks for diagnosis, prescribing, treatment recommendation, or emergency triage |
| `400` | `QUERY_POLICY_VIOLATION` | Query matches prompt-injection / RLS-bypass phrasing |
| `400` | `EMPTY_FILE` | Uploaded file has 0 bytes |
| `401` | `UNAUTHENTICATED` | Missing, malformed, invalid-signature, or expired Bearer JWT; invalid login credentials |
| `403` | `FORBIDDEN` | Inactive user/hospital/membership or insufficient RBAC role (`auditor` on clinical endpoints, `nurse` on PDF upload) |
| `404` | `RESOURCE_NOT_FOUND` | Non-existent OR cross-tenant patient, document, version, page, job, clinical note, or AI query (concealment) |
| `409` | `STATE_CONFLICT` | Duplicate patient MRN within hospital; `PATCH` on a finalized (`status="final"`) SOAP note |
| `409` | `DUPLICATE_DOCUMENT` | Identical PDF SHA-256 already exists for the same patient |
| `413` | `PAYLOAD_TOO_LARGE` | PDF upload exceeds `MAX_UPLOAD_SIZE_BYTES` (`10 MiB`) |
| `413` | `PDF_PAGE_LIMIT_EXCEEDED` | PDF exceeds `MAX_PDF_PAGES` (`50`) |
| `415` | `UNSUPPORTED_MEDIA_TYPE` | Non-`.pdf` extension or non-PDF MIME type |
| `415` | `INVALID_FILE_SIGNATURE` | Missing `%PDF-` header in first 1024 bytes |
| `422` | `VALIDATION_ERROR` | Pydantic schema / query param validation error (populates `details` with `loc`, `msg`, `type`) |
| `422` | `INVALID_PDF` / `ENCRYPTED_PDF_UNSUPPORTED` | Corrupted, 0-page, or encrypted/password-protected PDF |
| `429` | `RATE_LIMITED` | Exceeded `LOGIN_RATE_LIMIT_MAX_ATTEMPTS` (`10` per `60s` per IP+email) |
| `500` | `INTERNAL_SERVER_ERROR` | Unhandled server exception (logs `error_type` & `request_id` only) |
| `503` | `DEPENDENCY_UNAVAILABLE` | MinIO object storage unavailable; `/health/ready` or `/health/dependencies` DB down |
| `503` | `AUTH_NOT_CONFIGURED` | `JWT_SECRET_KEY` missing or invalid during login |
| `503` | `MODEL_UNAVAILABLE` | Local LLM runtime unreachable or returned HTTP error (`retrieval_preserved=true` saved on `AiResponse`) |
| `504` | `MODEL_TIMEOUT` | Local LLM generation exceeded `LLM_TIMEOUT_SECONDS` (`retrieval_preserved=true` saved on `AiResponse`) |

---

## 3. Graceful Degradation vs. Hard Errors

- **ChromaDB or Embedding Outage During Query:** `HybridRetriever` catches `EmbeddingError` / `VectorIndexUnavailableError`, degrades to PostgreSQL `SparseBM25Retriever` only, and surfaces `"vector_retrieval_unavailable"` in `warnings` / `limitations` instead of failing the request.
- **Reranker Outage:** `rerank_evidence_chunks` catches `RerankerError`, preserves pre-rerank RRF order, and surfaces `"reranker_unavailable"`.
- **LLM Outage / Timeout:** Retrieval metadata (`retrieved_chunk_ids`, `structured_references`) is preserved on a `status="failed"` `AiResponse` row before returning `503 MODEL_UNAVAILABLE` or `504 MODEL_TIMEOUT`.
- **Invalid LLM Output JSON:** Handled internally as `status="abstained"` (`200 OK`, `guardrail_flags=["INVALID_MODEL_OUTPUT"]`) rather than crashing the endpoint.
