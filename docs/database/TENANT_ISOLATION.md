# Tenant Isolation

Tenant identity is derived from authenticated membership, not trusted from request payload. Every tenant-owned record must be scoped to `hospital_id` or be reachable through a validated tenant-owned parent.

Use:
- tenant-scoped repository queries,
- resource-level patient authorization,
- PostgreSQL RLS as defense in depth,
- tenant-aware unique constraints and relationships,
- tests using the real non-superuser application role.

For vector retrieval, filter by tenant and patient, then revalidate each candidate against PostgreSQL before adding text to model context. A vector metadata filter alone is insufficient.
