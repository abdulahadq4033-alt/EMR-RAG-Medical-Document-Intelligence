"""Tenant-scoped business logic for patients, appointments, and encounters."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.clinical import Appointment, ClinicalNote, Encounter, Patient
from app.modules.appointments.repository import AppointmentRepository
from app.modules.appointments.schemas import AppointmentCreate
from app.modules.encounters.repository import EncounterRepository
from app.modules.encounters.schemas import (
    ClinicalNoteCreate,
    ClinicalNoteUpdate,
    EncounterCreate,
)
from app.modules.patients.repository import PatientRepository
from app.modules.patients.schemas import (
    PatientCreate,
    PatientTimelineResponse,
    PatientUpdate,
    TimelineItem,
)


class ClinicalRecordService:
    """Service layer enforcing hospital isolation and clinical record invariants."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.patients = PatientRepository(db)
        self.appointments = AppointmentRepository(db)
        self.encounters = EncounterRepository(db)

    def _require_patient(self, *, hospital_id: UUID, patient_id: UUID) -> Patient:
        patient = self.patients.get_by_id(
            hospital_id=hospital_id, patient_id=patient_id
        )
        if patient is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Patient record was not found.",
            )
        return patient

    def _verify_optional_staff(
        self, *, hospital_id: UUID, provider_staff_id: UUID | None
    ) -> None:
        if provider_staff_id is None:
            return
        if not self.appointments.staff_exists(
            hospital_id=hospital_id, staff_id=provider_staff_id
        ):
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Provider staff profile was not found in this hospital.",
            )

    def list_patients(
        self,
        *,
        hospital_id: UUID,
        search: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Patient], int]:
        return self.patients.list_for_hospital(
            hospital_id=hospital_id, search=search, limit=limit, offset=offset
        )

    def get_patient(self, *, hospital_id: UUID, patient_id: UUID) -> Patient:
        return self._require_patient(hospital_id=hospital_id, patient_id=patient_id)

    def create_patient(
        self, *, hospital_id: UUID, payload: PatientCreate
    ) -> Patient:
        existing = self.patients.get_by_mrn(
            hospital_id=hospital_id,
            medical_record_number=payload.medical_record_number,
        )
        if existing is not None:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="STATE_CONFLICT",
                message="A patient with this medical record number already exists.",
            )

        patient = Patient(
            hospital_id=hospital_id,
            medical_record_number=payload.medical_record_number,
            first_name=payload.first_name,
            last_name=payload.last_name,
            date_of_birth=payload.date_of_birth,
            sex=payload.sex,
        )
        try:
            created = self.patients.add(patient)
            self.db.commit()
            return created
        except IntegrityError as exc:
            self.db.rollback()
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="STATE_CONFLICT",
                message="A patient with this medical record number already exists.",
            ) from exc

    def update_patient(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        payload: PatientUpdate,
    ) -> Patient:
        patient = self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(patient, field, value)
        self.db.flush()
        self.db.refresh(patient)
        self.db.commit()
        return patient

    def list_appointments(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Appointment], int]:
        self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
        return self.appointments.list_for_patient(
            hospital_id=hospital_id,
            patient_id=patient_id,
            limit=limit,
            offset=offset,
        )

    def create_appointment(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        payload: AppointmentCreate,
    ) -> Appointment:
        self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
        if not self.appointments.department_exists(
            hospital_id=hospital_id, department_id=payload.department_id
        ):
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Department was not found in this hospital.",
            )
        self._verify_optional_staff(
            hospital_id=hospital_id, provider_staff_id=payload.provider_staff_id
        )

        appointment = Appointment(
            hospital_id=hospital_id,
            patient_id=patient_id,
            department_id=payload.department_id,
            provider_staff_id=payload.provider_staff_id,
            scheduled_start=payload.scheduled_start,
            scheduled_end=payload.scheduled_end,
            reason=payload.reason,
        )
        created = self.appointments.add(appointment)
        self.db.commit()
        return created

    def list_encounters(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Encounter], int]:
        self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
        return self.encounters.list_for_patient(
            hospital_id=hospital_id,
            patient_id=patient_id,
            limit=limit,
            offset=offset,
        )

    def create_encounter(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        payload: EncounterCreate,
    ) -> Encounter:
        self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
        if payload.appointment_id is not None:
            appt = self.encounters.get_appointment_for_patient(
                hospital_id=hospital_id,
                patient_id=patient_id,
                appointment_id=payload.appointment_id,
            )
            if appt is None:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Appointment was not found for this patient in this hospital.",
                )
        self._verify_optional_staff(
            hospital_id=hospital_id, provider_staff_id=payload.provider_staff_id
        )

        encounter = Encounter(
            hospital_id=hospital_id,
            patient_id=patient_id,
            appointment_id=payload.appointment_id,
            provider_staff_id=payload.provider_staff_id,
            encounter_type=payload.encounter_type,
            started_at=payload.started_at,
            ended_at=payload.ended_at,
            chief_complaint=payload.chief_complaint,
            status=payload.status,
        )
        created = self.encounters.add(encounter)
        self.db.commit()
        return created

    def get_patient_timeline(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
    ) -> PatientTimelineResponse:
        self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
        appointments, _ = self.appointments.list_for_patient(
            hospital_id=hospital_id, patient_id=patient_id, limit=100, offset=0
        )
        encounters, _ = self.encounters.list_for_patient(
            hospital_id=hospital_id, patient_id=patient_id, limit=100, offset=0
        )

        items: list[TimelineItem] = [
            TimelineItem(
                item_type="appointment",
                id=a.id,
                occurred_at=a.scheduled_start,
                status=a.status,
                summary=a.reason or "Scheduled appointment",
            )
            for a in appointments
        ] + [
            TimelineItem(
                item_type="encounter",
                id=e.id,
                occurred_at=e.started_at,
                status=e.status,
                summary=e.chief_complaint or f"{e.encounter_type} encounter",
            )
            for e in encounters
        ]
        items.sort(key=lambda item: item.occurred_at, reverse=True)
        return PatientTimelineResponse(patient_id=patient_id, items=items)

    def list_all_encounters(
        self,
        *,
        hospital_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Encounter], int]:
        return self.encounters.list_for_hospital(
            hospital_id=hospital_id, limit=limit, offset=offset
        )

    def list_clinical_notes(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ClinicalNote], int]:
        if patient_id is not None:
            self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
            return self.encounters.list_notes_for_patient(
                hospital_id=hospital_id,
                patient_id=patient_id,
                limit=limit,
                offset=offset,
            )
        return self.encounters.list_notes_for_hospital(
            hospital_id=hospital_id, limit=limit, offset=offset
        )

    def create_clinical_note(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        author_user_id: UUID,
        payload: ClinicalNoteCreate,
    ) -> ClinicalNote:
        self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
        now = datetime.now(timezone.utc)

        encounter_id = payload.encounter_id
        if encounter_id is not None:
            enc = self.encounters.get_by_id(
                hospital_id=hospital_id, encounter_id=encounter_id
            )
            if enc is None or enc.patient_id != patient_id:
                raise AppError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message="Encounter was not found for this patient.",
                )
        else:
            enc = Encounter(
                hospital_id=hospital_id,
                patient_id=patient_id,
                encounter_type=payload.encounter_type,
                started_at=payload.started_at or now,
                chief_complaint=payload.subjective[:300] if payload.subjective else None,
                status="finished" if payload.status == "final" else "in_progress",
            )
            created_enc = self.encounters.add(enc)
            encounter_id = created_enc.id

        note = ClinicalNote(
            hospital_id=hospital_id,
            patient_id=patient_id,
            encounter_id=encounter_id,
            author_user_id=author_user_id,
            note_type=payload.note_type,
            status=payload.status,
            subjective=payload.subjective,
            objective=payload.objective,
            vitals_json=payload.vitals.model_dump(exclude_none=True),
            assessment=payload.assessment,
            plan=payload.plan,
            finalized_at=now if payload.status == "final" else None,
        )
        created = self.encounters.add_note(note)
        self.db.commit()
        return created

    def update_clinical_note(
        self,
        *,
        hospital_id: UUID,
        note_id: UUID,
        payload: ClinicalNoteUpdate,
    ) -> ClinicalNote:
        note = self.encounters.get_note_by_id(
            hospital_id=hospital_id, note_id=note_id
        )
        if note is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Clinical note was not found.",
            )
        if note.status == "final":
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="STATE_CONFLICT",
                message="Finalized clinical notes cannot be overwritten.",
            )

        if payload.subjective is not None:
            note.subjective = payload.subjective
        if payload.objective is not None:
            note.objective = payload.objective
        if payload.vitals is not None:
            note.vitals_json = payload.vitals.model_dump(exclude_none=True)
        if payload.assessment is not None:
            note.assessment = payload.assessment
        if payload.plan is not None:
            note.plan = payload.plan

        if payload.status == "final":
            if not (
                note.subjective.strip()
                and note.assessment.strip()
                and note.plan.strip()
            ):
                raise AppError(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="VALIDATION_ERROR",
                    message="Finalizing a SOAP note requires subjective, assessment, and plan sections.",
                )
            note.status = "final"
            note.finalized_at = datetime.now(timezone.utc)

        self.db.flush()
        self.db.refresh(note)
        self.db.commit()
        return note
