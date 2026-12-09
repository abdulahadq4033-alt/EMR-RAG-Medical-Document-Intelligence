"""FastAPI authentication, tenant membership, and RLS context dependencies."""

from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.security import TokenValidationError, decode_access_token
from app.database.connection import get_db
from app.models.hospital import Hospital
from app.models.identity import Role, User, UserHospitalMembership, UserRole

_bearer_scheme = HTTPBearer(auto_error=False)

CLINICAL_READ_ROLES = frozenset(
    {"platform_admin", "hospital_admin", "doctor", "nurse", "records_staff"}
)
CLINICAL_WRITE_ROLES = frozenset(
    {"platform_admin", "hospital_admin", "doctor", "nurse", "records_staff"}
)
DOCUMENT_UPLOAD_ROLES = frozenset(
    {"platform_admin", "hospital_admin", "doctor", "records_staff"}
)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Verified server-side identity, active tenant membership, and role set."""

    user_id: UUID
    hospital_id: UUID
    membership_id: UUID
    roles: frozenset[str]


def get_current_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> AuthenticatedPrincipal:
    """Resolve bearer JWT, validate active DB membership/roles, and set RLS context."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHENTICATED",
            message="Authentication credentials were not provided.",
        )

    try:
        claims = decode_access_token(credentials.credentials, settings)
    except (TokenValidationError, ValueError) as exc:
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHENTICATED",
            message="Invalid or expired authentication credentials.",
        ) from exc

    row = db.execute(
        select(
            User.status.label("user_status"),
            Hospital.status.label("hospital_status"),
            UserHospitalMembership.id.label("membership_id"),
            UserHospitalMembership.status.label("membership_status"),
        )
        .select_from(UserHospitalMembership)
        .join(User, User.id == UserHospitalMembership.user_id)
        .join(Hospital, Hospital.id == UserHospitalMembership.hospital_id)
        .where(
            UserHospitalMembership.user_id == claims.user_id,
            UserHospitalMembership.hospital_id == claims.hospital_id,
        )
    ).first()

    if (
        row is None
        or row.user_status != "active"
        or row.hospital_status != "active"
        or row.membership_status != "active"
    ):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="User does not have an active membership for this hospital.",
        )

    # Establish transaction-local tenant context before querying RLS-protected user_roles
    db.execute(
        text("SELECT set_config('app.current_hospital_id', :hid, true)"),
        {"hid": str(claims.hospital_id)},
    )

    role_names = frozenset(
        db.execute(
            select(Role.name)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.hospital_id == claims.hospital_id,
                UserRole.membership_id == row.membership_id,
            )
        )
        .scalars()
        .all()
    )

    return AuthenticatedPrincipal(
        user_id=claims.user_id,
        hospital_id=claims.hospital_id,
        membership_id=row.membership_id,
        roles=role_names,
    )


def require_clinical_read(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> AuthenticatedPrincipal:
    """Require an authorized clinical or administrative role (denies auditor/roleless)."""
    if not (principal.roles & CLINICAL_READ_ROLES):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="Insufficient role permissions to access patient clinical records.",
        )
    return principal


def require_clinical_write(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> AuthenticatedPrincipal:
    """Require an authorized role to create or update patient clinical records."""
    if not (principal.roles & CLINICAL_WRITE_ROLES):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="Insufficient role permissions to modify patient clinical records.",
        )
    return principal


def require_document_upload(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> AuthenticatedPrincipal:
    """Require an authorized role to upload patient documents."""
    if not (principal.roles & DOCUMENT_UPLOAD_ROLES):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="Insufficient role permissions to upload patient documents.",
        )
    return principal
