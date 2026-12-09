"""Tenant-scoped SQLAlchemy repository for Appointment records."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.clinical import Appointment, StaffProfile
from app.models.hospital import Department


class AppointmentRepository:
    """Persistence helpers for appointments scoped by hospital_id."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def department_exists(self, *, hospital_id: UUID, department_id: UUID) -> bool:
        return (
            self.db.execute(
                select(Department.id).where(
                    Department.hospital_id == hospital_id,
                    Department.id == department_id,
                )
            ).scalar_one_or_none()
            is not None
        )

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
    ) -> tuple[list[Appointment], int]:
        base = select(Appointment).where(
            Appointment.hospital_id == hospital_id,
            Appointment.patient_id == patient_id,
        )
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(Appointment.scheduled_start.desc(), Appointment.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total

    def add(self, appointment: Appointment) -> Appointment:
        self.db.add(appointment)
        self.db.flush()
        self.db.refresh(appointment)
        return appointment
