# Migration Strategy

Use Alembic with one migration history and shared SQLAlchemy metadata. Generate migrations, then manually review them. Never edit an applied migration; create a follow-up migration. Test both fresh database creation and upgrade from the previous revision.

Recommended process:
1. Change model.
2. Generate revision.
3. Inspect generated SQL and constraints.
4. Add data migration if required.
5. Apply to disposable test DB.
6. Run tests.
7. Back up before staging-like migration.
8. Record migration in build progress.

Do not use destructive autogeneration or `drop_all()` as a migration strategy. Keep seed data separate from schema migrations.
