# Document Ingestion Flow

```mermaid
flowchart TD
  A[Upload] --> B[Authenticate and authorize]
  B --> C[Validate type, size, signature]
  C --> D[Private MinIO write]
  D --> E[PostgreSQL version and job record]
  E --> F[Queue task]
  F --> G[Extract each PDF page]
  G --> H{Text quality adequate?}
  H -- Yes --> J[Normalize]
  H -- No --> I[OCR page]
  I --> J
  J --> K[Classify and extract candidates]
  K --> L[Structure-aware chunks]
  L --> M[Persist canonical pages/chunks]
  M --> N[Embed]
  N --> O[Chroma upsert]
  O --> P[Verify and mark indexed]
```
