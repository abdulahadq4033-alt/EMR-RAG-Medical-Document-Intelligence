"""Unit tests for Task 06 clinical ORM models, Pydantic schemas, and JWT helpers."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4
import warnings

from pydantic import ValidationError
import pytest
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import configure_mappers

from app.core.config import Settings
from app.core.security import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
)
from app.database.base import Base
import app.models  # noqa: F401
from app.models import Appointment, Encounter, Patient, StaffProfile
from app.modules.appointments.schemas import AppointmentCreate
from app.modules.encounters.schemas import EncounterCreate


def test_all_clinical_and_tenant_mappers_configure_without_warnings() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        configure_mappers()


def test_task06_tables_registered_with_restrict_fks() -> None:
    expected = {
        "hospitals",
        "departments",
        "users",
        "roles",
        "permissions",
        "user_hospital_memberships",
        "user_roles",
        "staff_profiles",
        "patients",
        "appointments",
        "encounters",
    }
    assert expected.issubset(set(Base.metadata.tables.keys()))

    for tbl_name in ("staff_profiles", "patients", "appointments", "encounters"):
        table = Base.metadata.tables[tbl_name]
        for fk in table.foreign_keys:
            assert fk.ondelete == "RESTRICT"


def test_composite_tenant_fks_exist_on_clinical_tables() -> None:
    staff_fks = {fk.name for fk in StaffProfile.__table__.foreign_key_constraints}
    assert "fk_staff_profiles_hospital_department" in staff_fks

    appt_fks = {fk.name for fk in Appointment.__table__.foreign_key_constraints}
    assert {
        "fk_appointments_hospital_patient",
        "fk_appointments_hospital_department",
        "fk_appointments_hospital_provider_staff",
    }.issubset(appt_fks)

    enc_fks = {fk.name for fk in Encounter.__table__.foreign_key_constraints}
    assert {
        "fk_encounters_hospital_patient",
        "fk_encounters_hospital_appointment",
        "fk_encounters_hospital_provider_staff",
    }.issubset(enc_fks)

    patient_uqs = {c.name for c in Patient.__table__.constraints}
    assert "uq_patients_hospital_id_mrn" in patient_uqs
    assert "uq_patients_hospital_id_id" in patient_uqs


def test_jwt_create_and_decode_roundtrip_and_rejection() -> None:
    settings = Settings(
        _env_file=None,
        POSTGRES_PASSWORD="x",
        EMR_APP_PASSWORD="x",
        JWT_SECRET_KEY="test-jwt-secret-key-at-least-32-bytes-long",
    )
    uid = uuid4()
    hid = uuid4()
    token = create_access_token(user_id=uid, hospital_id=hid, settings=settings)
    claims = decode_access_token(token, settings)
    assert claims.user_id == uid
    assert claims.hospital_id == hid

    # Tampered signature rejected
    header, payload, sig = token.split(".")
    tampered = f"{header}.{payload}.{'A' * len(sig)}"
    with pytest.raises(TokenValidationError, match="signature"):
        decode_access_token(tampered, settings)

    # Expired token rejected
    expired = create_access_token(
        user_id=uid,
        hospital_id=hid,
        settings=settings,
        expires_delta=timedelta(seconds=-10),
    )
    with pytest.raises(TokenValidationError, match="expired"):
        decode_access_token(expired, settings)


def test_appointment_and_encounter_time_window_validation() -> None:
    now = datetime.now(timezone.utc)
    with pytest.raises(ValidationError, match="scheduled_end"):
        AppointmentCreate(
            department_id=uuid4(),
            scheduled_start=now,
            scheduled_end=now,
        )

    with pytest.raises(ValidationError, match="ended_at"):
        EncounterCreate(
            started_at=now,
            ended_at=now - timedelta(minutes=5),
        )
