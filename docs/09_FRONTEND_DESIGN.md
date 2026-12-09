# 09 — Frontend Design

## 1. Stack and principles

Use React, Vite, TypeScript and Tailwind CSS. Keep the frontend a presentation and interaction layer; all authorization and data validation occur on the backend. Prefer typed API clients and explicit loading/error/empty states.

## 2. Primary navigation

- Dashboard
- Patients
- Documents
- AI Assistant
- Audit (only for authorized roles)
- Settings

## 3. Main screens

### Dashboard
Show counts and status summaries from authorized data only: patients, recent encounters, documents awaiting processing and failed jobs. Avoid exposing patient details on broad dashboards unless permission allows it.

### Patient list and profile
Search and paginate patients. Patient profile may include:
- demographic summary,
- medical record identifier,
- encounter timeline,
- recorded diagnoses,
- prescriptions,
- lab results,
- uploaded documents,
- AI-generated summaries clearly labelled as generated.

### Document management
Upload PDF, select patient and document type, display upload/processing state, extraction warnings and version history. Show errors in actionable but non-sensitive language.

### Document viewer
Display page content or a safe rendered preview. Citations should open the exact source document version and page. Never let a client-provided URL bypass authorization.

### AI assistant
Require an explicit patient scope. Display answer, evidence status, limitations and citations. Distinguish structured EMR facts from extracted document text. Provide a clear insufficient-evidence state.

## 4. Suggested component structure

```text
src/
  app/
  components/
    common/
    forms/
    layout/
    patient/
    documents/
    evidence/
    ai/
  pages/
  hooks/
  services/
    api-client.ts
    patients.ts
    documents.ts
    queries.ts
  context/
  types/
  utils/
```

## 5. State and API handling

- Keep server state in a query/cache library only if needed; avoid duplicating authoritative data in local state.
- Handle 401, 403, 404, 409, 413, 422, 429 and 5xx distinctly.
- Poll processing status with bounded intervals or use server-sent events later.
- Cancel stale requests when patient scope changes.
- Clear patient-specific cached state on logout or tenant switch.
- Do not persist sensitive patient content in browser local storage by default.

## 6. Accessibility and usability

Use semantic headings, keyboard navigation, focus management, visible labels, sufficient contrast and accessible status messages. Do not communicate processing state by color alone.

## 7. Frontend security

Never embed secrets. Treat API responses as untrusted. Avoid rendering extracted document HTML directly. Sanitize any rich text. Enforce CSP and secure cookie settings in deployed environments. UI hiding is not authorization.
