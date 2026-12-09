# Coding Conventions

- Python: type hints, small functions, Pydantic request/response schemas, SQLAlchemy 2 style.
- Keep route handlers thin; put business logic in services.
- Use repositories or focused query functions for persistence.
- Use dependency injection for DB sessions and authenticated principals.
- Never interpolate user input into SQL.
- Use structured logging and correlation IDs; redact sensitive fields.
- Use explicit exceptions and stable API error codes.
- Keep model providers behind interfaces.
- Keep document processing stages idempotent and versioned.
- Add tests with each feature.
- Avoid broad refactors in a task.
- Format/lint configuration should be chosen and documented by the repository maintainers.
