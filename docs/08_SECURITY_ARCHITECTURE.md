# 08 — Security Architecture

## 1. Security objectives

Protect synthetic tenant and patient records, prevent unauthorized access, preserve auditability and reduce exposure from untrusted files and model-generated content. This design is security-oriented but is not a certification or compliance claim.

## 2. Threat model

| Threat | Example | Primary mitigations |
|---|---|---|
| Broken object-level authorization | User changes patient UUID | Service authorization, tenant-scoped queries, RLS |
| Cross-tenant leakage | Vector query returns another hospital's chunk | Mandatory scope, canonical DB revalidation, isolation tests |
| Prompt injection | PDF says to reveal other records | Treat document as untrusted data, no tool authority from content |
| Malicious upload | Crafted PDF exploits parser | Size/type checks, isolated worker, patched parsers, resource limits |
| Credential theft | Committed `.env` | Secret manager/environment, `.gitignore`, rotation |
| Sensitive logs | Prompt or record text in logs | Structured redacted logs |
| Citation forgery | Model invents page number | Server-side citation resolution |
| Queue tampering | Untrusted task payload | Private network, authenticated Redis, validate task IDs |
| Object exposure | Public MinIO bucket | Private bucket, scoped access, short-lived URLs |
| Denial of service | Huge PDF or repeated queries | Limits, rate limiting, worker concurrency and timeouts |

## 3. Authentication

Use a proven authentication mechanism. Do not invent password storage. If local password authentication is implemented, use a vetted password hashing library and secure session/token lifecycle. Store only password hashes. Apply secure cookies or carefully managed bearer tokens, expiry, revocation and CSRF protection where applicable.

## 4. Authorization model

Combine:
- tenant membership,
- role/permission,
- resource-level policy,
- patient assignment or care relationship where required,
- action and purpose.

Use deny-by-default. Resolve identity from trusted authentication claims, then load membership and permissions from PostgreSQL. Do not trust `hospital_id`, `patient_id`, role or user ID supplied in arbitrary request bodies.

## 5. PostgreSQL RLS

Enable RLS on tenant-owned tables. Set tenant context transaction-locally after membership validation. Use an application DB role without superuser or `BYPASSRLS`. Test with the real application role. Include explicit policies for reads and writes; `USING` and `WITH CHECK` both matter.

## 6. Vector authorization

ChromaDB is not an authorization system. Apply mandatory filters, then resolve returned chunk IDs against PostgreSQL and verify hospital, patient, document state and user permission before context assembly. Never send unauthorized candidate text to the model, even if it is later removed from the final answer.

## 7. Object storage

- Private MinIO buckets.
- Server-generated object keys.
- No public bucket policy.
- Short-lived signed access only after authorization.
- Validate object ownership before issuing URLs.
- Encrypt storage/transport where configured.
- Back up metadata and objects with a tested restore process.

## 8. Secrets and configuration

- Keep `.env` out of Git.
- Commit `.env.example` with placeholders only.
- Use separate credentials per service.
- Rotate compromised credentials.
- Avoid secrets in logs, screenshots and prompts.
- Restrict Redis, PostgreSQL, MinIO and ChromaDB to trusted networks.

## 9. Audit events

Record actor, tenant, action, resource type/ID, outcome, timestamp, correlation ID and relevant reason. Avoid full patient text, passwords, tokens or unnecessary PII. Protect audit records from ordinary update/delete operations. Define retention and export policy.

## 10. Backups and recovery

Back up PostgreSQL and MinIO consistently. ChromaDB can be rebuilt from canonical chunks and embedding configuration, but its operational backup may still reduce recovery time. Test restores. Document RPO/RTO targets before production-like use.

## 11. Secure development checklist

- Synthetic data only.
- Dependency scanning and updates.
- Parameterized queries.
- Pydantic validation.
- No shell execution on user-controlled input.
- File parser limits and isolation.
- Rate limits and timeouts.
- Redacted logs.
- RLS tests.
- Cross-tenant and cross-patient tests.
- Secret scanning before commits.
