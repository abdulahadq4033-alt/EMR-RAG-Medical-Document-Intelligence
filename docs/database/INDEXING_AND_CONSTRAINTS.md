# Indexing and Constraints

Start with:
- primary keys on all entities;
- foreign-key indexes for frequently joined relationships;
- tenant-scoped unique patient MRN;
- unique document version number per document;
- unique page number per document version;
- unique chunk index per document version;
- indexes on tenant/patient/time for timeline reads;
- audit indexes on tenant/time and resource;
- check constraints for positive page numbers, nonnegative sizes and valid state transitions where feasible.

Do not add indexes without a query/use case. Use `EXPLAIN (ANALYZE, BUFFERS)` against representative synthetic data before optimizing. Review cascade behavior carefully; provenance records should not be accidentally removed.
