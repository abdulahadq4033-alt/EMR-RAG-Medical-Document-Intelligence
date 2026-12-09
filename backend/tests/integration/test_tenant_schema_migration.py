"""Integration tests for Task 04 constraints and PostgreSQL RLS isolation."""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import SessionLocal
from app.models import Department, Hospital, Role, User, UserHospitalMembership, UserRole


@pytest.mark.integration
def test_cross_tenant_composite_fk_and_constraints_rejected() -> None:
    settings = get_settings()
    admin_engine = create_engine(settings.alembic_database_url)
    try:
        with admin_engine.connect() as conn:
            tx = conn.begin()
            db = Session(bind=conn)
            try:
                h_a = Hospital(name="Synthetic General A", code=f"SYN-A-{uuid4().hex[:6]}")
                h_b = Hospital(name="Synthetic General B", code=f"SYN-B-{uuid4().hex[:6]}")
                user = User(
                    email=f"synthetic-{uuid4().hex[:8]}@example.test",
                    password_hash="$argon2id$v=19$m=65536,t=3,p=4$synthetic",
                )
                role = Role(name=f"doctor_{uuid4().hex[:6]}", description="Synthetic doctor")
                db.add_all([h_a, h_b, user, role])
                db.flush()

                membership_a = UserHospitalMembership(user_id=user.id, hospital_id=h_a.id)
                db.add(membership_a)
                db.flush()

                # Cross-tenant mismatch (hospital B + membership from hospital A) must fail
                with db.begin_nested():
                    bad_user_role = UserRole(
                        hospital_id=h_b.id,
                        membership_id=membership_a.id,
                        role_id=role.id,
                    )
                    db.add(bad_user_role)
                    with pytest.raises(IntegrityError):
                        db.flush()

                # Invalid status check constraint must fail
                with db.begin_nested():
                    bad_dept = Department(
                        hospital_id=h_a.id,
                        name="Cardiology",
                        code="CARD",
                        status="archived",
                    )
                    db.add(bad_dept)
                    with pytest.raises(IntegrityError):
                        db.flush()
            finally:
                db.close()
                tx.rollback()
    finally:
        admin_engine.dispose()


@pytest.mark.integration
def test_rls_enforces_tenant_isolation_for_emr_app_role() -> None:
    settings = get_settings()
    admin_engine = create_engine(settings.alembic_database_url)
    h_a_id = uuid4()
    h_b_id = uuid4()
    dept_a_code = f"RAD-{uuid4().hex[:6]}"
    dept_b_code = f"LAB-{uuid4().hex[:6]}"

    try:
        with admin_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO hospitals (id, name, code) VALUES (:id, :name, :code)"
                ),
                [
                    {"id": h_a_id, "name": "Synthetic A", "code": f"H-A-{uuid4().hex[:6]}"},
                    {"id": h_b_id, "name": "Synthetic B", "code": f"H-B-{uuid4().hex[:6]}"},
                ],
            )
            conn.execute(
                text(
                    "INSERT INTO departments (hospital_id, name, code) "
                    "VALUES (:hid, :name, :code)"
                ),
                [
                    {"hid": h_a_id, "name": "Radiology", "code": dept_a_code},
                    {"hid": h_b_id, "name": "Laboratory", "code": dept_b_code},
                ],
            )

        # Verify emr_app (non-superuser) sees 0 rows when tenant context is unset
        with SessionLocal() as app_db:
            rows = app_db.execute(
                text("SELECT code FROM departments WHERE code IN (:a, :b)"),
                {"a": dept_a_code, "b": dept_b_code},
            ).fetchall()
            assert rows == []

            # Writes without matching tenant context must be rejected by RLS
            with pytest.raises(ProgrammingError):
                app_db.execute(
                    text(
                        "INSERT INTO departments (hospital_id, name, code) "
                        "VALUES (:hid, 'Unauthorized', :code)"
                    ),
                    {"hid": h_a_id, "code": f"UNAUTH-{uuid4().hex[:6]}"},
                )
            app_db.rollback()

            # Set tenant context for Hospital A and verify strict scoping
            app_db.execute(
                text("SELECT set_config('app.current_hospital_id', :hid, true)"),
                {"hid": str(h_a_id)},
            )
            scoped_rows = app_db.execute(
                text("SELECT code FROM departments WHERE code IN (:a, :b)"),
                {"a": dept_a_code, "b": dept_b_code},
            ).fetchall()
            assert scoped_rows == [(dept_a_code,)]
            app_db.rollback()
    finally:
        with admin_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM departments WHERE hospital_id IN (:a, :b)"),
                {"a": h_a_id, "b": h_b_id},
            )
            conn.execute(
                text("DELETE FROM hospitals WHERE id IN (:a, :b)"),
                {"a": h_a_id, "b": h_b_id},
            )
        admin_engine.dispose()
