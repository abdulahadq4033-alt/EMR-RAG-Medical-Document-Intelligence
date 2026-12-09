# Entity Relationships

See `../03_DATABASE_DESIGN.md` for the full ER diagram and baseline entity catalog.

Core relationships:
- Hospital 1:N departments, patients and memberships.
- User M:N hospitals through memberships; membership M:N roles through `user_roles`.
- Patient 1:N appointments, encounters, documents, prescriptions, lab results and queries.
- Encounter 1:N diagnoses and notes.
- Prescription 1:N prescription items; medication 1:N prescription items.
- Document 1:N immutable versions.
- Version 1:N pages, chunks and processing jobs.
- AI query 1:N responses; response 1:N citations; citation references a canonical chunk and exact version.

Use explicit junction tables for M:N. Enforce tenant consistency so child rows cannot cross hospital boundaries.
