# Data Privacy and PHI Handling

## 1. Synthetic-Data-Only Policy

This repository is built and tested exclusively with **synthetic patient data** (e.g., `SYNTH-HOSP-A`, `SYNTH-HOSP-B`, `@emr-seed.invalid` accounts, and synthetic evaluation corpora in `backend/eval/datasets/v1`–`v4`). No real Protected Health Information (PHI) may be stored in fixtures, `.env`, logs, screenshots, or Git history.

---

## 2. Redacted Structured Logging (`backend/app/core/logging.py`)

`JsonFormatter` enforces structured single-line JSON logs while scrubbing credentials and synthetic PHI/clinical text from `extra` fields and messages:

- **Key-Fragment Redaction (`SENSITIVE_KEY_FRAGMENTS`, 41 fragments):**
  - *Credentials/Secrets:* `password`, `passwd`, `secret`, `token`, `authorization`, `api_key`, `credential`, `access_key`, `secret_key`, `database_url`, `dsn`, `broker_url`, `result_backend`, `jwt`.
  - *Patient Identifiers:* `medical_record_number`, `mrn`, `first_name`, `last_name`, `full_name`, `patient_name`, `date_of_birth`, `dob`, `email`, `phone`, `address`, `ssn`.
  - *Clinical & RAG Text:* `extracted_text`, `chunk_text`, `raw_text`, `note_body`, `subjective`, `objective`, `assessment`, `plan`, `chief_complaint`, `question_text`, `question`, `answer_text`, `answer`, `quote_text`, `quote`, `prompt`, `formatted_context`, `clinical_content`.
  - Any `extra` key matching these fragments (recursively across dicts/lists) is replaced with `"[REDACTED]"`.
- **Pattern Scrubbing (`redact_message_text`):** Scrubs URL passwords (`scheme://user:pass@host`), `Bearer ...` headers, compact JWTs (`eyJ...`), and `password=...` / `token:...` key-value pairs from log messages.
- **Safe Exception Logging:** Records `exception_type` only (`exc_info[0].__name__`), avoiding unredacted stack-frame local variables in JSON logs.

---

## 3. Low-Cardinality Metrics (`backend/app/core/metrics.py`)

`MetricsRegistry` records operational counters and latency histograms using route templates (`_resolve_route_label`: e.g., `/api/v1/patients/{patient_id}/queries`), HTTP status classes (`2xx`, `4xx`, `5xx`), provider names, and error codes—never patient IDs, hospital IDs, MRNs, or query text.

---

## 4. Storage, Transport & Browser Boundaries

- **Private MinIO Bucket (`emr-documents`):** Objects are stored with UUID-based keys (`tenants/{hospital_id}/patients/{patient_id}/documents/{document_id}/v{version}/{uuid4()}.pdf`). `DocumentVersionResponse` never exposes `object_key`.
- **Sandboxed PDF Streaming:** `GET /api/v1/document-versions/{version_id}/content` streams PDF bytes through the authorized FastAPI backend with `Content-Disposition: inline`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox`, `Cache-Control: no-store`, and `Pragma: no-cache`.
- **API Security Headers:** `security_and_correlation_middleware` applies `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on `/api/v1/*`.
- **Frontend Session Handling (`AuthContext.tsx`):** Stores only the Bearer JWT in `window.sessionStorage` (cleared on logout or `401`) and never persists patient charts, PDFs, or RAG answers to `localStorage`.
