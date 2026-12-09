"""Deterministic, idempotent synthetic seed data for local development."""

from dataclasses import dataclass
import hashlib
import os
import secrets
from uuid import UUID, uuid5

from sqlalchemy import create_engine, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import (
    Department,
    Hospital,
    Permission,
    Role,
    User,
    UserHospitalMembership,
    UserRole,
)

# Fixed namespace UUID for deterministic synthetic seed identifiers
SEED_NAMESPACE = UUID("6f3e8c20-9a4e-4d91-9b0d-2c8d1f7a1000")
DISABLED_PASSWORD_SENTINEL = "!LOCAL_SEED_LOGIN_DISABLED"


def seed_uuid(key: str) -> UUID:
    """Return a deterministic UUIDv5 for a synthetic seed entity key."""
    return uuid5(SEED_NAMESPACE, key)


def hash_local_seed_password(raw_password: str | None) -> str:
    """Hash an optional local-only seed password, or return a non-loginable marker.

    Never hardcode passwords in source control. For local testing, callers may
    supply DEV_SEED_PASSWORD via environment variable.
    """
    if not raw_password:
        return DISABLED_PASSWORD_SENTINEL
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        raw_password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt$16384$8$1${salt.hex()}${derived.hex()}"


@dataclass(frozen=True)
class SeedSummary:
    """Counts of existing/seeded synthetic records after a seed run."""

    hospitals: int
    departments: int
    roles: int
    permissions: int
    users: int
    memberships: int
    user_roles: int


SYNTHETIC_HOSPITALS = (
    {
        "code": "SYNTH-HOSP-A",
        "name": "Synthetic General Hospital North",
        "status": "active",
    },
    {
        "code": "SYNTH-HOSP-B",
        "name": "Synthetic Regional Clinic South",
        "status": "active",
    },
)

SYNTHETIC_DEPARTMENTS = (
    ("SYNTH-HOSP-A", "CARD", "Cardiology"),
    ("SYNTH-HOSP-A", "LAB", "Pathology and Laboratory"),
    ("SYNTH-HOSP-A", "RAD", "Diagnostic Radiology"),
    ("SYNTH-HOSP-B", "GENMED", "General Medicine"),
)

SYNTHETIC_ROLES = (
    ("platform_admin", "Configure synthetic tenant instances and platform settings"),
    ("hospital_admin", "Manage users, departments, and tenant-level settings"),
    ("doctor", "View authorized patient records and inspect evidence"),
    ("nurse", "View assigned clinical records subject to policy"),
    ("records_staff", "Upload and manage documents within assigned scope"),
    ("auditor", "Read permitted audit events without unrestricted clinical access"),
)

SYNTHETIC_PERMISSIONS = (
    ("patients:read", "Read authorized synthetic patient records"),
    ("patients:write", "Create or update authorized synthetic patient records"),
    ("documents:read", "Read authorized document metadata and extracted pages"),
    ("documents:upload", "Upload PDF documents for authorized patients"),
    ("rag:query", "Run patient-scoped retrieval and grounded Q&A"),
    ("audit:read", "Read permitted tenant audit events"),
    ("tenant:manage", "Manage tenant memberships, departments, and roles"),
)

SYNTHETIC_USERS = (
    "synthetic.admin@emr-seed.invalid",
    "synthetic.doctor.north@emr-seed.invalid",
    "synthetic.nurse.north@emr-seed.invalid",
    "synthetic.records.north@emr-seed.invalid",
    "synthetic.doctor.south@emr-seed.invalid",
)

SYNTHETIC_MEMBERSHIPS = (
    ("synthetic.admin@emr-seed.invalid", "SYNTH-HOSP-A", "hospital_admin"),
    ("synthetic.doctor.north@emr-seed.invalid", "SYNTH-HOSP-A", "doctor"),
    ("synthetic.nurse.north@emr-seed.invalid", "SYNTH-HOSP-A", "nurse"),
    ("synthetic.records.north@emr-seed.invalid", "SYNTH-HOSP-A", "records_staff"),
    ("synthetic.doctor.south@emr-seed.invalid", "SYNTH-HOSP-B", "doctor"),
)


def _insert_if_missing(
    db: Session,
    model: type,
    values: dict,
    conflict_cols: list[str],
) -> None:
    stmt = (
        pg_insert(model)
        .values(**values)
        .on_conflict_do_nothing(index_elements=conflict_cols)
    )
    db.execute(stmt)


def seed_synthetic_data(
    db: Session,
    local_password: str | None = None,
) -> SeedSummary:
    """Idempotently seed synthetic hospitals, departments, users, roles, and memberships."""
    for hosp in SYNTHETIC_HOSPITALS:
        _insert_if_missing(
            db,
            Hospital,
            {
                "id": seed_uuid(f"hospital:{hosp['code']}"),
                "code": hosp["code"],
                "name": hosp["name"],
                "status": hosp["status"],
            },
            ["code"],
        )

    hospital_ids = dict(
        db.execute(
            select(Hospital.code, Hospital.id).where(
                Hospital.code.in_([h["code"] for h in SYNTHETIC_HOSPITALS])
            )
        ).all()
    )

    for hosp_code, dept_code, dept_name in SYNTHETIC_DEPARTMENTS:
        hosp_id = hospital_ids[hosp_code]
        db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hosp_id)},
        )
        _insert_if_missing(
            db,
            Department,
            {
                "id": seed_uuid(f"department:{hosp_code}:{dept_code}"),
                "hospital_id": hosp_id,
                "code": dept_code,
                "name": dept_name,
                "status": "active",
            },
            ["hospital_id", "code"],
        )

    for role_name, role_desc in SYNTHETIC_ROLES:
        _insert_if_missing(
            db,
            Role,
            {
                "id": seed_uuid(f"role:{role_name}"),
                "name": role_name,
                "description": role_desc,
            },
            ["name"],
        )

    role_ids = dict(
        db.execute(
            select(Role.name, Role.id).where(
                Role.name.in_([name for name, _ in SYNTHETIC_ROLES])
            )
        ).all()
    )

    for perm_code, perm_desc in SYNTHETIC_PERMISSIONS:
        _insert_if_missing(
            db,
            Permission,
            {
                "id": seed_uuid(f"permission:{perm_code}"),
                "code": perm_code,
                "description": perm_desc,
            },
            ["code"],
        )

    password_hash = hash_local_seed_password(local_password)
    for email in SYNTHETIC_USERS:
        _insert_if_missing(
            db,
            User,
            {
                "id": seed_uuid(f"user:{email}"),
                "email": email,
                "password_hash": password_hash,
                "status": "active",
            },
            ["email"],
        )

    user_ids = dict(
        db.execute(
            select(User.email, User.id).where(User.email.in_(SYNTHETIC_USERS))
        ).all()
    )

    for email, hosp_code, role_name in SYNTHETIC_MEMBERSHIPS:
        hosp_id = hospital_ids[hosp_code]
        user_id = user_ids[email]
        _insert_if_missing(
            db,
            UserHospitalMembership,
            {
                "id": seed_uuid(f"membership:{hosp_code}:{email}"),
                "hospital_id": hosp_id,
                "user_id": user_id,
                "status": "active",
            },
            ["hospital_id", "user_id"],
        )
        membership_id = db.execute(
            select(UserHospitalMembership.id).where(
                UserHospitalMembership.hospital_id == hosp_id,
                UserHospitalMembership.user_id == user_id,
            )
        ).scalar_one()

        db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hosp_id)},
        )
        _insert_if_missing(
            db,
            UserRole,
            {
                "id": seed_uuid(f"user_role:{hosp_code}:{email}:{role_name}"),
                "hospital_id": hosp_id,
                "membership_id": membership_id,
                "role_id": role_ids[role_name],
            },
            ["membership_id", "role_id"],
        )

    db.flush()

    return SeedSummary(
        hospitals=len(hospital_ids),
        departments=len(SYNTHETIC_DEPARTMENTS),
        roles=len(role_ids),
        permissions=len(SYNTHETIC_PERMISSIONS),
        users=len(user_ids),
        memberships=len(SYNTHETIC_MEMBERSHIPS),
        user_roles=len(SYNTHETIC_MEMBERSHIPS),
    )


def run_seed(settings: Settings | None = None) -> SeedSummary:
    """Execute idempotent synthetic seeding against the configured PostgreSQL DB."""
    cfg = settings or get_settings()
    engine = create_engine(cfg.alembic_database_url)
    local_password = os.environ.get("DEV_SEED_PASSWORD")
    try:
        with Session(engine) as db:
            summary = seed_synthetic_data(db, local_password=local_password)
            db.commit()
            return summary
    finally:
        engine.dispose()


if __name__ == "__main__":
    result = run_seed()
    print(f"Seed complete (idempotent): {result}")
