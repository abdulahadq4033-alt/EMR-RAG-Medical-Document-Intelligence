# Testing Workflow

For each task:
- Run focused unit tests first.
- Run integration tests for changed boundaries.
- Run full backend tests before merging a phase.
- Apply migrations to a clean disposable database.
- Test authorization using the app DB role.
- Inspect logs for sensitive content.
- Record exact commands and results.
- Investigate failures; do not hide or skip tests to obtain a green run.

For RAG changes, run the versioned synthetic evaluation suite and compare with the baseline.
