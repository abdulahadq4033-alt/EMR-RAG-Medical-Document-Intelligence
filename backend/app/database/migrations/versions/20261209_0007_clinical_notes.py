"""Add clinical_notes table for structured SOAP documentation with RLS.

Revision ID: 20261209_0007
Revises: 20261209_0006
Create Date: 2026-12-09 23:58:00+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261209_0007"
down_revision: Union[str, Sequence[str], None] = "20261209_0006"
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
    """Create clinical_notes table with composite tenant FKs and RLS."""
    op.create_table(
        "clinical_notes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("encounter_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("author_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "note_type",
            sa.String(length=32),
            server_default=sa.text("'soap'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'draft'"),
            nullable=False,
        ),
        sa.Column(
            "subjective", sa.Text(), server_default=sa.text("''"), nullable=False
        ),
        sa.Column(
            "objective", sa.Text(), server_default=sa.text("''"), nullable=False
        ),
        sa.Column(
            "vitals_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "assessment", sa.Text(), server_default=sa.text("''"), nullable=False
        ),
        sa.Column("plan", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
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
            "note_type IN ('soap', 'progress', 'discharge', 'other')",
            name="ck_clinical_notes_note_type_valid",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'final', 'amended')",
            name="ck_clinical_notes_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"],
            ["users.id"],
            name="fk_clinical_notes_author_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_clinical_notes_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "encounter_id"],
            ["encounters.hospital_id", "encounters.id"],
            name="fk_clinical_notes_hospital_encounter",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            name="fk_clinical_notes_hospital_patient",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_clinical_notes"),
        sa.UniqueConstraint(
            "hospital_id", "id", name="uq_clinical_notes_hospital_id_id"
        ),
    )
    op.create_index(
        "ix_clinical_notes_hospital_patient_created",
        "clinical_notes",
        ["hospital_id", "patient_id", "created_at"],
        unique=False,
    )
    _enable_tenant_rls("clinical_notes")


def downgrade() -> None:
    """Drop clinical_notes table."""
    _disable_tenant_rls("clinical_notes")
    op.drop_index(
        "ix_clinical_notes_hospital_patient_created", table_name="clinical_notes"
    )
    op.drop_table("clinical_notes")
