"""Add documents, document_versions, and processing_jobs with RLS.

Revision ID: 20261209_0003
Revises: 20261209_0002
Create Date: 2026-12-09 22:15:00+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "20261209_0003"
down_revision: Union[str, Sequence[str], None] = "20261209_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _enable_tenant_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;")
    op.execute(
        f"""
        CREATE POLICY {table_name}_tenant_policy ON {table_name}
        USING (hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid)
        WITH CHECK (hospital_id = NULLIF(current_setting('app.current_hospital_id', true), '')::uuid);
        """
    )


def _disable_tenant_rls(table_name: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS {table_name}_tenant_policy ON {table_name};")
    op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY;")


def upgrade() -> None:
    """Create documents, document_versions, and processing_jobs tables."""
    op.create_table(
        "documents",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_type", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "document_type IN ('lab_report', 'prescription', 'discharge_summary', 'progress_note', 'imaging_report', 'other')",
            name="ck_documents_document_type_valid",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived')",
            name="ck_documents_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_documents_created_by_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_documents_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            name="fk_documents_hospital_patient",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_documents"),
        sa.UniqueConstraint("hospital_id", "id", name="uq_documents_hospital_id_id"),
    )
    op.create_index(
        "ix_documents_hospital_patient_created",
        "documents",
        ["hospital_id", "patient_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "document_versions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(length=512), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column(
            "processing_status",
            sa.String(length=32),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "page_count >= 1",
            name="ck_document_versions_page_count_positive",
        ),
        sa.CheckConstraint(
            "processing_status IN ('uploading', 'stored', 'queued', 'processing', 'extracted', 'indexed', 'failed', 'cancelled')",
            name="ck_document_versions_processing_status_valid",
        ),
        sa.CheckConstraint(
            "size_bytes > 0",
            name="ck_document_versions_size_bytes_positive",
        ),
        sa.CheckConstraint(
            "version_number >= 1",
            name="ck_document_versions_version_number_positive",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_document_versions_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_id"],
            ["documents.hospital_id", "documents.id"],
            name="fk_document_versions_hospital_document",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            name="fk_document_versions_uploaded_by_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_versions"),
        sa.UniqueConstraint(
            "document_id",
            "version_number",
            name="uq_document_versions_document_id_version_number",
        ),
        sa.UniqueConstraint(
            "hospital_id", "id", name="uq_document_versions_hospital_id_id"
        ),
        sa.UniqueConstraint("object_key", name="uq_document_versions_object_key"),
    )
    op.create_index(
        "ix_document_versions_hospital_document",
        "document_versions",
        ["hospital_id", "document_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_versions_hospital_status",
        "document_versions",
        ["hospital_id", "processing_status"],
        unique=False,
    )

    op.create_table(
        "processing_jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "document_version_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column(
            "job_type",
            sa.String(length=64),
            server_default=sa.text("'document_ingestion'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_processing_jobs_attempt_count_nonnegative",
        ),
        sa.CheckConstraint(
            "job_type IN ('document_ingestion', 'reindex')",
            name="ck_processing_jobs_job_type_valid",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_processing_jobs_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_processing_jobs_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_version_id"],
            ["document_versions.hospital_id", "document_versions.id"],
            name="fk_processing_jobs_hospital_version",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_processing_jobs"),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_processing_jobs_idempotency_key"
        ),
    )
    op.create_index(
        "ix_processing_jobs_hospital_version",
        "processing_jobs",
        ["hospital_id", "document_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_processing_jobs_status_created",
        "processing_jobs",
        ["status", "created_at"],
        unique=False,
    )

    for tbl in ("documents", "document_versions", "processing_jobs"):
        _enable_tenant_rls(tbl)


def downgrade() -> None:
    """Drop processing_jobs, document_versions, and documents tables."""
    for tbl in ("processing_jobs", "document_versions", "documents"):
        _disable_tenant_rls(tbl)

    op.drop_index("ix_processing_jobs_status_created", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_hospital_version", table_name="processing_jobs")
    op.drop_table("processing_jobs")

    op.drop_index(
        "ix_document_versions_hospital_status", table_name="document_versions"
    )
    op.drop_index(
        "ix_document_versions_hospital_document", table_name="document_versions"
    )
    op.drop_table("document_versions")

    op.drop_index("ix_documents_hospital_patient_created", table_name="documents")
    op.drop_table("documents")
