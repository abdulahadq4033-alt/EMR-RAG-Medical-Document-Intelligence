"""Staff profile, patient, appointment, and encounter ORM models."""

from datetime import date, datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.hospital import Department, Hospital
    from app.models.identity import User


class StaffProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Tenant-scoped clinical/administrative staff profile."""

    __tablename__ = "staff_profiles"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'inactive')",
            name="status_valid",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "department_id"],
            ["departments.hospital_id", "departments.id"],
            ondelete="RESTRICT",
            name="fk_staff_profiles_hospital_department",
        ),
        UniqueConstraint(
            "hospital_id",
            "staff_code",
            name="uq_staff_profiles_hospital_id_staff_code",
        ),
        UniqueConstraint(
            "hospital_id",
            "user_id",
            name="uq_staff_profiles_hospital_id_user_id",
        ),
        UniqueConstraint("hospital_id", "id", name="uq_staff_profiles_hospital_id_id"),
        Index("ix_staff_profiles_hospital_id", "hospital_id"),
        Index("ix_staff_profiles_user_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    department_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    staff_code: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    user: Mapped["User"] = relationship()
    hospital: Mapped["Hospital"] = relationship(overlaps="department")
    department: Mapped["Department"] = relationship(
        foreign_keys=[hospital_id, department_id],
        overlaps="hospital",
    )


class Patient(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Synthetic patient demographic record scoped strictly to a hospital."""

    __tablename__ = "patients"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'inactive', 'deceased')",
            name="status_valid",
        ),
        CheckConstraint(
            "sex IN ('female', 'male', 'other', 'unknown')",
            name="sex_valid",
        ),
        UniqueConstraint(
            "hospital_id",
            "medical_record_number",
            name="uq_patients_hospital_id_mrn",
        ),
        UniqueConstraint("hospital_id", "id", name="uq_patients_hospital_id_id"),
        Index("ix_patients_hospital_id_created_at", "hospital_id", "created_at"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    medical_record_number: Mapped[str] = mapped_column(String(64), nullable=False)
    first_name: Mapped[str] = mapped_column(String(120), nullable=False)
    last_name: Mapped[str] = mapped_column(String(120), nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    sex: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="unknown",
        server_default=text("'unknown'"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    hospital: Mapped["Hospital"] = relationship()
    appointments: Mapped[list["Appointment"]] = relationship(
        back_populates="patient",
        foreign_keys="Appointment.patient_id",
        primaryjoin="and_(Patient.hospital_id == Appointment.hospital_id, Patient.id == Appointment.patient_id)",
        passive_deletes="all",
    )
    encounters: Mapped[list["Encounter"]] = relationship(
        back_populates="patient",
        foreign_keys="Encounter.patient_id",
        primaryjoin="and_(Patient.hospital_id == Encounter.hospital_id, Patient.id == Encounter.patient_id)",
        passive_deletes="all",
    )


class Appointment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Scheduled patient appointment within a hospital department."""

    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'checked_in', 'completed', 'cancelled', 'no_show')",
            name="status_valid",
        ),
        CheckConstraint(
            "scheduled_end > scheduled_start",
            name="time_window_valid",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            ondelete="RESTRICT",
            name="fk_appointments_hospital_patient",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "department_id"],
            ["departments.hospital_id", "departments.id"],
            ondelete="RESTRICT",
            name="fk_appointments_hospital_department",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "provider_staff_id"],
            ["staff_profiles.hospital_id", "staff_profiles.id"],
            ondelete="RESTRICT",
            name="fk_appointments_hospital_provider_staff",
        ),
        UniqueConstraint("hospital_id", "id", name="uq_appointments_hospital_id_id"),
        Index(
            "ix_appointments_hospital_patient_start",
            "hospital_id",
            "patient_id",
            "scheduled_start",
        ),
        Index("ix_appointments_hospital_department", "hospital_id", "department_id"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    patient_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    department_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    provider_staff_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    scheduled_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    scheduled_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="scheduled",
        server_default=text("'scheduled'"),
    )

    hospital: Mapped["Hospital"] = relationship(
        overlaps="appointments,patient,department,provider_staff"
    )
    patient: Mapped["Patient"] = relationship(
        back_populates="appointments",
        foreign_keys=[hospital_id, patient_id],
        overlaps="hospital,department,provider_staff",
    )
    department: Mapped["Department"] = relationship(
        foreign_keys=[hospital_id, department_id],
        overlaps="hospital,patient,appointments,provider_staff",
    )
    provider_staff: Mapped["StaffProfile | None"] = relationship(
        foreign_keys=[hospital_id, provider_staff_id],
        overlaps="hospital,patient,appointments,department",
    )


class Encounter(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Clinical visit/encounter scoped to a hospital and patient."""

    __tablename__ = "encounters"
    __table_args__ = (
        CheckConstraint(
            "status IN ('planned', 'in_progress', 'finished', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint(
            "encounter_type IN ('outpatient', 'inpatient', 'emergency', 'telehealth')",
            name="encounter_type_valid",
        ),
        CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at",
            name="time_window_valid",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            ondelete="RESTRICT",
            name="fk_encounters_hospital_patient",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "appointment_id"],
            ["appointments.hospital_id", "appointments.id"],
            ondelete="RESTRICT",
            name="fk_encounters_hospital_appointment",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "provider_staff_id"],
            ["staff_profiles.hospital_id", "staff_profiles.id"],
            ondelete="RESTRICT",
            name="fk_encounters_hospital_provider_staff",
        ),
        UniqueConstraint("hospital_id", "id", name="uq_encounters_hospital_id_id"),
        Index(
            "ix_encounters_hospital_patient_started",
            "hospital_id",
            "patient_id",
            "started_at",
        ),
        Index("ix_encounters_hospital_appointment", "hospital_id", "appointment_id"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    patient_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    appointment_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    provider_staff_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), nullable=True
    )
    encounter_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="outpatient",
        server_default=text("'outpatient'"),
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    chief_complaint: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="planned",
        server_default=text("'planned'"),
    )

    hospital: Mapped["Hospital"] = relationship(
        overlaps="encounters,patient,appointment,provider_staff"
    )
    patient: Mapped["Patient"] = relationship(
        back_populates="encounters",
        foreign_keys=[hospital_id, patient_id],
        overlaps="hospital,appointment,provider_staff",
    )
    appointment: Mapped["Appointment | None"] = relationship(
        foreign_keys=[hospital_id, appointment_id],
        overlaps="hospital,patient,encounters,provider_staff",
    )
    provider_staff: Mapped["StaffProfile | None"] = relationship(
        foreign_keys=[hospital_id, provider_staff_id],
        overlaps="hospital,patient,encounters,appointment",
    )
    clinical_notes: Mapped[list["ClinicalNote"]] = relationship(
        back_populates="encounter",
        foreign_keys="ClinicalNote.encounter_id",
        primaryjoin="and_(Encounter.hospital_id == ClinicalNote.hospital_id, Encounter.id == ClinicalNote.encounter_id)",
        passive_deletes="all",
        overlaps="hospital,patient,appointment,provider_staff",
    )


class ClinicalNote(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Structured SOAP clinical note authored by a clinician for an encounter."""

    __tablename__ = "clinical_notes"
    __table_args__ = (
        CheckConstraint(
            "note_type IN ('soap', 'progress', 'discharge', 'other')",
            name="note_type_valid",
        ),
        CheckConstraint(
            "status IN ('draft', 'final', 'amended')",
            name="status_valid",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "patient_id"],
            ["patients.hospital_id", "patients.id"],
            ondelete="RESTRICT",
            name="fk_clinical_notes_hospital_patient",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "encounter_id"],
            ["encounters.hospital_id", "encounters.id"],
            ondelete="RESTRICT",
            name="fk_clinical_notes_hospital_encounter",
        ),
        UniqueConstraint("hospital_id", "id", name="uq_clinical_notes_hospital_id_id"),
        Index(
            "ix_clinical_notes_hospital_patient_created",
            "hospital_id",
            "patient_id",
            "created_at",
        ),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    patient_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    encounter_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    author_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    note_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="soap",
        server_default=sa_text("'soap'"),
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="draft",
        server_default=sa_text("'draft'"),
    )
    subjective: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=sa_text("''")
    )
    objective: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=sa_text("''")
    )
    vitals_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=sa_text("'{}'::jsonb")
    )
    assessment: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=sa_text("''")
    )
    plan: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=sa_text("''")
    )
    finalized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    hospital: Mapped["Hospital"] = relationship(
        overlaps="encounter,patient,clinical_notes"
    )
    patient: Mapped["Patient"] = relationship(
        foreign_keys=[hospital_id, patient_id],
        overlaps="hospital,encounter,clinical_notes",
    )
    encounter: Mapped["Encounter"] = relationship(
        back_populates="clinical_notes",
        foreign_keys=[hospital_id, encounter_id],
        overlaps="hospital,patient",
    )
    author: Mapped["User"] = relationship(foreign_keys=[author_user_id])
