"""Add document_chunks and document_chunk_pages tables with tenant RLS.

Revision ID: 20261209_0005
Revises: 20261209_0004
Create Date: 2026-12-09 23:25:00+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "20261209_0005"
down_revision: Union[str, Sequence[str], None] = "20261209_0004"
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
    """Create document_chunks and document_chunk_pages tables."""
    op.create_table(
        "document_chunks",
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
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_sha256", sa.String(length=64), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=False),
        sa.Column("page_end", sa.Integer(), nullable=False),
        sa.Column("char_offset_start", sa.Integer(), nullable=False),
        sa.Column("char_offset_end", sa.Integer(), nullable=False),
        sa.Column("section_heading", sa.String(length=255), nullable=True),
        sa.Column("chunker_version", sa.String(length=64), nullable=False),
        sa.Column("embedding_model_id", sa.String(length=128), nullable=True),
        sa.Column("embedding_model_revision", sa.String(length=64), nullable=True),
        sa.Column("embedding_dimension", sa.Integer(), nullable=True),
        sa.Column(
            "embedding_preprocessing_version", sa.String(length=64), nullable=True
        ),
        sa.Column(
            "chunk_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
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
            "chunk_index >= 0", name="ck_document_chunks_chunk_index_nonnegative"
        ),
        sa.CheckConstraint(
            "length(trim(text)) > 0", name="ck_document_chunks_text_nonempty"
        ),
        sa.CheckConstraint(
            "page_start >= 1", name="ck_document_chunks_page_start_positive"
        ),
        sa.CheckConstraint(
            "page_end >= page_start", name="ck_document_chunks_page_end_gte_start"
        ),
        sa.CheckConstraint(
            "char_offset_start >= 0",
            name="ck_document_chunks_char_offset_start_nonnegative",
        ),
        sa.CheckConstraint(
            "char_offset_end >= char_offset_start",
            name="ck_document_chunks_char_offset_end_gte_start",
        ),
        sa.CheckConstraint(
            "embedding_dimension IS NULL OR embedding_dimension > 0",
            name="ck_document_chunks_embedding_dimension_positive",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_document_chunks_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_version_id"],
            ["document_versions.hospital_id", "document_versions.id"],
            name="fk_document_chunks_hospital_version",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_chunks"),
        sa.UniqueConstraint(
            "document_version_id",
            "chunk_index",
            name="uq_document_chunks_document_version_id_chunk_index",
        ),
        sa.UniqueConstraint(
            "hospital_id", "id", name="uq_document_chunks_hospital_id_id"
        ),
    )
    op.create_index(
        "ix_document_chunks_hospital_version_index",
        "document_chunks",
        ["hospital_id", "document_version_id", "chunk_index"],
        unique=False,
    )

    op.create_table(
        "document_chunk_pages",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "document_chunk_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column(
            "document_page_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("char_offset_start", sa.Integer(), nullable=False),
        sa.Column("char_offset_end", sa.Integer(), nullable=False),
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
            "page_number >= 1", name="ck_document_chunk_pages_page_number_positive"
        ),
        sa.CheckConstraint(
            "char_offset_start >= 0",
            name="ck_document_chunk_pages_char_offset_start_nonnegative",
        ),
        sa.CheckConstraint(
            "char_offset_end >= char_offset_start",
            name="ck_document_chunk_pages_char_offset_end_gte_start",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_document_chunk_pages_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_chunk_id"],
            ["document_chunks.hospital_id", "document_chunks.id"],
            name="fk_document_chunk_pages_hospital_chunk",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_page_id"],
            ["document_pages.hospital_id", "document_pages.id"],
            name="fk_document_chunk_pages_hospital_page",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_chunk_pages"),
        sa.UniqueConstraint(
            "document_chunk_id",
            "document_page_id",
            name="uq_document_chunk_pages_chunk_page",
        ),
    )
    op.create_index(
        "ix_document_chunk_pages_hospital_chunk",
        "document_chunk_pages",
        ["hospital_id", "document_chunk_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_chunk_pages_hospital_page",
        "document_chunk_pages",
        ["hospital_id", "document_page_id"],
        unique=False,
    )

    for tbl in ("document_chunks", "document_chunk_pages"):
        _enable_tenant_rls(tbl)


def downgrade() -> None:
    """Drop document_chunk_pages and document_chunks tables."""
    for tbl in ("document_chunk_pages", "document_chunks"):
        _disable_tenant_rls(tbl)

    op.drop_index(
        "ix_document_chunk_pages_hospital_page", table_name="document_chunk_pages"
    )
    op.drop_index(
        "ix_document_chunk_pages_hospital_chunk", table_name="document_chunk_pages"
    )
    op.drop_table("document_chunk_pages")

    op.drop_index(
        "ix_document_chunks_hospital_version_index", table_name="document_chunks"
    )
    op.drop_table("document_chunks")
