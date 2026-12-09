"""Tenant- and patient-scoped structured PostgreSQL retrieval."""

from dataclasses import dataclass
from uuid import UUID

from fastapi import status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.clinical import Patient
from app.modules.appointments.repository import AppointmentRepository
from app.modules.documents.repository import DocumentRepository
from app.modules.encounters.repository import EncounterRepository
from app.modules.patients.repository import PatientRepository


@dataclass(frozen=True)
class StructuredRecordItem:
    """Authorized structured EMR record tagged distinctly from document text."""

    record_type: str
    record_id: UUID
    timestamp: str | None
    status: str
    source_kind: str
    data: dict[str, object]


@dataclass(frozen=True)
class StructuredRetrievalResult:
    """Patient-scoped structured EMR records retrieved from PostgreSQL."""

    patient: Patient
    records: tuple[StructuredRecordItem, ...]


class StructuredRetriever:
    """Retrieves authorized patient, appointment, encounter, and document metadata."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.patients = PatientRepository(db)
        self.appointments = AppointmentRepository(db)
        self.encounters = EncounterRepository(db)
        self.documents = DocumentRepository(db)

    def _set_tenant_context(self, hospital_id: UUID) -> None:
        self.db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hospital_id)},
        )

    def require_authorized_patient(
        self, *, hospital_id: UUID, patient_id: UUID
    ) -> Patient:
        """Authorize patient ownership within tenant before any retrieval."""
        self._set_tenant_context(hospital_id)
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

    def retrieve(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        limit_per_type: int = 20,
    ) -> StructuredRetrievalResult:
        """Fetch structured clinical records strictly scoped to an authorized patient."""
        patient = self.require_authorized_patient(
            hospital_id=hospital_id, patient_id=patient_id
        )
        records: list[StructuredRecordItem] = [
            StructuredRecordItem(
                record_type="patient",
                record_id=patient.id,
                timestamp=patient.updated_at.isoformat() if patient.updated_at else None,
                status=patient.status,
                source_kind="structured_emr_record",
                data={
                    "medical_record_number": patient.medical_record_number,
                    "first_name": patient.first_name,
                    "last_name": patient.last_name,
                    "date_of_birth": patient.date_of_birth.isoformat(),
                    "sex": patient.sex,
                },
            )
        ]

        appointments, _ = self.appointments.list_for_patient(
            hospital_id=hospital_id,
            patient_id=patient_id,
            limit=limit_per_type,
            offset=0,
        )
        for appt in appointments:
            records.append(
                StructuredRecordItem(
                    record_type="appointment",
                    record_id=appt.id,
                    timestamp=appt.scheduled_start.isoformat(),
                    status=appt.status,
                    source_kind="structured_emr_record",
                    data={
                        "department_id": str(appt.department_id),
                        "scheduled_start": appt.scheduled_start.isoformat(),
                        "scheduled_end": appt.scheduled_end.isoformat(),
                        "reason": appt.reason,
                    },
                )
            )

        encounters, _ = self.encounters.list_for_patient(
            hospital_id=hospital_id,
            patient_id=patient_id,
            limit=limit_per_type,
            offset=0,
        )
        for enc in encounters:
            records.append(
                StructuredRecordItem(
                    record_type="encounter",
                    record_id=enc.id,
                    timestamp=enc.started_at.isoformat(),
                    status=enc.status,
                    source_kind="structured_emr_record",
                    data={
                        "encounter_type": enc.encounter_type,
                        "appointment_id": (
                            str(enc.appointment_id) if enc.appointment_id else None
                        ),
                        "started_at": enc.started_at.isoformat(),
                        "ended_at": enc.ended_at.isoformat() if enc.ended_at else None,
                        "chief_complaint": enc.chief_complaint,
                    },
                )
            )

        docs, _ = self.documents.list_for_patient(
            hospital_id=hospital_id,
            patient_id=patient_id,
            limit=limit_per_type,
            offset=0,
        )
        for doc in docs:
            records.append(
                StructuredRecordItem(
                    record_type="document_metadata",
                    record_id=doc.id,
                    timestamp=doc.created_at.isoformat() if doc.created_at else None,
                    status=doc.status,
                    source_kind="structured_emr_record",
                    data={
                        "document_type": doc.document_type,
                        "display_name": doc.display_name,
                    },
                )
            )

        return StructuredRetrievalResult(patient=patient, records=tuple(records))
