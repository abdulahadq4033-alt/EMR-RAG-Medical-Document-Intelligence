"""Add ai_queries, retrieval_runs, ai_responses, and ai_citations with RLS.

Revision ID: 20261209_0006
Revises: 20261209_0005
Create Date: 2026-12-09 23:45:00+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261209_0006"
down_revision: Union[str, Sequence[str], None] = "20261209_0005"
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
    """Create AI query, retrieval run, response, and citation tables."""
    op.create_table(
        "ai_queries",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("question_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "include_structured_records",
            sa.Boolean(),
            server_default=sa.text("true"),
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
            "length(trim(question_text)) > 0",
            name="ck_ai_queries_question_nonempty",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_ai_queries_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            name="fk_ai_queries_hospital_patient",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_ai_queries_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ai_queries"),
        sa.UniqueConstraint("hospital_id", "id", name="uq_ai_queries_hospital_id_id"),
    )
    op.create_index(
        "ix_ai_queries_hospital_patient_created",
        "ai_queries",
        ["hospital_id", "patient_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "retrieval_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ai_query_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("retriever_version", sa.String(length=64), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("structured_record_count", sa.Integer(), nullable=False),
        sa.Column(
            "retrieval_ms", sa.Numeric(precision=10, scale=2), nullable=False
        ),
        sa.Column(
            "filters_json",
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
            "chunk_count >= 0", name="ck_retrieval_runs_chunk_count_nonnegative"
        ),
        sa.CheckConstraint(
            "structured_record_count >= 0",
            name="ck_retrieval_runs_structured_record_count_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_retrieval_runs_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "ai_query_id"],
            ["ai_queries.hospital_id", "ai_queries.id"],
            name="fk_retrieval_runs_hospital_query",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_retrieval_runs"),
    )
    op.create_index(
        "ix_retrieval_runs_hospital_query",
        "retrieval_runs",
        ["hospital_id", "ai_query_id"],
        unique=False,
    )

    op.create_table(
        "ai_responses",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ai_query_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column("model_revision", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("evidence_status", sa.String(length=32), nullable=False),
        sa.Column("answer_text", sa.Text(), nullable=False),
        sa.Column(
            "limitations_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "response_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "generated_at",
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
            "evidence_status IN ('answered', 'partial_evidence', 'conflicting_evidence', 'insufficient_evidence')",
            name="ck_ai_responses_evidence_status_valid",
        ),
        sa.CheckConstraint(
            "status IN ('completed', 'abstained', 'failed')",
            name="ck_ai_responses_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_ai_responses_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "ai_query_id"],
            ["ai_queries.hospital_id", "ai_queries.id"],
            name="fk_ai_responses_hospital_query",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ai_responses"),
        sa.UniqueConstraint("hospital_id", "id", name="uq_ai_responses_hospital_id_id"),
    )
    op.create_index(
        "ix_ai_responses_hospital_query",
        "ai_responses",
        ["hospital_id", "ai_query_id"],
        unique=False,
    )

    op.create_table(
        "ai_citations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ai_response_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_chunk_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "document_version_id", postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column(
            "quote_text",
            sa.Text(),
            server_default=sa.text("''"),
            nullable=False,
        ),
        sa.Column("quote_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "verified",
            sa.Boolean(),
            server_default=sa.text("false"),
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
            "page_number >= 1", name="ck_ai_citations_page_number_positive"
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_ai_citations_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "ai_response_id"],
            ["ai_responses.hospital_id", "ai_responses.id"],
            name="fk_ai_citations_hospital_response",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_chunk_id"],
            ["document_chunks.hospital_id", "document_chunks.id"],
            name="fk_ai_citations_hospital_chunk",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_version_id"],
            ["document_versions.hospital_id", "document_versions.id"],
            name="fk_ai_citations_hospital_version",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ai_citations"),
    )
    op.create_index(
        "ix_ai_citations_hospital_response",
        "ai_citations",
        ["hospital_id", "ai_response_id"],
        unique=False,
    )

    for tbl in ("ai_queries", "retrieval_runs", "ai_responses", "ai_citations"):
        _enable_tenant_rls(tbl)


def downgrade() -> None:
    """Drop AI citation, response, retrieval run, and query tables."""
    for tbl in ("ai_citations", "ai_responses", "retrieval_runs", "ai_queries"):
        _disable_tenant_rls(tbl)

    op.drop_index("ix_ai_citations_hospital_response", table_name="ai_citations")
    op.drop_table("ai_citations")

    op.drop_index("ix_ai_responses_hospital_query", table_name="ai_responses")
    op.drop_table("ai_responses")

    op.drop_index("ix_retrieval_runs_hospital_query", table_name="retrieval_runs")
    op.drop_table("retrieval_runs")

    op.drop_index("ix_ai_queries_hospital_patient_created", table_name="ai_queries")
    op.drop_table("ai_queries")
