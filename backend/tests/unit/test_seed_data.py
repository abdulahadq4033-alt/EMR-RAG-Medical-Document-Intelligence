"""Unit tests for deterministic synthetic seed data helpers."""

from app.database.seed import (
    DISABLED_PASSWORD_SENTINEL,
    SYNTHETIC_DEPARTMENTS,
    SYNTHETIC_HOSPITALS,
    SYNTHETIC_MEMBERSHIPS,
    SYNTHETIC_USERS,
    hash_local_seed_password,
    seed_uuid,
)


def test_seed_uuid_is_deterministic() -> None:
    first = seed_uuid("hospital:SYNTH-HOSP-A")
    second = seed_uuid("hospital:SYNTH-HOSP-A")
    other = seed_uuid("hospital:SYNTH-HOSP-B")

    assert first == second
    assert first != other


def test_seed_uses_strictly_fictional_invalid_emails() -> None:
    assert len(SYNTHETIC_HOSPITALS) >= 2
    assert len(SYNTHETIC_DEPARTMENTS) >= 4
    assert all(email.endswith("@emr-seed.invalid") for email in SYNTHETIC_USERS)
    assert all(
        email in SYNTHETIC_USERS for email, _, _ in SYNTHETIC_MEMBERSHIPS
    )


def test_default_seed_password_is_disabled_and_optional_password_hashes() -> None:
    assert hash_local_seed_password(None) == DISABLED_PASSWORD_SENTINEL
    assert hash_local_seed_password("") == DISABLED_PASSWORD_SENTINEL

    hashed = hash_local_seed_password("local-dev-only")
    assert hashed.startswith("scrypt$")
    assert "local-dev-only" not in hashed
