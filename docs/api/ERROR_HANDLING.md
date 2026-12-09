# Error Handling

Return stable machine-readable error codes and safe messages. Include request/correlation ID. Do not expose exception internals. Map validation, authorization, conflict, dependency and unexpected errors to appropriate HTTP status codes. Log stack traces only in protected server logs with sensitive fields redacted. Retry only transient failures; do not retry invalid input or policy denials.
