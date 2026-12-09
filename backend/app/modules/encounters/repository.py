"""Tenant-scoped SQLAlchemy repository for Encounter records."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.clinical import Appointment, ClinicalNote, Encounter, StaffProfile


class EncounterRepository:
    """Persistence helpers for clinical encounters scoped by hospital_id."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_appointment_for_patient(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        appointment_id: UUID,
    ) -> Appointment | None:
        return self.db.execute(
            select(Appointment).where(
                Appointment.hospital_id == hospital_id,
                Appointment.patient_id == patient_id,
                Appointment.id == appointment_id,
            )
        ).scalar_one_or_none()

    def staff_exists(self, *, hospital_id: UUID, staff_id: UUID) -> bool:
        return (
            self.db.execute(
                select(StaffProfile.id).where(
                    StaffProfile.hospital_id == hospital_id,
                    StaffProfile.id == staff_id,
                )
            ).scalar_one_or_none()
            is not None
        )

    def list_for_patient(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Encounter], int]:
        base = select(Encounter).where(
            Encounter.hospital_id == hospital_id,
            Encounter.patient_id == patient_id,
        )
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(Encounter.started_at.desc(), Encounter.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total

    def add(self, encounter: Encounter) -> Encounter:
        self.db.add(encounter)
        self.db.flush()
        self.db.refresh(encounter)
        return encounter

    def list_for_hospital(
        self,
        *,
        hospital_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Encounter], int]:
        base = select(Encounter).where(Encounter.hospital_id == hospital_id)
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(Encounter.started_at.desc(), Encounter.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total

    def get_by_id(self, *, hospital_id: UUID, encounter_id: UUID) -> Encounter | None:
        return self.db.execute(
            select(Encounter).where(
                Encounter.hospital_id == hospital_id,
                Encounter.id == encounter_id,
            )
        ).scalar_one_or_none()

    def list_notes_for_patient(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ClinicalNote], int]:
        base = select(ClinicalNote).where(
            ClinicalNote.hospital_id == hospital_id,
            ClinicalNote.patient_id == patient_id,
        )
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(ClinicalNote.created_at.desc(), ClinicalNote.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total

    def list_notes_for_hospital(
        self,
        *,
        hospital_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ClinicalNote], int]:
        base = select(ClinicalNote).where(ClinicalNote.hospital_id == hospital_id)
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(ClinicalNote.created_at.desc(), ClinicalNote.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total

    def get_note_by_id(
        self, *, hospital_id: UUID, note_id: UUID
    ) -> ClinicalNote | None:
        return self.db.execute(
            select(ClinicalNote).where(
                ClinicalNote.hospital_id == hospital_id,
                ClinicalNote.id == note_id,
            )
        ).scalar_one_or_none()

    def add_note(self, note: ClinicalNote) -> ClinicalNote:
        self.db.add(note)
        self.db.flush()
        self.db.refresh(note)
        return note
