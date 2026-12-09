# API Conventions

Use `/api/v1`, JSON, UUID identifiers, UTC timestamps, pagination and a consistent error envelope. Validate with Pydantic. Avoid returning ORM objects directly. Use response schemas and explicit field allowlists. Do not expose internal object keys, credentials, stack traces or unrestricted document contents.
