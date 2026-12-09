"""Integration tests for patient, appointment, encounter APIs and cross-tenant isolation."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.database.seed import run_seed
from app.main import create_app
from app.models import (
    Department,
    Hospital,
    Role,
    User,
    UserHospitalMembership,
    UserRole,
)


@pytest.mark.integration
def test_patient_clinical_workflow_and_cross_tenant_denial() -> None:
    settings = get_settings()
    if settings.JWT_SECRET_KEY is None:
        settings = settings.model_copy(
            update={"JWT_SECRET_KEY": "integration-test-jwt-secret-32-bytes"}
        )

    run_seed(settings)
    admin_engine = create_engine(settings.alembic_database_url)
    created_patient_ids: list[str] = []
    auditor_user_id = uuid4()
    auditor_membership_id = uuid4()

    try:
        with Session(admin_engine) as admin_db:
            hosp_a = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-A")
            ).scalar_one()
            hosp_b = admin_db.execute(
                select(Hospital.id).where(Hospital.code == "SYNTH-HOSP-B")
            ).scalar_one()
            doc_a = admin_db.execute(
                select(User.id).where(
                    User.email == "synthetic.doctor.north@emr-seed.invalid"
                )
            ).scalar_one()
            doc_b = admin_db.execute(
                select(User.id).where(
                    User.email == "synthetic.doctor.south@emr-seed.invalid"
                )
            ).scalar_one()
            dept_a_card = admin_db.execute(
                select(Department.id).where(
                    Department.hospital_id == hosp_a, Department.code == "CARD"
                )
            ).scalar_one()
            dept_b_gen = admin_db.execute(
                select(Department.id).where(
                    Department.hospital_id == hosp_b, Department.code == "GENMED"
                )
            ).scalar_one()
            auditor_role_id = admin_db.execute(
                select(Role.id).where(Role.name == "auditor")
            ).scalar_one()

            # Create temporary synthetic auditor user in Hospital A
            admin_db.add(
                User(
                    id=auditor_user_id,
                    email=f"synthetic.auditor.{uuid4().hex[:6]}@emr-seed.invalid",
                    password_hash="!LOCAL_SEED_LOGIN_DISABLED",
                )
            )
            admin_db.flush()
            admin_db.add(
                UserHospitalMembership(
                    id=auditor_membership_id,
                    user_id=auditor_user_id,
                    hospital_id=hosp_a,
                )
            )
            admin_db.flush()
            admin_db.add(
                UserRole(
                    hospital_id=hosp_a,
                    membership_id=auditor_membership_id,
                    role_id=auditor_role_id,
                )
            )
            admin_db.commit()

        token_a = create_access_token(
            user_id=doc_a, hospital_id=hosp_a, settings=settings
        )
        token_b = create_access_token(
            user_id=doc_b, hospital_id=hosp_b, settings=settings
        )
        token_auditor = create_access_token(
            user_id=auditor_user_id, hospital_id=hosp_a, settings=settings
        )

        app = create_app(settings)
        client = TestClient(app)

        # 1. Unauthenticated access must fail with 401
        unauth_resp = client.get("/api/v1/patients")
        assert unauth_resp.status_code == 401
        assert unauth_resp.json()["error"]["code"] == "UNAUTHENTICATED"

        # 2. Auditor role must be denied clinical patient access (403)
        auditor_resp = client.get(
            "/api/v1/patients",
            headers={"Authorization": f"Bearer {token_auditor}"},
        )
        assert auditor_resp.status_code == 403
        assert auditor_resp.json()["error"]["code"] == "FORBIDDEN"

        # 3. Doctor A creates synthetic Patient A in Hospital A
        mrn = f"SYN-MRN-{uuid4().hex[:8]}"
        create_a = client.post(
            "/api/v1/patients",
            headers={"Authorization": f"Bearer {token_a}"},
            json={
                "medical_record_number": mrn,
                "first_name": "Synthetic",
                "last_name": "PatientNorth",
                "date_of_birth": "1985-04-12",
                "sex": "female",
            },
        )
        assert create_a.status_code == 201
        patient_a = create_a.json()
        patient_a_id = patient_a["id"]
        created_patient_ids.append(patient_a_id)
        assert patient_a["hospital_id"] == str(hosp_a)

        # Duplicate MRN in same hospital returns 409
        dup_a = client.post(
            "/api/v1/patients",
            headers={"Authorization": f"Bearer {token_a}"},
            json={
                "medical_record_number": mrn,
                "first_name": "Duplicate",
                "last_name": "North",
                "date_of_birth": "1985-04-12",
                "sex": "female",
            },
        )
        assert dup_a.status_code == 409

        # Same MRN in Hospital B is allowed (tenant-scoped uniqueness)
        create_b = client.post(
            "/api/v1/patients",
            headers={"Authorization": f"Bearer {token_b}"},
            json={
                "medical_record_number": mrn,
                "first_name": "Synthetic",
                "last_name": "PatientSouth",
                "date_of_birth": "1990-08-20",
                "sex": "male",
            },
        )
        assert create_b.status_code == 201
        patient_b_id = create_b.json()["id"]
        created_patient_ids.append(patient_b_id)

        # 4. Cross-tenant access denial: Doctor B cannot read/update/schedule for Patient A
        headers_b = {"Authorization": f"Bearer {token_b}"}
        assert client.get(f"/api/v1/patients/{patient_a_id}", headers=headers_b).status_code == 404
        assert (
            client.patch(
                f"/api/v1/patients/{patient_a_id}",
                headers=headers_b,
                json={"last_name": "Tampered"},
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/patients/{patient_a_id}/appointments", headers=headers_b
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/patients/{patient_a_id}/encounters", headers=headers_b
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/patients/{patient_a_id}/timeline", headers=headers_b
            ).status_code
            == 404
        )

        # Doctor B's patient list must NOT contain Patient A
        list_b = client.get("/api/v1/patients", headers=headers_b)
        assert list_b.status_code == 200
        ids_b = {item["id"] for item in list_b.json()["items"]}
        assert patient_a_id not in ids_b
        assert patient_b_id in ids_b

        # 5. Cross-tenant department reference rejected when Doctor A uses Hospital B's dept
        headers_a = {"Authorization": f"Bearer {token_a}"}
        now = datetime.now(timezone.utc)
        bad_dept_appt = client.post(
            f"/api/v1/patients/{patient_a_id}/appointments",
            headers=headers_a,
            json={
                "department_id": str(dept_b_gen),
                "scheduled_start": (now + timedelta(hours=1)).isoformat(),
                "scheduled_end": (now + timedelta(hours=2)).isoformat(),
                "reason": "Cross-tenant dept attempt",
            },
        )
        assert bad_dept_appt.status_code == 404

        # 6. Authorized appointment, encounter, and timeline succeed for Hospital A
        appt_resp = client.post(
            f"/api/v1/patients/{patient_a_id}/appointments",
            headers=headers_a,
            json={
                "department_id": str(dept_a_card),
                "scheduled_start": (now + timedelta(hours=1)).isoformat(),
                "scheduled_end": (now + timedelta(hours=2)).isoformat(),
                "reason": "Synthetic cardiology checkup",
            },
        )
        assert appt_resp.status_code == 201
        appt_id = appt_resp.json()["id"]

        enc_resp = client.post(
            f"/api/v1/patients/{patient_a_id}/encounters",
            headers=headers_a,
            json={
                "appointment_id": appt_id,
                "encounter_type": "outpatient",
                "started_at": (now + timedelta(hours=1)).isoformat(),
                "chief_complaint": "Synthetic routine follow-up",
                "status": "in_progress",
            },
        )
        assert enc_resp.status_code == 201

        timeline_resp = client.get(
            f"/api/v1/patients/{patient_a_id}/timeline",
            headers=headers_a,
        )
        assert timeline_resp.status_code == 200
        assert len(timeline_resp.json()["items"]) == 2
    finally:
        with admin_engine.begin() as conn:
            if created_patient_ids:
                conn.execute(
                    text("DELETE FROM encounters WHERE patient_id = ANY(:pids)"),
                    {"pids": created_patient_ids},
                )
                conn.execute(
                    text("DELETE FROM appointments WHERE patient_id = ANY(:pids)"),
                    {"pids": created_patient_ids},
                )
                conn.execute(
                    text("DELETE FROM patients WHERE id = ANY(:pids)"),
                    {"pids": created_patient_ids},
                )
            conn.execute(
                text("DELETE FROM user_roles WHERE membership_id = :mid"),
                {"mid": auditor_membership_id},
            )
            conn.execute(
                text("DELETE FROM user_hospital_memberships WHERE id = :mid"),
                {"mid": auditor_membership_id},
            )
            conn.execute(
                text("DELETE FROM users WHERE id = :uid"),
                {"uid": auditor_user_id},
            )
        admin_engine.dispose()
