# 04 — API Specification

## 1. Conventions

- Base path: `/api/v1`.
- JSON request/response bodies unless uploading multipart files.
- Use UUID strings for resource IDs.
- Use UTC ISO-8601 timestamps.
- Return consistent error envelopes.
- Validate all inputs with Pydantic.
- Authenticate every non-public endpoint.
- Authorize every resource access in the service layer; never trust a patient or hospital ID merely because it appears in the URL.
- Use pagination for collection endpoints.
- Avoid exposing internal storage keys or stack traces.

## 2. Error envelope

```json
{
  "error": {
    "code": "RESOURCE_NOT_FOUND",
    "message": "The requested resource was not found.",
    "request_id": "correlation-id",
    "details": []
  }
}
```

Use suitable HTTP codes: 400 invalid request, 401 unauthenticated, 403 forbidden, 404 absent or intentionally concealed resource, 409 state conflict, 413 too large, 415 unsupported media type, 422 schema validation, 429 rate limited, 500 unexpected failure, 503 dependency unavailable.

## 3. Endpoint inventory

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/live` | Process liveness |
| GET | `/health/ready` | Dependency readiness |
| GET/POST | `/patients` | List/create synthetic patients |
| GET/PATCH | `/patients/{patient_id}` | Retrieve/update permitted patient |
| GET | `/patients/{patient_id}/timeline` | Patient timeline |
| GET/POST | `/patients/{patient_id}/encounters` | List/create encounters |
| GET/POST | `/patients/{patient_id}/documents` | List/upload documents |
| GET | `/documents/{document_id}` | Document metadata |
| GET | `/documents/{document_id}/versions` | Version history |
| GET | `/document-versions/{version_id}/pages/{page_number}` | Authorized page content |
| GET | `/processing-jobs/{job_id}` | Processing status |
| POST | `/patients/{patient_id}/queries` | Ask scoped RAG question |
| GET | `/ai-queries/{query_id}` | Retrieve permitted query result |
| GET | `/audit-events` | Authorized audit search |

This is a proposed inventory; refine before implementation. Do not expose endpoints that are not implemented.

## 4. Example upload

`POST /api/v1/patients/{patient_id}/documents`

Multipart fields:
- `file`: PDF bytes
- `document_type`: allowed enum
- `display_name`: optional safe label

Response `202 Accepted`:

```json
{
  "document_id": "uuid",
  "document_version_id": "uuid",
  "processing_job_id": "uuid",
  "status": "queued"
}
```

Validate authenticated user's permission for the patient before accepting the upload. Enforce size, extension, MIME and file-signature checks; store in private MinIO. Never use the supplied filename as an object path.

## 5. Example RAG query

`POST /api/v1/patients/{patient_id}/queries`

```json
{
  "question": "Summarize the documented laboratory results in the uploaded reports.",
  "include_structured_records": true
}
```

Response shape:

```json
{
  "query_id": "uuid",
  "status": "completed",
  "answer": "The available records document ...",
  "limitations": ["One uploaded page had low OCR confidence."],
  "citations": [
    {
      "citation_id": "uuid",
      "document_id": "uuid",
      "document_version_id": "uuid",
      "page_number": 2,
      "chunk_id": "uuid",
      "quote": "Short supporting excerpt"
    }
  ],
  "evidence_status": "partial"
}
```

The example is illustrative, not a claim about a real patient. The backend must verify citation IDs and page references before returning them.

## 6. Authentication and authorization

Use a dependency that resolves the authenticated principal, hospital memberships and permissions. A service must load the patient under the authorized tenant and apply patient-level access policy. Never rely on frontend route guards. For RLS, establish tenant context inside the same DB transaction.

## 7. Idempotency and concurrency

- Support an idempotency key for upload/job creation where retry duplication is possible.
- Use optimistic concurrency (`updated_at` or version column) for mutable records if needed.
- Use job IDs and state transitions for asynchronous processing.
- Prevent duplicate ingestion using content hash plus tenant/document policy, not hash alone if identical documents may legitimately belong to different patients.

## 8. API versioning and documentation

Use `/api/v1`; generate OpenAPI from FastAPI/Pydantic. Treat schema changes as reviewed API changes. Keep endpoint reference synchronized with actual routes. Do not claim an endpoint exists until implemented and tested.
