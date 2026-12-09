"""Add staff_profiles, patients, appointments, and encounters with RLS.

Revision ID: 20261209_0002
Revises: 20261209_0001
Create Date: 2026-12-09 22:02:00+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "20261209_0002"
down_revision: Union[str, Sequence[str], None] = "20261209_0001"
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
    """Create staff_profiles, patients, appointments, and encounters tables."""
    op.create_table(
        "staff_profiles",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("department_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("staff_code", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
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
            "status IN ('active', 'inactive')",
            name="ck_staff_profiles_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_staff_profiles_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "department_id"],
            ["departments.hospital_id", "departments.id"],
            name="fk_staff_profiles_hospital_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_staff_profiles_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_staff_profiles"),
        sa.UniqueConstraint(
            "hospital_id", "id", name="uq_staff_profiles_hospital_id_id"
        ),
        sa.UniqueConstraint(
            "hospital_id",
            "staff_code",
            name="uq_staff_profiles_hospital_id_staff_code",
        ),
        sa.UniqueConstraint(
            "hospital_id",
            "user_id",
            name="uq_staff_profiles_hospital_id_user_id",
        ),
    )
    op.create_index(
        "ix_staff_profiles_hospital_id",
        "staff_profiles",
        ["hospital_id"],
        unique=False,
    )
    op.create_index(
        "ix_staff_profiles_user_id",
        "staff_profiles",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "patients",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("medical_record_number", sa.String(length=64), nullable=False),
        sa.Column("first_name", sa.String(length=120), nullable=False),
        sa.Column("last_name", sa.String(length=120), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column(
            "sex",
            sa.String(length=32),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'active'"),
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
            "sex IN ('female', 'male', 'other', 'unknown')",
            name="ck_patients_sex_valid",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'inactive', 'deceased')",
            name="ck_patients_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_patients_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_patients"),
        sa.UniqueConstraint("hospital_id", "id", name="uq_patients_hospital_id_id"),
        sa.UniqueConstraint(
            "hospital_id",
            "medical_record_number",
            name="uq_patients_hospital_id_mrn",
        ),
    )
    op.create_index(
        "ix_patients_hospital_id_created_at",
        "patients",
        ["hospital_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "appointments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("department_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_staff_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("scheduled_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'scheduled'"),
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
            "status IN ('scheduled', 'checked_in', 'completed', 'cancelled', 'no_show')",
            name="ck_appointments_status_valid",
        ),
        sa.CheckConstraint(
            "scheduled_end > scheduled_start",
            name="ck_appointments_time_window_valid",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_appointments_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "department_id"],
            ["departments.hospital_id", "departments.id"],
            name="fk_appointments_hospital_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            name="fk_appointments_hospital_patient",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "provider_staff_id"],
            ["staff_profiles.hospital_id", "staff_profiles.id"],
            name="fk_appointments_hospital_provider_staff",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_appointments"),
        sa.UniqueConstraint("hospital_id", "id", name="uq_appointments_hospital_id_id"),
    )
    op.create_index(
        "ix_appointments_hospital_department",
        "appointments",
        ["hospital_id", "department_id"],
        unique=False,
    )
    op.create_index(
        "ix_appointments_hospital_patient_start",
        "appointments",
        ["hospital_id", "patient_id", "scheduled_start"],
        unique=False,
    )

    op.create_table(
        "encounters",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("hospital_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("appointment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider_staff_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "encounter_type",
            sa.String(length=64),
            server_default=sa.text("'outpatient'"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("chief_complaint", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'planned'"),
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
            "encounter_type IN ('outpatient', 'inpatient', 'emergency', 'telehealth')",
            name="ck_encounters_encounter_type_valid",
        ),
        sa.CheckConstraint(
            "status IN ('planned', 'in_progress', 'finished', 'cancelled')",
            name="ck_encounters_status_valid",
        ),
        sa.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at",
            name="ck_encounters_time_window_valid",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.id"],
            name="fk_encounters_hospital_id_hospitals",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "appointment_id"],
            ["appointments.hospital_id", "appointments.id"],
            name="fk_encounters_hospital_appointment",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            name="fk_encounters_hospital_patient",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["hospital_id", "provider_staff_id"],
            ["staff_profiles.hospital_id", "staff_profiles.id"],
            name="fk_encounters_hospital_provider_staff",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_encounters"),
        sa.UniqueConstraint("hospital_id", "id", name="uq_encounters_hospital_id_id"),
    )
    op.create_index(
        "ix_encounters_hospital_appointment",
        "encounters",
        ["hospital_id", "appointment_id"],
        unique=False,
    )
    op.create_index(
        "ix_encounters_hospital_patient_started",
        "encounters",
        ["hospital_id", "patient_id", "started_at"],
        unique=False,
    )

    for tbl in ("staff_profiles", "patients", "appointments", "encounters"):
        _enable_tenant_rls(tbl)


def downgrade() -> None:
    """Drop encounters, appointments, patients, and staff_profiles tables."""
    for tbl in ("encounters", "appointments", "patients", "staff_profiles"):
        _disable_tenant_rls(tbl)

    op.drop_index("ix_encounters_hospital_patient_started", table_name="encounters")
    op.drop_index("ix_encounters_hospital_appointment", table_name="encounters")
    op.drop_table("encounters")

    op.drop_index("ix_appointments_hospital_patient_start", table_name="appointments")
    op.drop_index("ix_appointments_hospital_department", table_name="appointments")
    op.drop_table("appointments")

    op.drop_index("ix_patients_hospital_id_created_at", table_name="patients")
    op.drop_table("patients")

    op.drop_index("ix_staff_profiles_user_id", table_name="staff_profiles")
    op.drop_index("ix_staff_profiles_hospital_id", table_name="staff_profiles")
    op.drop_table("staff_profiles")
