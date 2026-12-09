# Threat Model

Primary assets: patient records, documents, credentials, tenant boundaries, audit records and model context. Trust boundaries: browser/API, API/database, worker/object storage, vector store/model runtime. Threats include broken object authorization, cross-tenant retrieval, prompt injection, malicious PDFs, secret exposure, denial of service and citation forgery. See `../08_SECURITY_ARCHITECTURE.md` for mitigations and tests.
