# Evidence Validation

Evidence validation guarantees that every factual answer returned by `/api/v1/patients/{patient_id}/queries` is backed by server-verified PostgreSQL records and/or document chunks, with conflicts and uncertainties surfaced explicitly.

---

## 1. Citation Verification (`ServerCitationResolver`)

Implemented in `backend/app/rag/validation/citation_resolver.py`:

| Check | Description | Failure Handling |
|---|---|---|
| **Bundle Containment** | `cite.chunk_id` must belong to `bundle.evidence_chunks` for the current request | Citation rejected (`rejected_count += 1`) |
| **PostgreSQL Ownership & Lifecycle** | Joins `DocumentChunk` → `DocumentVersion` → `Document` under `app.current_hospital_id`, requiring matching `hospital_id`, `patient_id`, `Document.status == "active"`, and `DocumentVersion.processing_status in ("extracted", "indexed")` | Citation rejected |
| **Document & Version Match** | `cite.document_id == document.id` and `cite.document_version_id == version.id` | Citation rejected |
| **Page Span & Existence** | `cite.page_number` must exist in the chunk's `document_chunk_pages` span AND in `document_pages` for that version | Citation rejected |
| **Quote Substring Match** | Whitespace- and case-normalized `cite.quote` must be a substring of `chunk.text` | Citation rejected |
| **Multi-Page Attribution** | If a chunk spans multiple pages and `quote` is non-empty, checks `DocumentPage.extracted_text` per page; auto-corrects if uniquely matched on one page, rejects if absent from claimed page | Auto-resolved or rejected |
| **Structured References** | `verify_structured_references` checks `(record_type, record_id)` against `bundle.structured_records` | Rejected & counted |

Accepted citations are deduplicated by `(chunk_id, resolved_page)`, hashed (`quote_hash = sha256(final_quote)`), and persisted to `ai_citations` with `verified=True`.

---

## 2. Numeric Measurement Grounding & Output Validation (`app/guardrails/output/validator.py`)

`validate_generated_output` runs after citation resolution:
- **Numeric Measurement Check (`_find_unsupported_measurements`):** Extracts all `(value, unit)` occurrences matching `_CLINICAL_MEASUREMENT_RE` (`mg/dl`, `g/dl`, `mmol/l`, `u/l`, `iu/l`, `ng/ml`, `pg/ml`, `mmhg`, `%`, `mg`, `mcg`, `ml`, `bpm`) from `draft.answer` and requires each value to appear in `_build_evidence_corpus(bundle)`. Missing values raise `UNSUPPORTED_NUMERIC_CLAIM` and force abstention.
- **Verified Evidence Requirement:** If `draft.evidence_status != "insufficient_evidence"` and both `verified_citations` and `verified_structured_refs` are empty, raises `MISSING_VERIFIED_EVIDENCE` and forces abstention.
- **Partial Citation Rejection:** If `rejected_count > 0` while valid citations remain, flags `INVALID_CITATIONS_REJECTED` and downgrades `evidence_status` from `answered` to `partial_evidence`.

---

## 3. Non-Silent Contradiction Preservation (`app/rag/context/contradictions.py`)

`detect_bundle_conflicts` checks retrieved chunks for four conflict types:
1. `medication_dosage_conflict` (differing active dosages across records for 19 common medications)
2. `lab_value_conflict` (differing values for the same analyte within the same clinical date or undated records, preserving genuine longitudinal trends across distinct dates)
3. `superseded_report_conflict` (conflicts involving `addendum`, `amended report`, `corrected report`, `superseded`, `revised report`)
4. `clinical_assertion_conflict` (positive vs. negated assertions on overlapping/undated records for `penicillin_allergy`, `atrial_fibrillation`, `chest_pain`)

Configurable via `TEMPORAL_PRECEDENCE_MODE` (`neutral_preserve_both` default, `structured_over_unstructured`, `newer_report_advisory`—note that `newer_report_advisory` explicitly avoids assuming newer OCR records override prior records). When `validate_generated_output` detects a relevant conflict that the model omitted or silently resolved, it sets `UNRESOLVED_CONTRADICTION_DETECTED`, forces `evidence_status="conflicting_evidence"`, and appends conflict summaries and advisory notes to `limitations`.
