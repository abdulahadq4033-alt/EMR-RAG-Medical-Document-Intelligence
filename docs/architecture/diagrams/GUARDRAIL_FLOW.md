# Guardrail Flow

```mermaid
flowchart TD
  A[Input] --> B[Schema, size and type checks]
  B --> C[Authentication]
  C --> D[Authorization and tenant scope]
  D --> E[Document untrusted-content controls]
  E --> F[Authorized retrieval]
  F --> G[Evidence provenance validation]
  G --> H[LLM generation]
  H --> I[Output schema validation]
  I --> J[Citation verification]
  J --> K[Claim support and leakage checks]
  K --> L[Return safe answer]
  B -. fail .-> X[Reject]
  D -. fail .-> X
  I -. fail .-> Y[Abstain / controlled error]
  J -. fail .-> Y
  K -. fail .-> Y
```
