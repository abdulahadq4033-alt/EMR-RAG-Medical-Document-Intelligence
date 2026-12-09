# Table Reference

The initial table catalog is defined in `../03_DATABASE_DESIGN.md`. Treat that catalog as a design baseline, not an instruction to implement every table in the first migration.

Recommended implementation order:
1. `hospitals`, `users`, `roles`, `permissions`, memberships, user roles, departments.
2. `patients`, patient identifiers.
3. appointments, encounters, diagnoses, clinical notes.
4. medications, prescriptions, prescription items, tests and results.
5. documents, versions, pages, chunks, processing jobs, entities.
6. AI queries, retrieval runs, responses, citations and summaries.
7. audit and security events.

For each table document ownership, tenant scope, nullability, unique constraints, indexes, retention and access policy before migration.
