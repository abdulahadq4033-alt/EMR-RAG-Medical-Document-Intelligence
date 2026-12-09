"""Hospital and department ORM models representing tenant boundaries."""

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.identity import UserHospitalMembership


class Hospital(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Tenant root representing a hospital organization."""

    __tablename__ = "hospitals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'inactive', 'suspended')",
            name="status_valid",
        ),
        UniqueConstraint("code", name="uq_hospitals_code"),
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    departments: Mapped[list["Department"]] = relationship(
        back_populates="hospital",
        passive_deletes="all",
    )
    memberships: Mapped[list["UserHospitalMembership"]] = relationship(
        back_populates="hospital",
        passive_deletes="all",
    )


class Department(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Hospital department scoped to a single tenant."""

    __tablename__ = "departments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'inactive')",
            name="status_valid",
        ),
        UniqueConstraint("hospital_id", "code", name="uq_departments_hospital_id_code"),
        UniqueConstraint("hospital_id", "id", name="uq_departments_hospital_id_id"),
        Index("ix_departments_hospital_id", "hospital_id"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    hospital: Mapped["Hospital"] = relationship(back_populates="departments")
