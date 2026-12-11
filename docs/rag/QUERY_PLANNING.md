# Query Planning and Rewriting

## 1. Query Pipeline Entry

Every retrieval or generation query passes through three pre-retrieval stages inside `AuthorizedRetrievalService.retrieve_patient_context`:

1. **Input Guardrail (`validate_query_input`, `app/guardrails/input/query_guard.py`):** Sanitizes control chars, enforces `[3, 2000]` character limits, and rejects unsupported clinical intents or prompt-injection phrases.
2. **Patient & Tenant Authorization (`require_authorized_patient`):** Confirms the target `patient_id` belongs to `principal.hospital_id` in PostgreSQL before any rewriting or retrieval occurs.
3. **Medical Query Rewriting (`rewrite_medical_query`) → Query Planning (`plan_patient_query`).**

---

## 2. Safe Medical Query Rewriting (`app/rag/retrieval/rewriter.py`)

Configured via `QUERY_REWRITE_ENABLED=true`, `QUERY_REWRITE_STRATEGY="dual_rrf"` (`original_only` | `rewritten_only` | `dual_rrf`), and `QUERY_REWRITE_USE_LLM=false`.

### Deterministic Pipeline
1. **Spelling Correction (`_SPELLING_CORRECTIONS`):** Fixes 27 common clinical misspellings (e.g., `glcose` → `glucose`, `metformn` → `metformin`, `creatinin` → `creatinine`, `potasium` → `potassium`).
2. **Abbreviation Expansion (`_ABBREVIATION_EXPANSIONS`):** Expands clinical shorthand (`bp` → `blood pressure`, `a1c`/`hba1c` → `HbA1c`, `blood sugar`/`fbs`/`bg` → `fasting glucose blood glucose`, `scr`/`cr` → `serum creatinine`, `hgb`/`hb` → `hemoglobin`, `egfr`/`gfr` → `estimated GFR`, `sob` → `dyspnea shortness of breath`, `acs` → `acute coronary syndrome`, `rx` → `prescription medication`, `b12` → `Vitamin B12`).
3. **Entity & Temporal Extraction:** Extracts canonical entities (`_KNOWN_CLINICAL_ENTITIES`, 28 patterns) and temporal tags (`previous`, `latest`, `temporal_comparison`, `explicit_date`, `month_reference`).
4. **Conversational Anaphora Resolution & Clarification Gate:**
   - Scans up to 6 recent `ConversationTurn` entries when the query contains pronouns/ellipsis (`it`, `that`, `previous value`, `higher now`, `same dose`) without an explicit clinical target.
   - If an unresolved pronoun/ellipsis has no clinical target in the query *or* conversation history, returns `QueryRewriteResult(..., clarification_required=True, clarification_question="Please specify which laboratory measurement, vital sign, or medication you are asking about.")`. `GroundedGenerationService` short-circuits immediately with `status="abstained"`.
5. **Optional LLM-Assisted Rewrite (`use_llm=True`):** Uses `_LlmRewriteDraft` strict JSON output via `ModelGatewayProtocol` when explicitly enabled.
6. **Constraint Preservation Validation (`validate_rewrite_preservation`):**
   - Verifies every number, unit, ISO date, 4-digit year, negation presence, and explicit clinical entity from `original_query` survives in `rewritten_query`.
   - Rejects any newly invented numbers or ISO dates absent from `original_query + conversation_history`.
   - Re-runs `validate_query_input(rewritten_query)`.
   - On any warning, falls back safely (`rewrite_mode="fallback_original"`) to `original_query`.

---

## 3. Deterministic Query Planning (`app/rag/retrieval/planner.py`)

`plan_patient_query()` classifies the normalized question into one of **8 `QueryTaskType` values** (`_TASK_RULES` checked in priority order, followed by `_DEMOGRAPHIC_RE` and default fallback):

| Priority | `QueryTaskType` | Matching Rule / Keywords | `retrieve_unstructured` | `preferred_document_types` |
|---|---|---|---|---|
| 1 | `cross_document_comparison` | `compare`, `comparison`, `conflict`, `discrepancy`, `differ`, `between documents` | `True` | `()` |
| 2 | `lab_result_summary` | `lab`, `laboratory`, `glucose`, `hba1c`, `hemoglobin`, `sodium`, `potassium`, `creatinine`, `panel`, `test result` | `True` | `("lab_report",)` |
| 3 | `medication_lookup` | `medication`, `medications`, `prescription`, `prescribed`, `dose`, `dosage`, `drug`, `mg`, `tablet` | `True` | `("prescription",)` |
| 4 | `encounter_summary` | `encounter`, `visit`, `chief complaint`, `assessment`, `discharge`, `admission`, `progress note`, `soap`, `subjective`, `objective`, `plan`, `vitals` | `True` | `("discharge_summary", "progress_note")` |
| 5 | `timeline_summary` | `timeline`, `history`, `chronological`, `recent`, `appointments`, `over time` | `True` | `()` |
| 6 | `document_lookup` | `document`, `pdf`, `report`, `upload`, `page`, `scan` | `True` | `()` |
| 7 | `demographic_lookup` | Matches `_DEMOGRAPHIC_RE` (`age`, `how old`, `dob`, `date of birth`, `sex`, `gender`, `mrn`, `patient's name`, `demographics`) when rules 1–6 did not match | `False` | `()` |
| 8 | `general_record_summary` | Fallback when no specialized rule matches | `True` | `()` |

*(Early design drafts listed 7 retrieval task types; the implemented codebase adds `demographic_lookup` as an 8th type that skips unstructured chunk retrieval and routes directly to `_build_deterministic_demographic_draft()` in `GroundedGenerationService`.)*

`extract_search_terms()` extracts up to 10 deduplicated non-stopword tokens matching `[A-Za-z0-9][A-Za-z0-9._/-]{1,40}` for downstream diagnostics and relevance scoring.
