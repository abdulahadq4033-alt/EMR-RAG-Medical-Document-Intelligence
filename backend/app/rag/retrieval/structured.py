"""Tenant- and patient-scoped structured PostgreSQL retrieval."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.clinical import ClinicalNote, Patient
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


def calculate_age_years(
    date_of_birth: date | datetime | str | None,
    *,
    reference_date: date | None = None,
) -> int | None:
    """Calculate exact completed age in years from DOB without guessing."""
    if date_of_birth is None:
        return None
    if isinstance(date_of_birth, datetime):
        dob = date_of_birth.date()
    elif isinstance(date_of_birth, date):
        dob = date_of_birth
    elif isinstance(date_of_birth, str):
        try:
            dob = date.fromisoformat(date_of_birth[:10])
        except ValueError:
            return None
    else:
        return None

    ref = reference_date or datetime.now(timezone.utc).date()
    if dob > ref:
        return None
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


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
        reference_date: date | None = None,
        encounter_id: UUID | None = None,
    ) -> StructuredRetrievalResult:
        """Fetch structured clinical records strictly scoped to an authorized patient."""
        patient = self.require_authorized_patient(
            hospital_id=hospital_id, patient_id=patient_id
        )
        encounters, _ = self.encounters.list_for_patient(
            hospital_id=hospital_id,
            patient_id=patient_id,
            limit=limit_per_type,
            offset=0,
        )
        effective_ref = reference_date
        age_basis = "current_utc_date"
        if effective_ref is None and encounter_id is not None:
            for enc in encounters:
                if enc.id == encounter_id and enc.started_at is not None:
                    effective_ref = enc.started_at.date()
                    age_basis = "encounter_date"
                    break
        if effective_ref is None:
            effective_ref = datetime.now(timezone.utc).date()

        dob_val = getattr(patient, "date_of_birth", None)
        age_years = calculate_age_years(dob_val, reference_date=effective_ref)
        dob_iso = (
            dob_val.isoformat()
            if isinstance(dob_val, (date, datetime))
            else (str(dob_val) if dob_val else None)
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
                    "date_of_birth": dob_iso,
                    "sex": patient.sex,
                    "calculated_age_years": age_years,
                    "age_reference_date": effective_ref.isoformat() if age_years is not None else None,
                    "age_basis": age_basis if age_years is not None else None,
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

        notes = list(
            self.db.execute(
                select(ClinicalNote)
                .where(
                    ClinicalNote.hospital_id == hospital_id,
                    ClinicalNote.patient_id == patient_id,
                )
                .order_by(ClinicalNote.created_at.desc(), ClinicalNote.id)
                .limit(limit_per_type)
            )
            .scalars()
            .all()
        )
        for note in notes:
            note_ts = note.finalized_at or note.created_at
            vitals = dict(note.vitals_json or {})
            sys_bp = vitals.get("systolic_bp_mmhg")
            dia_bp = vitals.get("diastolic_bp_mmhg")
            if sys_bp is not None and dia_bp is not None and "blood_pressure" not in vitals:
                vitals["blood_pressure"] = f"{sys_bp}/{dia_bp} mmHg"
            records.append(
                StructuredRecordItem(
                    record_type="clinical_note",
                    record_id=note.id,
                    timestamp=note_ts.isoformat() if note_ts else None,
                    status=note.status,
                    source_kind="structured_emr_record",
                    data={
                        "encounter_id": str(note.encounter_id),
                        "note_type": note.note_type,
                        "status": note.status,
                        "subjective": note.subjective,
                        "objective": note.objective,
                        "vitals": vitals,
                        "assessment": note.assessment,
                        "plan": note.plan,
                        "finalized_at": (
                            note.finalized_at.isoformat() if note.finalized_at else None
                        ),
                    },
                )
            )

        return StructuredRetrievalResult(patient=patient, records=tuple(records))
