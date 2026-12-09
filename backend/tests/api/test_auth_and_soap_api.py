"""API and unit tests for minimal Task 14 backend additions (auth, SOAP notes, list/stream)."""

from datetime import datetime, timezone
import warnings
from uuid import UUID, uuid4

from fastapi import status
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import configure_mappers

from app.api.dependencies.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    require_clinical_read,
    require_clinical_write,
)
from app.api.routes.documents import get_document_service
from app.api.routes.patients import get_clinical_service
from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.database.base import Base
from app.database.connection import get_db
from app.database.seed import hash_local_seed_password
from app.main import create_app
from app.models.clinical import ClinicalNote
from app.models.hospital import Hospital
from app.models.identity import Role, User, UserHospitalMembership, UserRole


def test_password_verification_and_clinical_note_mapper() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        configure_mappers()

    assert "clinical_notes" in Base.metadata.tables
    for fk in ClinicalNote.__table__.foreign_keys:
        assert fk.ondelete == "RESTRICT"

    argon_hash = hash_password("SyntheticPass123!")
    assert verify_password("SyntheticPass123!", argon_hash) is True
    assert verify_password("WrongPass", argon_hash) is False

    scrypt_hash = hash_local_seed_password("SeedPass123!")
    assert verify_password("SeedPass123!", scrypt_hash) is True
    assert verify_password("WrongPass", scrypt_hash) is False
    assert verify_password("anything", "!LOCAL_SEED_LOGIN_DISABLED") is False


class _FakeAuthResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._rows[0]

    def first(self):
        return self._rows[0] if self._rows else None

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)


class _FakeAuthDb:
    def __init__(self, user: User, hospital: Hospital, membership: UserHospitalMembership, role: Role) -> None:
        self.user = user
        self.hospital = hospital
        self.membership = membership
        self.role = role

    def execute(self, stmt, _params=None):
        sql = str(stmt)
        if "set_config" in sql:
            return _FakeAuthResult([])
        if "FROM users" in sql:
            params = stmt.compile().params
            email = next(iter(params.values()), None)
            if email == self.user.email or email == self.user.id:
                return _FakeAuthResult([self.user])
            return _FakeAuthResult([])
        if "FROM user_hospital_memberships" in sql:
            return _FakeAuthResult([(self.membership, self.hospital)])
        if "FROM roles" in sql:
            return _FakeAuthResult([self.role.name])
        if "FROM hospitals" in sql:
            return _FakeAuthResult([self.hospital])
        return _FakeAuthResult([])


def test_auth_login_me_and_logout_flow(unit_settings: Settings) -> None:
    cfg = unit_settings.model_copy(
        update={"JWT_SECRET_KEY": SecretStr("test-jwt-secret-key-minimum-32-bytes")}
    )
    hid = uuid4()
    uid = uuid4()
    mid = uuid4()
    user = User(
        id=uid,
        email="synthetic.doctor@emr-seed.invalid",
        password_hash=hash_password("ClinicalTest99!"),
        status="active",
    )
    hosp = Hospital(id=hid, name="Synthetic General", code="SYNTH-A", status="active")
    mem = UserHospitalMembership(id=mid, user_id=uid, hospital_id=hid, status="active")
    role = Role(id=uuid4(), name="doctor", description="Doctor")

    app = create_app(cfg)
    app.dependency_overrides[get_db] = lambda: _FakeAuthDb(user, hosp, mem, role)
    client = TestClient(app)

    bad = client.post(
        "/api/v1/auth/login",
        json={"email": "synthetic.doctor@emr-seed.invalid", "password": "wrong"},
    )
    assert bad.status_code == status.HTTP_401_UNAUTHORIZED

    ok = client.post(
        "/api/v1/auth/login",
        json={"email": "synthetic.doctor@emr-seed.invalid", "password": "ClinicalTest99!"},
    )
    assert ok.status_code == status.HTTP_200_OK
    body = ok.json()
    assert body["token_type"] == "bearer"
    assert body["roles"] == ["doctor"]
    assert body["hospital"]["code"] == "SYNTH-A"

    # Override principal for /me and /logout check
    app.dependency_overrides[get_current_principal] = lambda: AuthenticatedPrincipal(
        user_id=uid, hospital_id=hid, membership_id=mid, roles=frozenset({"doctor"})
    )
    me_resp = client.get("/api/v1/auth/me")
    assert me_resp.status_code == status.HTTP_200_OK
    assert me_resp.json()["user"]["email"] == "synthetic.doctor@emr-seed.invalid"

    out_resp = client.post("/api/v1/auth/logout")
    assert out_resp.status_code == status.HTTP_200_OK


class _StubClinicalSoapService:
    def __init__(self, hid: UUID, pid: UUID, uid: UUID) -> None:
        now = datetime.now(timezone.utc)
        self.note = ClinicalNote(
            id=uuid4(),
            hospital_id=hid,
            patient_id=pid,
            encounter_id=uuid4(),
            author_user_id=uid,
            note_type="soap",
            status="final",
            subjective="Synthetic mild headache for 2 days.",
            objective="Alert and oriented.",
            vitals_json={"systolic_bp_mmhg": 118, "diastolic_bp_mmhg": 76, "heart_rate_bpm": 72},
            assessment="Synthetic tension-type presentation.",
            plan="Hydration and routine follow-up.",
            finalized_at=now,
            created_at=now,
            updated_at=now,
        )

    def create_clinical_note(self, **_kwargs) -> ClinicalNote:
        return self.note

    def list_clinical_notes(self, **_kwargs):
        return [self.note], 1


class _StubPdfStreamService:
    def get_version_pdf_bytes(self, *, hospital_id: UUID, version_id: UUID):
        return b"%PDF-1.7\nsynthetic-stream", "application/pdf"


def test_clinical_notes_and_pdf_content_stream_endpoints(
    unit_settings: Settings,
) -> None:
    hid = uuid4()
    uid = uuid4()
    pid = uuid4()
    principal = AuthenticatedPrincipal(
        user_id=uid, hospital_id=hid, membership_id=uuid4(), roles=frozenset({"doctor"})
    )

    app = create_app(unit_settings)
    app.dependency_overrides[require_clinical_read] = lambda: principal
    app.dependency_overrides[require_clinical_write] = lambda: principal
    app.dependency_overrides[get_clinical_service] = lambda: _StubClinicalSoapService(
        hid, pid, uid
    )
    app.dependency_overrides[get_document_service] = lambda: _StubPdfStreamService()
    client = TestClient(app)

    create_resp = client.post(
        f"/api/v1/patients/{pid}/clinical-notes",
        json={
            "status": "final",
            "subjective": "Synthetic mild headache for 2 days.",
            "objective": "Alert and oriented.",
            "vitals": {"systolic_bp_mmhg": 118, "diastolic_bp_mmhg": 76, "heart_rate_bpm": 72},
            "assessment": "Synthetic tension-type presentation.",
            "plan": "Hydration and routine follow-up.",
        },
    )
    assert create_resp.status_code == status.HTTP_201_CREATED
    assert create_resp.json()["vitals_json"]["heart_rate_bpm"] == 72

    list_resp = client.get("/api/v1/clinical-notes")
    assert list_resp.status_code == status.HTTP_200_OK
    assert list_resp.json()["total"] == 1

    pdf_resp = client.get(f"/api/v1/document-versions/{uuid4()}/content")
    assert pdf_resp.status_code == status.HTTP_200_OK
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.headers["x-content-type-options"] == "nosniff"
    assert pdf_resp.content.startswith(b"%PDF-1.7")


def test_missing_pdf_blob_returns_404_and_finalized_soap_is_immutable(
    unit_settings: Settings,
) -> None:
    from unittest.mock import MagicMock

    from app.core.exceptions import AppError
    from app.models.document import DocumentVersion
    from app.modules.encounters.schemas import ClinicalNoteUpdate
    from app.services.clinical_service import ClinicalRecordService
    from app.services.document_service import DocumentService
    from app.services.object_storage import ObjectNotFoundError, ObjectStorageError

    hid = uuid4()
    vid = uuid4()

    class _MissingBlobStorage:
        def build_object_key(self, **_kwargs) -> str:
            return "k"

        def put_object(self, **_kwargs) -> None:
            return None

        def get_object(self, *, object_key: str) -> bytes:
            if object_key == "missing":
                raise ObjectNotFoundError("not found")
            raise ObjectStorageError("storage down")

        def delete_object(self, **_kwargs) -> None:
            return None

        def health_check(self) -> bool:
            return True

    doc_service = DocumentService(
        db=MagicMock(),
        storage=_MissingBlobStorage(),
        settings=unit_settings,
    )
    doc_service.documents = MagicMock()
    doc_service.documents.get_version.return_value = DocumentVersion(
        id=vid,
        hospital_id=hid,
        document_id=uuid4(),
        version_number=1,
        object_key="missing",
        sha256="a" * 64,
        mime_type="application/pdf",
        size_bytes=128,
        page_count=1,
        processing_status="extracted",
        uploaded_by=uuid4(),
    )

    try:
        doc_service.get_version_pdf_bytes(hospital_id=hid, version_id=vid)
        raise AssertionError("Expected 404 AppError")
    except AppError as exc:
        assert exc.status_code == status.HTTP_404_NOT_FOUND
        assert exc.code == "RESOURCE_NOT_FOUND"

    doc_service.documents.get_version.return_value.object_key = "outage"
    try:
        doc_service.get_version_pdf_bytes(hospital_id=hid, version_id=vid)
        raise AssertionError("Expected 503 AppError")
    except AppError as exc:
        assert exc.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert exc.code == "DEPENDENCY_UNAVAILABLE"

    clinical_service = ClinicalRecordService(MagicMock())
    clinical_service.encounters = MagicMock()
    clinical_service.encounters.get_note_by_id.return_value = ClinicalNote(
        id=uuid4(),
        hospital_id=hid,
        patient_id=uuid4(),
        encounter_id=uuid4(),
        author_user_id=uuid4(),
        note_type="soap",
        status="final",
        subjective="Initial",
        objective="",
        vitals_json={},
        assessment="Initial",
        plan="Initial",
    )
    try:
        clinical_service.update_clinical_note(
            hospital_id=hid,
            note_id=uuid4(),
            payload=ClinicalNoteUpdate(subjective="Tampered"),
        )
        raise AssertionError("Expected 409 AppError")
    except AppError as exc:
        assert exc.status_code == status.HTTP_409_CONFLICT
        assert exc.code == "STATE_CONFLICT"


def test_ingest_document_version_chains_chunking_and_indexing(monkeypatch) -> None:
    from contextlib import contextmanager
    from unittest.mock import MagicMock

    from app.workers import tasks
    from app.workers.ingestion import ProcessingOutcome

    hid = str(uuid4())
    jid = str(uuid4())
    vid = uuid4()

    @contextmanager
    def _fake_scope():
        yield MagicMock()

    class _FakeProcessor:
        def __init__(self, **_kwargs) -> None:
            pass

        def process_job(self, **_kwargs) -> ProcessingOutcome:
            return ProcessingOutcome(
                job_id=UUID(jid),
                document_version_id=vid,
                status="completed",
                pages_extracted=2,
                skipped_already_completed=False,
            )

    applied = []

    class _FakeChain:
        def __init__(self, *sigs) -> None:
            self.sigs = sigs

        def apply_async(self):
            applied.append(self.sigs)

    monkeypatch.setattr(tasks, "session_scope", _fake_scope)
    monkeypatch.setattr(tasks, "MinioObjectStorage", lambda _s: MagicMock())
    monkeypatch.setattr(tasks, "PdfPageExtractor", lambda **_kw: MagicMock())
    monkeypatch.setattr(tasks, "DocumentIngestionProcessor", _FakeProcessor)
    monkeypatch.setattr(tasks, "chain", lambda *sigs: _FakeChain(*sigs))

    res = tasks.ingest_document_version.run(hid, jid)
    assert res["status"] == "completed"
    assert len(applied) == 1
    assert len(applied[0]) == 2
    assert applied[0][0].task == "app.workers.tasks.chunk_and_embed_document_version"
    assert applied[0][1].task == "app.workers.tasks.index_document_version"


def test_default_enqueue_ingestion_uses_configured_celery_app(monkeypatch) -> None:
    from app.services import document_service
    from app.workers import celery_app as celery_module

    sent: list[tuple[str, tuple[str, ...], bool]] = []

    def _fake_send_task(name: str, args=(), retry: bool = True, **_kwargs):
        sent.append((name, tuple(args), retry))

    monkeypatch.setattr(celery_module.celery_app, "send_task", _fake_send_task)

    hid = uuid4()
    jid = uuid4()
    document_service._default_enqueue_ingestion(hid, jid)
    assert sent == [
        ("app.workers.tasks.ingest_document_version", (str(hid), str(jid)), False)
    ]
