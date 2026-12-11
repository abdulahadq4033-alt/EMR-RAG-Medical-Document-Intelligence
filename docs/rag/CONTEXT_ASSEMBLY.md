# Context Assembly and Budgeting

`assemble_rag_context` (`backend/app/rag/context/builder.py`) converts an authorized `RetrievalBundle` into a bounded, XML-delimited `AssembledContext` for the LLM prompt without overflowing local model context windows.

---

## 1. Character Budgeting

- Budget controlled by `Settings.LLM_MAX_CONTEXT_CHARS` (`8000` default in `config.py`; `4500` in `.env.example` for tight 4 GB VRAM `LLM_NUM_CTX=4096` setups).
- Before adding each `<structured_record>`, `<document_chunk>`, or `<detected_conflict>` block, `assemble_rag_context` checks `used_chars + len(entry) + 1 <= max_context_chars`.
- If an entry would exceed the remaining budget, `truncated` is set to `True`, insertion stops, and `"Retrieved evidence exceeded context budget and was truncated."` is added to `inherited_limitations`.

---

## 2. XML Serialization & Provenance Attributes

Each evidence item is wrapped in explicit XML tags so the generation model can distinguish structured EMR records from untrusted document excerpts and copy exact UUIDs/page numbers:

- **Structured EMR Record:**
  ```xml
  <structured_record type="clinical_note" id="..." source_kind="structured_emr_record" status="final" timestamp="...">
  {"assessment": "...", "vitals": {...}}
  </structured_record>
  ```
- **Document Chunk:**
  ```xml
  <document_chunk chunk_id="..." document_id="..." document_version_id="..." document_type="lab_report" pages="1,2" report_date="2026-11-10" document_created_at="2026-11-11" encounter_date="" measurement_date="2026-11-10" med_start_date="" med_end_date="" entities="HbA1c,fasting glucose" extraction_methods="native_text" quality_warnings="none" section="Laboratory Panel">
  ...canonical chunk text...
  </document_chunk>
  ```
- **Detected Clinical Conflict (`detect_bundle_conflicts`):**
  ```xml
  <detected_conflict type="medication_dosage_conflict" subject="metformin" precedence_mode="neutral_preserve_both" precedence_status="unresolved_preserve_both">
  Conflicting metformin dosing: ...
  Note: Precedence cannot be assumed automatically...
  </detected_conflict>
  ```

---

## 3. Task-Aware Evidence Prioritization

To prevent lengthy structured appointment/encounter histories from crowding out relevant PDF lab or prescription chunks under a `4500`-character budget:
- For **document-priority tasks** (`lab_result_summary`, `medication_lookup`, `document_lookup`, `cross_document_comparison`) when `bundle.evidence_chunks` is non-empty:
  1. Primary `patient` structured record (demographic anchor)
  2. Retrieved `evidence_chunks` (in RRF/temporal/reranked order)
  3. Secondary structured records (`appointment`, `encounter`, `clinical_note`, `document_metadata`) if budget remains
- For **other tasks** (`encounter_summary`, `timeline_summary`, `general_record_summary`), all `structured_records` are serialized first, followed by `evidence_chunks`.

---

## 4. Automatic Quality & Table Checks

During assembly, `assemble_rag_context` propagates deterministic limitations into `AssembledContext.inherited_limitations`:
- `"vector_retrieval_unavailable"` in `bundle.warnings` → discloses lexical-only fallback.
- `"ocr_fallback_used"` or `"low_ocr_confidence"` in `chunk.quality_warnings` → discloses OCR provenance for that document/page.
- `validate_table_row_completeness(chunk.text)` (`table_parser.py`) → flags table fragments missing header labels or unit columns (`"contains a table fragment without complete row labels or units"`).
- `bundle.detected_conflicts` → adds conflict summaries and advisory notes to both `inherited_limitations` and `<detected_conflict>` context blocks.
