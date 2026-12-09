"""Identity, role, permission, and tenant-membership ORM models."""

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.hospital import Hospital


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Authenticated user account (stores password hashes only, never plaintext)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'inactive', 'locked')",
            name="status_valid",
        ),
        UniqueConstraint("email", name="uq_users_email"),
    )

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    memberships: Mapped[list["UserHospitalMembership"]] = relationship(
        back_populates="user",
        passive_deletes="all",
    )


class Role(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Catalog of authorization roles."""

    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("name", name="uq_roles_name"),)

    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    user_roles: Mapped[list["UserRole"]] = relationship(
        back_populates="role",
        passive_deletes="all",
    )


class Permission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Fine-grained permission catalog."""

    __tablename__ = "permissions"
    __table_args__ = (UniqueConstraint("code", name="uq_permissions_code"),)

    code: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)


class UserHospitalMembership(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Associates a user with a hospital tenant."""

    __tablename__ = "user_hospital_memberships"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'inactive', 'suspended')",
            name="status_valid",
        ),
        UniqueConstraint(
            "hospital_id",
            "user_id",
            name="uq_user_hospital_memberships_hospital_id_user_id",
        ),
        UniqueConstraint(
            "hospital_id",
            "id",
            name="uq_user_hospital_memberships_hospital_id_id",
        ),
        Index("ix_user_hospital_memberships_user_id", "user_id"),
        Index("ix_user_hospital_memberships_hospital_id", "hospital_id"),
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
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default=text("'active'"),
    )

    user: Mapped["User"] = relationship(back_populates="memberships")
    hospital: Mapped["Hospital"] = relationship(back_populates="memberships")
    user_roles: Mapped[list["UserRole"]] = relationship(
        back_populates="membership",
        foreign_keys="UserRole.membership_id",
        primaryjoin="and_(UserHospitalMembership.hospital_id == UserRole.hospital_id, UserHospitalMembership.id == UserRole.membership_id)",
        passive_deletes="all",
    )


class UserRole(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Assigns a role to a tenant-scoped user-hospital membership."""

    __tablename__ = "user_roles"
    __table_args__ = (
        ForeignKeyConstraint(
            ["hospital_id", "membership_id"],
            [
                "user_hospital_memberships.hospital_id",
                "user_hospital_memberships.id",
            ],
            ondelete="RESTRICT",
            name="fk_user_roles_hospital_membership",
        ),
        UniqueConstraint(
            "membership_id",
            "role_id",
            name="uq_user_roles_membership_id_role_id",
        ),
        Index("ix_user_roles_hospital_id", "hospital_id"),
        Index("ix_user_roles_membership_id", "membership_id"),
        Index("ix_user_roles_role_id", "role_id"),
    )

    hospital_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("hospitals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    membership_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    role_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("roles.id", ondelete="RESTRICT"),
        nullable=False,
    )

    hospital: Mapped["Hospital"] = relationship(overlaps="membership,user_roles")
    membership: Mapped["UserHospitalMembership"] = relationship(
        back_populates="user_roles",
        foreign_keys=[hospital_id, membership_id],
        overlaps="hospital",
    )
    role: Mapped["Role"] = relationship(back_populates="user_roles")
