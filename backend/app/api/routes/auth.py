"""Authentication endpoints for bearer token sign-in, current session info, and sign-out."""

import re
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.dependencies.auth import AuthenticatedPrincipal, get_current_principal
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.security import create_access_token, verify_password
from app.database.connection import get_db
from app.models.hospital import Hospital
from app.models.identity import Role, User, UserHospitalMembership, UserRole

router = APIRouter(prefix="/auth", tags=["auth"])


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class LoginRequest(BaseModel):
    """Email + password authentication payload."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=1, max_length=256)
    hospital_code: str | None = Field(default=None, max_length=64)

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _EMAIL_RE.fullmatch(normalized):
            raise ValueError("Invalid email address format.")
        return normalized


class AuthenticatedUserInfo(BaseModel):
    """Non-sensitive authenticated user metadata."""

    id: UUID
    email: str
    status: str


class AuthenticatedHospitalInfo(BaseModel):
    """Tenant context bound to the authenticated session."""

    id: UUID
    code: str
    name: str


class AuthSessionResponse(BaseModel):
    """Session profile returned by /auth/me."""

    user: AuthenticatedUserInfo
    hospital: AuthenticatedHospitalInfo
    roles: list[str]


class LoginResponse(AuthSessionResponse):
    """Bearer token login response."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    """Verify credentials against User.password_hash and issue a scoped JWT."""
    normalized_email = payload.email.strip().lower()
    user = db.execute(
        select(User).where(User.email == normalized_email)
    ).scalar_one_or_none()

    if (
        user is None
        or user.status != "active"
        or not verify_password(payload.password, user.password_hash)
    ):
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHENTICATED",
            message="Invalid email or password.",
        )

    stmt = (
        select(UserHospitalMembership, Hospital)
        .join(Hospital, Hospital.id == UserHospitalMembership.hospital_id)
        .where(
            UserHospitalMembership.user_id == user.id,
            UserHospitalMembership.status == "active",
            Hospital.status == "active",
        )
        .order_by(Hospital.code.asc())
    )
    if payload.hospital_code:
        stmt = stmt.where(Hospital.code == payload.hospital_code.strip())

    membership_row = db.execute(stmt).first()
    if membership_row is None:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="User does not have an active membership for the requested hospital.",
        )

    membership, hospital = membership_row
    db.execute(
        text("SELECT set_config('app.current_hospital_id', :hid, true)"),
        {"hid": str(hospital.id)},
    )
    role_names = sorted(
        db.execute(
            select(Role.name)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.hospital_id == hospital.id,
                UserRole.membership_id == membership.id,
            )
        )
        .scalars()
        .all()
    )

    try:
        token = create_access_token(
            user_id=user.id,
            hospital_id=hospital.id,
            settings=settings,
        )
    except ValueError as exc:
        raise AppError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="AUTH_NOT_CONFIGURED",
            message="Authentication signing key is not configured.",
        ) from exc

    return LoginResponse(
        access_token=token,
        token_type="bearer",
        expires_in=settings.JWT_EXPIRE_MINUTES * 60,
        user=AuthenticatedUserInfo(id=user.id, email=user.email, status=user.status),
        hospital=AuthenticatedHospitalInfo(
            id=hospital.id, code=hospital.code, name=hospital.name
        ),
        roles=role_names,
    )


@router.get("/me", response_model=AuthSessionResponse)
def read_current_session(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db),
) -> AuthSessionResponse:
    """Return the authenticated user, active hospital tenant, and role list."""
    user = db.execute(select(User).where(User.id == principal.user_id)).scalar_one()
    hospital = db.execute(
        select(Hospital).where(Hospital.id == principal.hospital_id)
    ).scalar_one()

    return AuthSessionResponse(
        user=AuthenticatedUserInfo(id=user.id, email=user.email, status=user.status),
        hospital=AuthenticatedHospitalInfo(
            id=hospital.id, code=hospital.code, name=hospital.name
        ),
        roles=sorted(principal.roles),
    )


@router.post("/logout")
def logout(
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> dict[str, str]:
    """Acknowledge client sign-out for stateless bearer sessions."""
    return {"status": "logged_out"}
