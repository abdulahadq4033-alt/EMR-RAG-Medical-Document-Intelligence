"""Tenant-scoped SQLAlchemy repository for Patient records."""

from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.clinical import Patient


def _escape_like_term(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class PatientRepository:
    """Persistence helpers strictly scoped by hospital_id."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, *, hospital_id: UUID, patient_id: UUID) -> Patient | None:
        return self.db.execute(
            select(Patient).where(
                Patient.hospital_id == hospital_id,
                Patient.id == patient_id,
            )
        ).scalar_one_or_none()

    def get_by_mrn(
        self, *, hospital_id: UUID, medical_record_number: str
    ) -> Patient | None:
        return self.db.execute(
            select(Patient).where(
                Patient.hospital_id == hospital_id,
                Patient.medical_record_number == medical_record_number,
            )
        ).scalar_one_or_none()

    def list_for_hospital(
        self,
        *,
        hospital_id: UUID,
        search: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Patient], int]:
        base = select(Patient).where(Patient.hospital_id == hospital_id)
        if search:
            pattern = f"%{_escape_like_term(search)}%"
            base = base.where(
                or_(
                    Patient.medical_record_number.ilike(pattern, escape="\\"),
                    Patient.first_name.ilike(pattern, escape="\\"),
                    Patient.last_name.ilike(pattern, escape="\\"),
                )
            )
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(Patient.created_at.desc(), Patient.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total

    def add(self, patient: Patient) -> Patient:
        self.db.add(patient)
        self.db.flush()
        self.db.refresh(patient)
        return patient
