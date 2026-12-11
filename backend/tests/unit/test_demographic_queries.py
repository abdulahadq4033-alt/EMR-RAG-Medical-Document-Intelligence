"""Regression tests for demographic queries, age calculation, authorization, and clarification."""

from datetime import date, datetime, timezone
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest

from app.ai.evaluation.corpus_loader import build_eval_workspace
from app.ai.evaluation.schemas import EvalCaseDataset, EvalCorpusDataset
from app.ai.gateway.base import (
    GenerationRequest,
    GenerationResponse,
    ModelGatewayProtocol,
    ModelRuntimeMetadata,
)
from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.clinical import Encounter, Patient
from app.rag.embeddings.adapter import DeterministicHashEmbeddingAdapter
from app.rag.retrieval.planner import plan_patient_query
from app.rag.retrieval.rewriter import rewrite_medical_query
from app.rag.retrieval.structured import calculate_age_years
from app.services.rag_generation_service import GroundedGenerationService
from app.services.retrieval_service import AuthorizedRetrievalService


class _FailIfCalledGateway(ModelGatewayProtocol):
    """Test double verifying demographic queries do not invoke the LLM gateway."""

    def __init__(self) -> None:
        self.call_count = 0
        self._metadata = ModelRuntimeMetadata(
            provider="mock",
            model_id="mock-medgemma",
            model_revision="v1",
            runtime="local",
            prompt_version="grounded-emr-v1",
            verified=False,
            verification_note="Unverified test gateway",
        )

    @property
    def metadata(self) -> ModelRuntimeMetadata:
        return self._metadata

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        self.call_count += 1
        raise AssertionError("LLM gateway should not be called for deterministic demographic queries.")

    def health_check(self) -> dict[str, object]:
        return {"status": "ok"}


class _RecordingChromaGuard:
    """Chroma vector store stub that fails if vector search is invoked for demographic queries."""

    def __init__(self) -> None:
        self.query_calls = 0

    def upsert_chunks(self, records):
        return None

    def query(self, **kwargs):
        self.query_calls += 1
        raise AssertionError("Chroma vector search should not be called for demographic_lookup.")

    def delete_document_version(self, *, hospital_id, document_version_id):
        return 0


class _DemoMemoryDB:
    """Minimal multi-tenant DB double supporting patients, encounters, and AI audit writes."""

    def __init__(self, *, patients: list[Patient], encounters: list[Encounter] | None = None) -> None:
        self.patients = {p.id: p for p in patients}
        self.encounters = encounters or []
        self.added: list[object] = []

    def add(self, obj: object) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        pass

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "set_config" in sql:
            return _SimpleResult([])
        compiled = stmt.compile()
        bound = compiled.params
        if "FROM patients" in sql:
            hid = next((v for k, v in bound.items() if "hospital_id" in k), None)
            pid = next((v for k, v in bound.items() if k != "hospital_id_1" and isinstance(v, UUID)), None)
            p = self.patients.get(pid)
            if p is not None and (hid is None or p.hospital_id == hid):
                return _SimpleResult([p])
            return _SimpleResult([])
        if "FROM encounters" in sql:
            hid = next((v for k, v in bound.items() if "hospital_id" in k), None)
            pid = next((v for k, v in bound.items() if "patient_id" in k), None)
            rows = [
                e for e in self.encounters
                if (hid is None or e.hospital_id == hid) and (pid is None or e.patient_id == pid)
            ]
            if "count(" in sql.lower():
                return _SimpleResult([len(rows)])
            return _SimpleResult(rows)
        if "FROM appointments" in sql or "FROM documents" in sql:
            if "count(" in sql.lower():
                return _SimpleResult([0])
            return _SimpleResult([])
        return _SimpleResult([])


class _SimpleResult:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._rows[0]

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)


def test_calculate_age_years_handles_leap_years_and_missing_or_future_dob() -> None:
    # Exact leap-day birthday boundary
    assert calculate_age_years(date(2000, 2, 29), reference_date=date(2026, 2, 28)) == 25
    assert calculate_age_years(date(2000, 2, 29), reference_date=date(2026, 3, 1)) == 26
    assert calculate_age_years("1980-04-12", reference_date=date(2026, 12, 10)) == 46
    # Unavailable or future-dated DOB must return None without guessing
    assert calculate_age_years(None, reference_date=date(2026, 12, 10)) is None
    assert calculate_age_years(date(2030, 1, 1), reference_date=date(2026, 12, 10)) is None


def test_age_dob_sex_mrn_queries_with_valid_and_encounter_dates() -> None:
    hid = uuid5(NAMESPACE_URL, "hosp-a")
    uid = uuid5(NAMESPACE_URL, "user-1")
    pid = uuid5(NAMESPACE_URL, "pat-1")
    eid = uuid5(NAMESPACE_URL, "enc-1")

    pat = Patient(
        id=pid,
        hospital_id=hid,
        medical_record_number="MRN-1001",
        first_name="Ava",
        last_name="Patel",
        date_of_birth=date(1980, 4, 12),
        sex="female",
        status="active",
    )
    pat.updated_at = datetime(2026, 1, 10, tzinfo=timezone.utc)
    enc = Encounter(
        id=eid,
        hospital_id=hid,
        patient_id=pid,
        encounter_type="outpatient",
        started_at=datetime(2025, 3, 1, 9, 0, tzinfo=timezone.utc),
        ended_at=None,
        chief_complaint="Annual physical",
        status="finished",
    )

    db = _DemoMemoryDB(patients=[pat], encounters=[enc])
    chroma_guard = _RecordingChromaGuard()
    gateway = _FailIfCalledGateway()
    settings = Settings(QUERY_REWRITE_ENABLED=True)
    ret_service = AuthorizedRetrievalService(
        db=db,  # type: ignore[arg-type]
        vector_index=chroma_guard,  # type: ignore[arg-type]
        embedding_adapter=DeterministicHashEmbeddingAdapter(dimension=settings.EMBEDDING_DIMENSION),
        settings=settings,
    )
    gen_service = GroundedGenerationService(
        db=db,  # type: ignore[arg-type]
        retrieval_service=ret_service,
        model_gateway=gateway,
        settings=settings,
    )

    # 1. Age query ("What is the age of this patient?") succeeds deterministically without CLARIFICATION_REQUIRED
    age_res = gen_service.execute_patient_query(
        hospital_id=hid,
        user_id=uid,
        patient_id=pid,
        question="What is the age of this patient?",
    )
    expected_age = calculate_age_years(date(1980, 4, 12))
    assert age_res.clarification_required is False
    assert age_res.status == "completed"
    assert age_res.evidence_status == "answered"
    assert f"{expected_age} years" in age_res.answer
    assert "1980-04-12" in age_res.answer
    assert "CLARIFICATION_REQUIRED" not in age_res.guardrail_flags
    assert len(age_res.structured_references) == 1
    assert age_res.structured_references[0].record_type == "patient"
    assert age_res.structured_references[0].record_id == pid
    assert chroma_guard.query_calls == 0
    assert gateway.call_count == 0

    # 1b. Scoped to an earlier encounter date -> age computed as of encounter date (44 years on 2025-03-01)
    enc_age_res = gen_service.execute_patient_query(
        hospital_id=hid,
        user_id=uid,
        patient_id=pid,
        question="What was the patient's age?",
        encounter_id=eid,
    )
    assert enc_age_res.status == "completed"
    assert "44 years" in enc_age_res.answer
    assert "2025-03-01" in enc_age_res.answer

    # 3. Date of birth, sex, and MRN queries
    dob_res = gen_service.execute_patient_query(
        hospital_id=hid,
        user_id=uid,
        patient_id=pid,
        question="What is this patient's date of birth, sex, and MRN?",
    )
    assert dob_res.status == "completed"
    assert "1980-04-12" in dob_res.answer
    assert "female" in dob_res.answer
    assert "MRN-1001" in dob_res.answer
    assert gateway.call_count == 0


def test_age_query_with_missing_or_future_dob_abstains_cleanly() -> None:
    hid = uuid5(NAMESPACE_URL, "hosp-a")
    uid = uuid5(NAMESPACE_URL, "user-1")
    pid = uuid5(NAMESPACE_URL, "pat-missing-dob")

    pat = Patient(
        id=pid,
        hospital_id=hid,
        medical_record_number="MRN-MISS",
        first_name="No",
        last_name="Dob",
        date_of_birth=None,  # type: ignore[arg-type]
        sex="unknown",
        status="active",
    )
    db = _DemoMemoryDB(patients=[pat])
    settings = Settings(QUERY_REWRITE_ENABLED=True)
    ret_service = AuthorizedRetrievalService(
        db=db,  # type: ignore[arg-type]
        vector_index=_RecordingChromaGuard(),  # type: ignore[arg-type]
        embedding_adapter=DeterministicHashEmbeddingAdapter(dimension=settings.EMBEDDING_DIMENSION),
        settings=settings,
    )
    gen_service = GroundedGenerationService(
        db=db,  # type: ignore[arg-type]
        retrieval_service=ret_service,
        model_gateway=_FailIfCalledGateway(),
        settings=settings,
    )

    res = gen_service.execute_patient_query(
        hospital_id=hid,
        user_id=uid,
        patient_id=pid,
        question="What is the age of this patient?",
    )
    assert res.clarification_required is False
    assert res.status == "abstained"
    assert res.evidence_status == "insufficient_evidence"
    assert "date of birth is not available" in res.answer.lower()
    assert any("not inferred" in lim.lower() for lim in res.limitations)


def test_unauthorized_and_cross_tenant_demographic_access_returns_404() -> None:
    hid_a = uuid5(NAMESPACE_URL, "hosp-a")
    hid_b = uuid5(NAMESPACE_URL, "hosp-b")
    uid = uuid5(NAMESPACE_URL, "user-1")
    pid_a = uuid5(NAMESPACE_URL, "pat-a")
    missing_pid = uuid5(NAMESPACE_URL, "pat-nonexistent")

    pat_a = Patient(
        id=pid_a,
        hospital_id=hid_a,
        medical_record_number="MRN-A",
        first_name="Ava",
        last_name="Patel",
        date_of_birth=date(1980, 4, 12),
        sex="female",
        status="active",
    )
    db = _DemoMemoryDB(patients=[pat_a])
    settings = Settings(QUERY_REWRITE_ENABLED=True)
    ret_service = AuthorizedRetrievalService(
        db=db,  # type: ignore[arg-type]
        vector_index=_RecordingChromaGuard(),  # type: ignore[arg-type]
        embedding_adapter=DeterministicHashEmbeddingAdapter(dimension=settings.EMBEDDING_DIMENSION),
        settings=settings,
    )
    gen_service = GroundedGenerationService(
        db=db,  # type: ignore[arg-type]
        retrieval_service=ret_service,
        model_gateway=_FailIfCalledGateway(),
        settings=settings,
    )

    # 4. Non-existent / unauthorized patient
    with pytest.raises(AppError) as err_missing:
        gen_service.execute_patient_query(
            hospital_id=hid_a,
            user_id=uid,
            patient_id=missing_pid,
            question="What is the age of this patient?",
        )
    assert err_missing.value.status_code == 404

    # 5. Cross-tenant access
    with pytest.raises(AppError) as err_cross:
        gen_service.execute_patient_query(
            hospital_id=hid_b,
            user_id=uid,
            patient_id=pid_a,
            question="What is the age of this patient?",
        )
    assert err_cross.value.status_code == 404


def test_clinical_and_ambiguous_clarification_behavior_preserved() -> None:
    pid = uuid4()

    # 6. Clinical lab, medication, and vital-sign planning remain distinct (including word-boundary safety on "dosage")
    assert plan_patient_query(normalized_question="What is the Metformin dosage of this patient?").task_type == "medication_lookup"
    assert plan_patient_query(normalized_question="What is this patient's fasting glucose and blood pressure?").task_type == "lab_result_summary"
    assert rewrite_medical_query(
        original_query="What is the Metformin dosage of this patient?",
        patient_id=pid,
    ).clarification_required is False
    assert rewrite_medical_query(
        original_query="What is the age of this patient?",
        patient_id=pid,
    ).clarification_required is False

    # 7. Genuinely ambiguous queries without target entity still trigger CLARIFICATION_REQUIRED
    for ambiguous in (
        "What was the previous value?",
        "Is it higher now?",
        "What was that result?",
        "What is this?",
    ):
        rw = rewrite_medical_query(
            original_query=ambiguous,
            patient_id=pid,
            conversation_history=[],
        )
        assert rw.clarification_required is True
