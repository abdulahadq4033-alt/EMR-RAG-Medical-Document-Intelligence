"""Unit tests verifying Task 04 tenant/identity ORM models and constraints."""

import warnings

from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import configure_mappers

from app.database.base import Base
import app.models  # noqa: F401
from app.models import (
    Department,
    Hospital,
    Permission,
    Role,
    User,
    UserHospitalMembership,
    UserRole,
)


def test_mappers_configure_without_warnings() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        configure_mappers()


def test_expected_seven_tables_registered_in_metadata() -> None:
    expected_core = {
        "hospitals",
        "users",
        "roles",
        "permissions",
        "user_hospital_memberships",
        "user_roles",
        "departments",
    }
    assert expected_core.issubset(set(Base.metadata.tables.keys()))


def test_all_models_use_uuid_pk_and_tz_timestamps() -> None:
    models = (
        Hospital,
        Department,
        User,
        Role,
        Permission,
        UserHospitalMembership,
        UserRole,
    )
    for model in models:
        table = model.__table__
        pk_cols = [c.name for c in table.primary_key.columns]
        assert pk_cols == ["id"]
        assert table.c.created_at.type.timezone is True
        assert table.c.updated_at.type.timezone is True


def test_all_foreign_keys_use_restrict_on_delete() -> None:
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            assert fk.ondelete == "RESTRICT", (
                f"{table.name}.{fk.parent.name} expected RESTRICT, got {fk.ondelete}"
            )


def test_composite_tenant_fk_and_unique_constraints_exist() -> None:
    user_roles_table = UserRole.__table__
    fk_names = {fk.name for fk in user_roles_table.foreign_key_constraints}
    assert "fk_user_roles_hospital_membership" in fk_names

    composite_fk = next(
        fk
        for fk in user_roles_table.foreign_key_constraints
        if fk.name == "fk_user_roles_hospital_membership"
    )
    assert [c.name for c in composite_fk.columns] == ["hospital_id", "membership_id"]
    assert [e.column.name for e in composite_fk.elements] == ["hospital_id", "id"]

    dept_uqs = {c.name for c in Department.__table__.constraints}
    assert "uq_departments_hospital_id_code" in dept_uqs
    assert "uq_departments_hospital_id_id" in dept_uqs

    membership_uqs = {c.name for c in UserHospitalMembership.__table__.constraints}
    assert "uq_user_hospital_memberships_hospital_id_user_id" in membership_uqs
    assert "uq_user_hospital_memberships_hospital_id_id" in membership_uqs
