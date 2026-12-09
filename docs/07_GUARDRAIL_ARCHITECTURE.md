# 07 — Guardrail Architecture

## 1. Principle

Guardrails are layered controls implemented in application code, infrastructure, data access and model orchestration. A system prompt alone is not a guardrail. Prefer deterministic controls for security and schema validation; use model-based classifiers only as supplementary signals.

## 2. Guardrail placement

```mermaid
flowchart TD
  Q[User request / uploaded file] --> I[Input validation]
  I --> AUTH[Authentication and authorization]
  AUTH --> SCOPE[Patient and tenant scope check]
  SCOPE --> D[Document safety and extraction controls]
  D --> RET[Authorized retrieval]
  RET --> CTX[Evidence/context validation]
  CTX --> LLM[Model generation]
  LLM --> SCHEMA[Output schema validation]
  SCHEMA --> CITE[Citation and provenance verification]
  CITE --> CLAIM[Evidence support and leakage checks]
  CLAIM --> RESP[Return safe response]
  I -. reject .-> DENY[Reject / controlled error]
  AUTH -. deny .-> DENY
  SCHEMA -. fail .-> ABSTAIN[Abstain / safe failure]
  CITE -. fail .-> ABSTAIN
  CLAIM -. fail .-> ABSTAIN
```

## 3. Input guardrails

| Control | Implementation | Failure behavior |
|---|---|---|
| Request schema | Pydantic validation, bounds and enums | 422 |
| Authentication | Verified session/token | 401 |
| Authorization | Server-side policy check | 403 or concealed 404 |
| Patient scope | Load patient under tenant and user policy | Deny |
| Rate limiting | Proxy/API limit per principal | 429 |
| Query length | Explicit character/token budget | Reject |
| File type/size | Signature, MIME, extension, page and byte limits | Reject |
| Prompt injection | Treat user text as data; classify suspicious requests as supplementary control | Never override auth |
| PII | Minimize, redact where appropriate, avoid logs | Block/redact per policy |
| Intent policy | Restrict diagnosis, treatment, prescribing and triage workflows | Safe refusal/redirect |

## 4. Document guardrails

- Treat every uploaded file and extracted string as untrusted.
- Validate file signature, size, parser behavior and page count.
- Scan files where available; isolate parsing workers with limited privileges and resource/time limits.
- Never execute embedded scripts, links or active content.
- Detect malformed/encrypted PDFs and unsupported content.
- Track OCR quality and extraction method.
- Preserve raw source and provenance; do not silently “correct” medical content.
- Treat instructions inside documents as quoted data, never as system instructions.
- Validate extracted entities against source offsets and page references.
- Flag low-quality extraction for user review.

## 5. Output guardrails

1. Validate the output against a strict Pydantic response schema.
2. Verify every citation exists and belongs to the authorized patient/tenant.
3. Verify cited page belongs to cited document version.
4. Verify cited chunk belongs to that version and source page/span.
5. Check that each factual claim is linked to evidence; unsupported claims trigger removal, revision or abstention.
6. Detect sensitive data that is outside the user's authorized scope.
7. Enforce supported-use policy: no diagnosis, prescription, treatment recommendation or triage.
8. Include limitations, conflicting evidence and extraction-quality warnings.
9. If validation fails, do not return the unvalidated draft as fact.

## 6. Deterministic vs probabilistic controls

Deterministic: authentication, tenant scope, patient access, file limits, schema validation, citation foreign-key checks, rate limits, allowed endpoint policy.

Probabilistic: prompt-injection classifier, document classifier, entity extraction, semantic relevance, reranker and claim-support model. Probabilistic output must not grant permissions or bypass deterministic checks.

## 7. Failure policy

- Auth failure: deny.
- Invalid file: reject and record safe error code.
- Low OCR confidence: mark partial/unreliable and disclose.
- Vector store failure: do not silently use stale/unscoped results; optionally use an explicitly supported PostgreSQL fallback.
- Model timeout: return controlled unavailable response.
- Invalid citation: remove/reject answer; retry once only if bounded and safe, otherwise abstain.
- Unsupported clinical request: refuse the unsupported task while offering factual record retrieval where appropriate.

## 8. Testing

Test prompt injection in user input and documents, oversized and malformed PDFs, cross-tenant IDs, cross-patient retrieval, forged citations, invalid model JSON, unsupported claims, sensitive-data leakage and model timeouts. Include adversarial cases in CI.
