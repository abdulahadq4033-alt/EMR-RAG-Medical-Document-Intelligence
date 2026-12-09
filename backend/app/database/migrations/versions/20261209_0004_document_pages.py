"""Add document_pages table with tenant RLS and quality provenance.

Revision ID: 20261209_0004
Revises: 20261209_0003
Create Date: 2026-12-09 23:15:00+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "20261209_0004"
down_revision: Union[str, Sequence[str], None] = "20261209_0003"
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
    """Create document_pages table with composite tenant FK and RLS."""
    op.create_table(
        "document_pages",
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
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column(
            "extracted_text",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("extraction_method", sa.String(length=32), nullable=False),
        sa.Column("pipeline_version", sa.String(length=32), nullable=False),
        sa.Column(
            "char_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "replacement_char_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "ocr_confidence", sa.Numeric(precision=5, scale=2), nullable=True
        ),
        sa.Column(
            "quality_score", sa.Numeric(precision=5, scale=4), nullable=False
        ),
        sa.Column(
            "quality_warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "extracted_at",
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
            "page_number >= 1", name="ck_document_pages_page_number_positive"
        ),
        sa.CheckConstraint(
            "extraction_method IN ('native_text', 'ocr')",
            name="ck_document_pages_extraction_method_valid",
        ),
        sa.CheckConstraint(
            "char_count >= 0", name="ck_document_pages_char_count_nonnegative"
        ),
        sa.CheckConstraint(
            "replacement_char_count >= 0",
            name="ck_document_pages_replacement_char_count_nonnegative",
        ),
        sa.CheckConstraint(
            "ocr_confidence IS NULL OR (ocr_confidence >= 0 AND ocr_confidence <= 100)",
            name="ck_document_pages_ocr_confidence_range",
        ),
        sa.CheckConstraint(
            "quality_score >= 0 AND quality_score <= 1",
            name="ck_document_pages_quality_score_range",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_document_pages_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_version_id"],
            ["document_versions.hospital_id", "document_versions.id"],
            name="fk_document_pages_hospital_version",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_pages"),
        sa.UniqueConstraint(
            "document_version_id",
            "page_number",
            name="uq_document_pages_document_version_id_page_number",
        ),
        sa.UniqueConstraint(
            "hospital_id", "id", name="uq_document_pages_hospital_id_id"
        ),
    )
    op.create_index(
        "ix_document_pages_hospital_version_page",
        "document_pages",
        ["hospital_id", "document_version_id", "page_number"],
        unique=False,
    )
    _enable_tenant_rls("document_pages")


def downgrade() -> None:
    """Drop document_pages table."""
    _disable_tenant_rls("document_pages")
    op.drop_index(
        "ix_document_pages_hospital_version_page", table_name="document_pages"
    )
    op.drop_table("document_pages")
