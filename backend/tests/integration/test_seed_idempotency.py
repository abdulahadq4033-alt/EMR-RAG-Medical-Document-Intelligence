"""Integration tests verifying Task 05 synthetic seeding idempotency and RLS."""

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.database.seed import (
    SYNTHETIC_DEPARTMENTS,
    SYNTHETIC_HOSPITALS,
    SYNTHETIC_MEMBERSHIPS,
    SYNTHETIC_PERMISSIONS,
    SYNTHETIC_ROLES,
    SYNTHETIC_USERS,
    run_seed,
    seed_synthetic_data,
)
from app.models import (
    Department,
    Hospital,
    Permission,
    Role,
    User,
    UserHospitalMembership,
    UserRole,
)


def _count_rows(db: Session, model: type) -> int:
    return db.execute(select(func.count()).select_from(model)).scalar_one()


@pytest.mark.integration
def test_seed_is_idempotent_and_relationships_are_valid() -> None:
    settings = get_settings()
    admin_engine = create_engine(settings.alembic_database_url)

    try:
        with admin_engine.connect() as conn:
            tx = conn.begin()
            db = Session(bind=conn)
            try:
                summary_1 = seed_synthetic_data(db)
                counts_1 = {
                    "hospitals": _count_rows(db, Hospital),
                    "departments": _count_rows(db, Department),
                    "roles": _count_rows(db, Role),
                    "permissions": _count_rows(db, Permission),
                    "users": _count_rows(db, User),
                    "memberships": _count_rows(db, UserHospitalMembership),
                    "user_roles": _count_rows(db, UserRole),
                }

                # Second execution must not duplicate any rows
                summary_2 = seed_synthetic_data(db)
                counts_2 = {
                    "hospitals": _count_rows(db, Hospital),
                    "departments": _count_rows(db, Department),
                    "roles": _count_rows(db, Role),
                    "permissions": _count_rows(db, Permission),
                    "users": _count_rows(db, User),
                    "memberships": _count_rows(db, UserHospitalMembership),
                    "user_roles": _count_rows(db, UserRole),
                }

                assert summary_1 == summary_2
                assert counts_1 == counts_2
                assert counts_2["hospitals"] >= len(SYNTHETIC_HOSPITALS)
                assert counts_2["departments"] >= len(SYNTHETIC_DEPARTMENTS)
                assert counts_2["roles"] >= len(SYNTHETIC_ROLES)
                assert counts_2["permissions"] >= len(SYNTHETIC_PERMISSIONS)
                assert counts_2["users"] >= len(SYNTHETIC_USERS)
                assert counts_2["memberships"] >= len(SYNTHETIC_MEMBERSHIPS)
                assert counts_2["user_roles"] >= len(SYNTHETIC_MEMBERSHIPS)

                # Every UserRole must match its membership's hospital_id
                mismatches = db.execute(
                    select(UserRole.id)
                    .join(
                        UserHospitalMembership,
                        UserRole.membership_id == UserHospitalMembership.id,
                    )
                    .where(UserRole.hospital_id != UserHospitalMembership.hospital_id)
                ).all()
                assert mismatches == []
            finally:
                db.close()
                tx.rollback()
    finally:
        admin_engine.dispose()


@pytest.mark.integration
def test_emr_app_sees_only_scoped_synthetic_departments_after_seed() -> None:
    settings = get_settings()
    admin_engine = create_engine(settings.alembic_database_url)
    try:
        with Session(admin_engine) as admin_db:
            hosp_a = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-A")
            ).scalar_one_or_none()
            if hosp_a is None:
                run_seed(settings)
                hosp_a = admin_db.execute(
                    select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-A")
                ).scalar_one()
            hosp_b = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-B")
            ).scalar_one()

        with SessionLocal() as app_db:
            app_db.execute(
                text("SELECT set_config('app.current_hospital_id', :hid, true)"),
                {"hid": str(hosp_a)},
            )
            a_codes = sorted(
                app_db.execute(select(Department.code)).scalars().all()
            )
            assert a_codes == ["CARD", "LAB", "RAD"]
            app_db.rollback()

            app_db.execute(
                text("SELECT set_config('app.current_hospital_id', :hid, true)"),
                {"hid": str(hosp_b)},
            )
            b_codes = sorted(
                app_db.execute(select(Department.code)).scalars().all()
            )
            assert b_codes == ["GENMED"]
            app_db.rollback()
    finally:
        admin_engine.dispose()
