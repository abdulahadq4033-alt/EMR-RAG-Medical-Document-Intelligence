# Request and Response Formats

All JSON endpoints use `application/json`, UUID strings, and UTC ISO-8601 timestamps. Most input schemas enforce `ConfigDict(extra="forbid")`, rejecting unknown fields with `422 VALIDATION_ERROR`.

---

## 1. Authentication

### `POST /api/v1/auth/login`
**Request (`LoginRequest`):**
```json
{
  "email": "synthetic.doctor.north@emr-seed.invalid",
  "password": "your-local-seed-password",
  "hospital_code": "SYNTH-HOSP-A"
}
```
**Response (`200 OK`, `LoginResponse`):**
```json
{
  "user": {
    "id": "uuid",
    "email": "synthetic.doctor.north@emr-seed.invalid",
    "status": "active"
  },
  "hospital": {
    "id": "uuid",
    "code": "SYNTH-HOSP-A",
    "name": "Synthetic General Hospital North"
  },
  "roles": ["doctor"],
  "access_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 3600
}
```

---

## 2. Patients, Encounters & SOAP Clinical Notes

### `POST /api/v1/patients` (`PatientCreate`)
- `medical_record_number` (`2..64` chars), `first_name` (`1..120`), `last_name` (`1..120`), `date_of_birth` (`YYYY-MM-DD`), `sex` (`"female" | "male" | "other" | "unknown"`).

### `POST /api/v1/patients/{patient_id}/clinical-notes` (`ClinicalNoteCreate`)
```json
{
  "encounter_id": null,
  "encounter_type": "outpatient",
  "note_type": "soap",
  "status": "final",
  "subjective": "Follow-up for fasting glucose review.",
  "objective": "Alert, oriented.",
  "vitals": {
    "systolic_bp_mmhg": 124,
    "diastolic_bp_mmhg": 78,
    "heart_rate_bpm": 72,
    "spo2_percent": 98
  },
  "assessment": "Stable glycemic follow-up.",
  "plan": "Continue monitoring and follow-up in 3 months."
}
```
- `status: "final"` requires non-empty `subjective`, `assessment`, and `plan`.
- `vitals` fields are range-validated (`systolic_bp_mmhg`: `40..300`, `diastolic_bp_mmhg`: `20..200`, `heart_rate_bpm`: `20..260`, `respiratory_rate_bpm`: `4..80`, `temperature_c`: `30.0..45.0`, `spo2_percent`: `40..100`, `height_cm`: `20.0..280.0`, `weight_kg`: `0.5..400.0`).

---

## 3. Document Upload (`POST /api/v1/patients/{patient_id}/documents`)

**Multipart Form Fields:**
- `file`: PDF binary (`.pdf`, `application/pdf`, `<= MAX_UPLOAD_SIZE_BYTES`)
- `document_type`: `"lab_report" | "prescription" | "discharge_summary" | "progress_note" | "imaging_report" | "other"`
- `display_name`: optional string (`<= 255` chars)

**Response (`202 Accepted`, `DocumentUploadResponse`):**
```json
{
  "document_id": "uuid",
  "document_version_id": "uuid",
  "processing_job_id": "uuid",
  "status": "queued"
}
```

---

## 4. Patient Retrieval (`POST /api/v1/patients/{patient_id}/retrieve`)

**Request (`RetrievalRequest`):**
```json
{
  "question": "What was the latest HbA1c?",
  "include_structured_records": true,
  "top_k": 8,
  "document_id": null,
  "conversation_history": [],
  "encounter_id": null
}
```
**Response (`200 OK`, `RetrievalResponse`):** Returns `hospital_id`, `patient_id`, `task_type`, `retriever_version` (`hybrid-bm25-rrf-v2` or `parent-child-hybrid-rrf-v1`), `search_terms`, `structured_records`, `evidence_chunks` (including `vector_score`, `lexical_score`, `rrf_score`, `rerank_score`, `retrieval_sources`, `extraction_methods`, `quality_warnings`), `warnings`, `retrieval_ms`, `clarification_required`, `rewrite_metadata`, and `reranked`.

---

## 5. Grounded RAG Query (`POST /api/v1/patients/{patient_id}/queries`)

**Request (`PatientQueryRequest`):**
```json
{
  "question": "Summarize documented HbA1c results with dates.",
  "include_structured_records": true,
  "top_k": 8,
  "conversation_history": [],
  "encounter_id": null
}
```
**Response (`200 OK`, `PatientQueryResponse`):**
```json
{
  "query_id": "uuid",
  "response_id": "uuid",
  "patient_id": "uuid",
  "status": "completed",
  "evidence_status": "answered",
  "answer": "Documented HbA1c was 6.8% on 2026-10-12.",
  "limitations": [
    "MedGemma 2 E4B is unverified until runtime, license, and hardware checks are completed."
  ],
  "citations": [
    {
      "chunk_id": "uuid",
      "document_id": "uuid",
      "document_version_id": "uuid",
      "page_number": 1,
      "quote": "HbA1c: 6.8%",
      "verified": true
    }
  ],
  "structured_references": [],
  "model_metadata": {
    "provider": "ollama",
    "model_id": "medgemma2:e4b-q4_K_M",
    "model_revision": "e4b-q4_K_M",
    "runtime": "ollama",
    "prompt_version": "grounded-emr-v1",
    "verified": false,
    "verification_note": "MedGemma 2 E4B is unverified until runtime, license, and hardware checks are completed."
  },
  "guardrail_flags": [],
  "clarification_required": false,
  "rewrite_metadata": {
    "original_query": "Summarize documented HbA1c results with dates.",
    "rewritten_query": "Summarize documented HbA1c results with dates.",
    "rewrite_mode": "deterministic",
    "clarification_required": false
  }
}
```
*(Note: `GET /api/v1/ai-queries/{query_id}` reconstructs `PatientQueryResponse` from persisted DB tables, so `citations[].document_id` is `null` and `model_metadata.provider` / `runtime` report `"configured"` / `"recorded"`.)*
