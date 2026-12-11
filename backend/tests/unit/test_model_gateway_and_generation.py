"""Unit tests for Task 12 model gateway, MedGemma verification, schema validation, and grounded generation."""

import json
import warnings
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import configure_mappers

from app.ai.gateway import (
    GenerationRequest,
    GenerationResponse,
    ModelInvalidOutputError,
    ModelRuntimeMetadata,
    ModelTimeoutError,
    ModelUnavailableError,
)
from app.ai.providers import (
    OllamaModelGateway,
    OpenAICompatibleGateway,
    build_model_gateway,
)
from app.core.config import Settings
from app.core.exceptions import AppError
from app.database.base import Base
import app.models  # noqa: F401
from app.models import AiCitation, AiQuery, AiResponse, RetrievalRun
from app.models.document import Document, DocumentChunk, DocumentVersion
from app.rag.context import assemble_rag_context
from app.rag.generation import validate_draft_generation_output
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk
from app.rag.retrieval.planner import QueryPlan
from app.rag.retrieval.structured import StructuredRecordItem
from app.services.rag_generation_service import GroundedGenerationService
from app.services.retrieval_service import RetrievalBundle


def test_ai_models_registered_and_medgemma_marked_unverified(
    unit_settings: Settings,
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        configure_mappers()

    assert {"ai_queries", "retrieval_runs", "ai_responses", "ai_citations"}.issubset(
        set(Base.metadata.tables.keys())
    )
    for model in (AiQuery, RetrievalRun, AiResponse, AiCitation):
        for fk in model.__table__.foreign_keys:
            assert fk.ondelete == "RESTRICT"

    gateway = build_model_gateway(unit_settings)
    assert gateway.metadata.model_id == "medgemma-2-e4b-unverified"
    assert gateway.metadata.verified is False
    assert "unverified" in (gateway.metadata.verification_note or "").lower()


def test_ollama_and_openai_compatible_gateways_with_mock_transport() -> None:
    valid_json = json.dumps(
        {
            "evidence_status": "answered",
            "answer": "Glucose is documented as 96 mg/dL.",
            "limitations": [],
            "citations": [],
            "structured_references": [],
        }
    )

    def _ollama_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:7b"}]})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "thinking"]})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            assert body.get("think") is False
            return httpx.Response(200, json={"message": {"content": valid_json}})
        return httpx.Response(404)

    ollama_client = httpx.Client(transport=httpx.MockTransport(_ollama_handler))
    ollama = OllamaModelGateway(
        base_url="http://127.0.0.1:11434",
        model_id="qwen2.5:7b",
        model_revision="local",
        prompt_version="grounded-emr-v1",
        verified=True,
        client=ollama_client,
    )
    health = ollama.health_check()
    assert health["available"] is True
    assert health["model_present"] is True
    assert "11434" not in json.dumps(health)

    res = ollama.generate(
        GenerationRequest(
            system_prompt="sys",
            user_prompt="usr",
            response_schema={"type": "object"},
        )
    )
    assert res.structured_payload is not None
    assert res.structured_payload["evidence_status"] == "answered"

    # Timeout and unavailable behaviors
    def _timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    timeout_gw = OllamaModelGateway(
        base_url="http://127.0.0.1:11434",
        model_id="qwen2.5:7b",
        model_revision="local",
        prompt_version="grounded-emr-v1",
        client=httpx.Client(transport=httpx.MockTransport(_timeout_handler)),
    )
    with pytest.raises(ModelTimeoutError):
        timeout_gw.generate(GenerationRequest(system_prompt="s", user_prompt="u"))

    def _openai_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer secret-local-key"
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "NOT_JSON"}}]},
        )

    oa_gw = OpenAICompatibleGateway(
        base_url="http://127.0.0.1:8080",
        model_id="local-model",
        model_revision="v1",
        prompt_version="grounded-emr-v1",
        api_key="secret-local-key",
        client=httpx.Client(transport=httpx.MockTransport(_openai_handler)),
    )
    oa_health = oa_gw.health_check()
    assert oa_health["available"] is True
    assert "secret-local-key" not in json.dumps(oa_health)
    with pytest.raises(ModelInvalidOutputError):
        oa_gw.generate(GenerationRequest(system_prompt="s", user_prompt="u"))


def test_context_assembly_and_output_schema_validation() -> None:
    hid = uuid4()
    pid = uuid4()
    cid = uuid4()
    did = uuid4()
    vid = uuid4()

    bundle = RetrievalBundle(
        hospital_id=hid,
        patient_id=pid,
        plan=QueryPlan(
            task_type="lab_result_summary",
            normalized_question="Summarize glucose",
            search_terms=("glucose",),
            retrieve_structured=True,
            retrieve_unstructured=True,
            preferred_document_types=("lab_report",),
        ),
        retriever_version="hybrid-rrf-v1",
        structured_records=(
            StructuredRecordItem(
                record_type="patient",
                record_id=pid,
                timestamp="2026-12-09T00:00:00+00:00",
                status="active",
                source_kind="structured_emr_record",
                data={"sex": "female"},
            ),
        ),
        evidence_chunks=(
            RetrievedEvidenceChunk(
                chunk_id=cid,
                document_id=did,
                document_version_id=vid,
                document_type="lab_report",
                display_name="scanned_lab.pdf",
                chunk_index=0,
                page_start=1,
                page_end=1,
                page_numbers=(1,),
                section_heading="LABS",
                text="Glucose 96 mg/dL",
                text_sha256="a" * 64,
                chunker_version="v1",
                embedding_model_id="deterministic-hash-v1",
                vector_score=0.9,
                lexical_score=1.0,
                rrf_score=0.03,
                retrieval_sources=("vector", "lexical"),
                extraction_methods=("ocr",),
                quality_warnings=("ocr_fallback_used", "low_ocr_confidence"),
            ),
        ),
        warnings=("vector_retrieval_unavailable",),
        retrieval_ms=3.5,
    )

    ctx = assemble_rag_context(bundle, max_context_chars=4000)
    assert "<structured_record" in ctx.formatted_text
    assert "<document_chunk" in ctx.formatted_text
    assert any("OCR-extracted text" in item for item in ctx.inherited_limitations)
    assert any("Vector retrieval was unavailable" in item for item in ctx.inherited_limitations)

    with pytest.raises(ModelInvalidOutputError):
        validate_draft_generation_output(
            {"evidence_status": "invalid_status", "answer": "bad", "extra_field": 1}
        )


class _FakeExecResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)


class _StubDbSession:
    def __init__(self, chunk_rows=None, page_rows=None) -> None:
        self.added: list[object] = []
        self.commits = 0
        self._chunk_rows = chunk_rows or []
        self._page_rows = page_rows or []

    def execute(self, stmt, _params=None):
        sql = str(stmt)
        if "FROM document_chunks" in sql:
            return _FakeExecResult(self._chunk_rows)
        if "FROM document_pages" in sql:
            return _FakeExecResult(self._page_rows)
        return _FakeExecResult([])

    def add(self, obj: object) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        self.commits += 1


class _StubRetrievalService:
    def __init__(self, bundle: RetrievalBundle) -> None:
        self._bundle = bundle
        self.calls = 0

    def retrieve_patient_context(self, **_kwargs) -> RetrievalBundle:
        self.calls += 1
        return self._bundle


class _StubGateway:
    def __init__(
        self,
        *,
        payload: dict[str, object] | None = None,
        raw_text: str = "",
        raise_exc: Exception | None = None,
    ) -> None:
        self._payload = payload
        self._raw_text = raw_text
        self._raise_exc = raise_exc
        self.calls = 0
        self._metadata = ModelRuntimeMetadata(
            provider="ollama",
            model_id="medgemma-2-e4b-unverified",
            model_revision="unverified",
            runtime="ollama",
            prompt_version="grounded-emr-v1",
            verified=False,
            verification_note="MedGemma 2 E4B is unverified until runtime, license, and hardware checks are completed.",
        )

    @property
    def metadata(self) -> ModelRuntimeMetadata:
        return self._metadata

    def generate(self, _request: GenerationRequest) -> GenerationResponse:
        self.calls += 1
        if self._raise_exc is not None:
            raise self._raise_exc
        return GenerationResponse(
            raw_text=self._raw_text or json.dumps(self._payload or {}),
            structured_payload=self._payload,
            metadata=self._metadata,
            latency_ms=12.0,
        )

    def health_check(self) -> dict[str, object]:
        return {"available": True, "verified": False}


def test_grounded_generation_insufficient_evidence_schema_rejection_and_outage(
    unit_settings: Settings,
) -> None:
    hid = uuid4()
    uid = uuid4()
    pid = uuid4()
    cid = uuid4()
    did = uuid4()
    vid = uuid4()

    empty_bundle = RetrievalBundle(
        hospital_id=hid,
        patient_id=pid,
        plan=QueryPlan(
            task_type="lab_result_summary",
            normalized_question="Summarize glucose",
            search_terms=("glucose",),
            retrieve_structured=False,
            retrieve_unstructured=True,
            preferred_document_types=("lab_report",),
        ),
        retriever_version="hybrid-rrf-v1",
        structured_records=(),
        evidence_chunks=(),
        warnings=("no_matching_evidence_found",),
        retrieval_ms=1.2,
    )

    # 1. Empty evidence short-circuits before calling LLM
    gw_empty = _StubGateway()
    svc_empty = GroundedGenerationService(
        db=_StubDbSession(),  # type: ignore[arg-type]
        retrieval_service=_StubRetrievalService(empty_bundle),  # type: ignore[arg-type]
        model_gateway=gw_empty,
        settings=unit_settings,
    )
    empty_res = svc_empty.execute_patient_query(
        hospital_id=hid, user_id=uid, patient_id=pid, question="Summarize glucose"
    )
    assert gw_empty.calls == 0
    assert empty_res.status == "abstained"
    assert empty_res.evidence_status == "insufficient_evidence"

    evidence_bundle = RetrievalBundle(
        hospital_id=hid,
        patient_id=pid,
        plan=empty_bundle.plan,
        retriever_version="hybrid-rrf-v1",
        structured_records=(),
        evidence_chunks=(
            RetrievedEvidenceChunk(
                chunk_id=cid,
                document_id=did,
                document_version_id=vid,
                document_type="lab_report",
                display_name="lab.pdf",
                chunk_index=0,
                page_start=1,
                page_end=1,
                page_numbers=(1,),
                section_heading="LABS",
                text="Glucose 96 mg/dL",
                text_sha256="a" * 64,
                chunker_version="v1",
                embedding_model_id="deterministic-hash-v1",
                vector_score=0.95,
                lexical_score=1.0,
                rrf_score=0.03,
                retrieval_sources=("vector", "lexical"),
                extraction_methods=("native_text",),
                quality_warnings=(),
            ),
        ),
        warnings=(),
        retrieval_ms=2.0,
    )

    # 2. Valid grounded response persists query, response, and citation
    doc_row = Document(
        id=did,
        hospital_id=hid,
        patient_id=pid,
        document_type="lab_report",
        display_name="lab.pdf",
        status="active",
        created_by=uid,
    )
    ver_row = DocumentVersion(
        id=vid,
        hospital_id=hid,
        document_id=did,
        version_number=1,
        object_key="tenants/a/patients/p/documents/d/v1/lab.pdf",
        sha256="a" * 64,
        mime_type="application/pdf",
        size_bytes=100,
        page_count=1,
        processing_status="indexed",
        uploaded_by=uid,
    )
    chunk_row = DocumentChunk(
        id=cid,
        hospital_id=hid,
        document_version_id=vid,
        chunk_index=0,
        text="Glucose 96 mg/dL",
        text_sha256="a" * 64,
        page_start=1,
        page_end=1,
        char_offset_start=0,
        char_offset_end=16,
        section_heading="LABS",
        chunker_version="v1",
        chunk_metadata={},
        page_links=[],
    )
    db_ok = _StubDbSession(
        chunk_rows=[(chunk_row, ver_row, doc_row)],
        page_rows=[(vid, 1)],
    )
    gw_ok = _StubGateway(
        payload={
            "evidence_status": "answered",
            "answer": "Recorded glucose is 96 mg/dL.",
            "limitations": [],
            "citations": [
                {
                    "chunk_id": str(cid),
                    "document_id": str(did),
                    "document_version_id": str(vid),
                    "page_number": 1,
                    "quote": "Glucose 96 mg/dL",
                }
            ],
            "structured_references": [],
        }
    )
    svc_ok = GroundedGenerationService(
        db=db_ok,  # type: ignore[arg-type]
        retrieval_service=_StubRetrievalService(evidence_bundle),  # type: ignore[arg-type]
        model_gateway=gw_ok,
        settings=unit_settings,
    )
    ok_res = svc_ok.execute_patient_query(
        hospital_id=hid, user_id=uid, patient_id=pid, question="Summarize glucose"
    )
    assert ok_res.status == "completed"
    assert ok_res.evidence_status == "answered"
    assert len(ok_res.citations) == 1
    assert any("unverified" in lim.lower() for lim in ok_res.limitations)
    assert any(isinstance(obj, AiCitation) for obj in db_ok.added)

    # 3. Invalid model output schema causes safe abstention
    gw_bad = _StubGateway(payload={"unexpected": "schema"})
    svc_bad = GroundedGenerationService(
        db=_StubDbSession(),  # type: ignore[arg-type]
        retrieval_service=_StubRetrievalService(evidence_bundle),  # type: ignore[arg-type]
        model_gateway=gw_bad,
        settings=unit_settings,
    )
    bad_res = svc_bad.execute_patient_query(
        hospital_id=hid, user_id=uid, patient_id=pid, question="Summarize glucose"
    )
    assert bad_res.status == "abstained"
    assert bad_res.evidence_status == "insufficient_evidence"

    # 4. Model outage returns controlled 503 MODEL_UNAVAILABLE without fabricating an answer
    gw_down = _StubGateway(raise_exc=ModelUnavailableError("Ollama down"))
    svc_down = GroundedGenerationService(
        db=_StubDbSession(),  # type: ignore[arg-type]
        retrieval_service=_StubRetrievalService(evidence_bundle),  # type: ignore[arg-type]
        model_gateway=gw_down,
        settings=unit_settings,
    )
    with pytest.raises(AppError) as err:
        svc_down.execute_patient_query(
            hospital_id=hid, user_id=uid, patient_id=pid, question="Summarize glucose"
        )
    assert err.value.status_code == 503
    assert err.value.code == "MODEL_UNAVAILABLE"
    assert err.value.details[0]["failure_stage"] == "generation"
    assert err.value.details[0]["retrieval_preserved"] is True
    assert err.value.details[0]["chunk_count"] == 1

    # 5. Model timeout returns distinct 504 MODEL_TIMEOUT without masking it as MODEL_UNAVAILABLE
    gw_timeout = _StubGateway(raise_exc=ModelTimeoutError("Ollama read timed out"))
    svc_timeout = GroundedGenerationService(
        db=_StubDbSession(),  # type: ignore[arg-type]
        retrieval_service=_StubRetrievalService(evidence_bundle),  # type: ignore[arg-type]
        model_gateway=gw_timeout,
        settings=unit_settings,
    )
    with pytest.raises(AppError) as err_timeout:
        svc_timeout.execute_patient_query(
            hospital_id=hid, user_id=uid, patient_id=pid, question="Summarize glucose"
        )
    assert err_timeout.value.status_code == 504
    assert err_timeout.value.code == "MODEL_TIMEOUT"
    assert err_timeout.value.details[0]["failure_stage"] == "generation"
    assert err_timeout.value.details[0]["retrieval_preserved"] is True


def test_ollama_http_500_cuda_fallback_and_health_ps() -> None:
    calls: list[dict[str, object]] = []
    valid_json = json.dumps(
        {
            "evidence_status": "answered",
            "answer": "HbA1c is 6.8%.",
            "limitations": [],
            "citations": [],
            "structured_references": [],
        }
    )

    def _cuda_retry_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "medgemma2:e4b-q4_K_M"}]})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "medgemma2:e4b-q4_K_M"}]})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "thinking"]})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            calls.append(body)
            opts = body.get("options") or {}
            if "num_gpu" not in opts:
                return httpx.Response(
                    500,
                    json={"error": "llama-server process has terminated: CUDA error"},
                )
            assert opts["num_gpu"] == 0
            return httpx.Response(200, json={"message": {"content": valid_json}})
        return httpx.Response(404)

    gw = OllamaModelGateway(
        base_url="http://127.0.0.1:11434",
        model_id="medgemma2:e4b-q4_K_M",
        model_revision="e4b",
        prompt_version="grounded-emr-v1",
        client=httpx.Client(transport=httpx.MockTransport(_cuda_retry_handler)),
    )
    health = gw.health_check()
    assert health["available"] is True
    assert health["model_present"] is True
    assert health["model_loaded"] is True

    res = gw.generate(GenerationRequest(system_prompt="s", user_prompt="u"))
    assert len(calls) == 2
    assert res.structured_payload is not None
    assert res.structured_payload["answer"] == "HbA1c is 6.8%."

    # Non-CUDA HTTP 500 surfaces explicit HTTP status error without fabricating output
    def _http_500_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        return httpx.Response(500, json={"error": "internal server failure"})

    gw_500 = OllamaModelGateway(
        base_url="http://127.0.0.1:11434",
        model_id="qwen2.5:7b",
        model_revision="local",
        prompt_version="grounded-emr-v1",
        num_gpu=10,
        client=httpx.Client(transport=httpx.MockTransport(_http_500_handler)),
    )
    with pytest.raises(ModelUnavailableError) as err_500:
        gw_500.generate(GenerationRequest(system_prompt="s", user_prompt="u"))
    assert "HTTP 500" in str(err_500.value)
