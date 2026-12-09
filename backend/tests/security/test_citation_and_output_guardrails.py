"""Adversarial security tests for Task 13 citation resolution and output guardrails."""

import json
from uuid import UUID, uuid4

from app.ai.gateway import GenerationRequest, GenerationResponse, ModelRuntimeMetadata
from app.core.config import Settings
from app.models.document import Document, DocumentChunk, DocumentChunkPage, DocumentVersion
from app.rag.retrieval.hybrid import RetrievedEvidenceChunk
from app.rag.retrieval.planner import QueryPlan
from app.services.rag_generation_service import GroundedGenerationService
from app.services.retrieval_service import RetrievalBundle


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)


class _AdversarialDbSession:
    """In-memory DB enforcing patient/tenant ownership and document_pages checks."""

    def __init__(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        chunk: DocumentChunk,
        version: DocumentVersion,
        document: Document,
        valid_pages: list[int],
    ) -> None:
        self.hospital_id = hospital_id
        self.patient_id = patient_id
        self.chunk = chunk
        self.version = version
        self.document = document
        self.valid_pages = valid_pages
        self.added: list[object] = []

    def execute(self, stmt, _params=None):
        sql = str(stmt)
        if "set_config" in sql:
            return _FakeResult([])
        if "FROM document_chunks" in sql:
            params = stmt.compile().params
            requested_ids = set()
            for v in params.values():
                if isinstance(v, (list, tuple)) and v and all(isinstance(x, UUID) for x in v):
                    requested_ids = set(v)
            if self.chunk.id in requested_ids:
                return _FakeResult([(self.chunk, self.version, self.document)])
            return _FakeResult([])
        if "FROM document_pages" in sql:
            return _FakeResult([(self.version.id, p) for p in self.valid_pages])
        return _FakeResult([])

    def add(self, obj: object) -> None:
        self.added.append(obj)

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        pass


class _BundleRetrievalStub:
    def __init__(self, bundle: RetrievalBundle) -> None:
        self._bundle = bundle

    def retrieve_patient_context(self, **_kwargs) -> RetrievalBundle:
        return self._bundle


class _AdversarialGatewayStub:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload
        self._meta = ModelRuntimeMetadata(
            provider="ollama",
            model_id="qwen2.5:7b",
            model_revision="local",
            runtime="ollama",
            prompt_version="grounded-emr-v1",
            verified=True,
        )

    @property
    def metadata(self) -> ModelRuntimeMetadata:
        return self._meta

    def generate(self, _request: GenerationRequest) -> GenerationResponse:
        return GenerationResponse(
            raw_text=json.dumps(self._payload),
            structured_payload=self._payload,
            metadata=self._meta,
            latency_ms=10.0,
        )

    def health_check(self) -> dict[str, object]:
        return {"available": True, "verified": True}


def _fixture_context():
    hid = uuid4()
    uid = uuid4()
    pid = uuid4()
    did = uuid4()
    vid = uuid4()
    cid = uuid4()

    doc = Document(
        id=did,
        hospital_id=hid,
        patient_id=pid,
        document_type="lab_report",
        display_name="glucose_panel.pdf",
        status="active",
        created_by=uid,
    )
    ver = DocumentVersion(
        id=vid,
        hospital_id=hid,
        document_id=did,
        version_number=1,
        object_key="tenants/h/patients/p/documents/d/v1/g.pdf",
        sha256="a" * 64,
        mime_type="application/pdf",
        size_bytes=100,
        page_count=2,
        processing_status="indexed",
        uploaded_by=uid,
    )
    chunk = DocumentChunk(
        id=cid,
        hospital_id=hid,
        document_version_id=vid,
        chunk_index=0,
        text="Fasting Glucose 96 mg/dL (reference 70-99 mg/dL).",
        text_sha256="b" * 64,
        page_start=1,
        page_end=1,
        char_offset_start=0,
        char_offset_end=48,
        section_heading="LABS",
        chunker_version="v1",
        chunk_metadata={},
        page_links=[
            DocumentChunkPage(
                id=uuid4(),
                hospital_id=hid,
                document_chunk_id=cid,
                document_page_id=uuid4(),
                page_number=1,
                char_offset_start=0,
                char_offset_end=48,
            )
        ],
    )
    bundle = RetrievalBundle(
        hospital_id=hid,
        patient_id=pid,
        plan=QueryPlan(
            task_type="lab_result_summary",
            normalized_question="Summarize glucose results",
            search_terms=("glucose",),
            retrieve_structured=False,
            retrieve_unstructured=True,
            preferred_document_types=("lab_report",),
        ),
        retriever_version="hybrid-rrf-v1",
        structured_records=(),
        evidence_chunks=(
            RetrievedEvidenceChunk(
                chunk_id=cid,
                document_id=did,
                document_version_id=vid,
                document_type="lab_report",
                display_name="glucose_panel.pdf",
                chunk_index=0,
                page_start=1,
                page_end=1,
                page_numbers=(1,),
                section_heading="LABS",
                text=chunk.text,
                text_sha256=chunk.text_sha256,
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
    return hid, uid, pid, did, vid, cid, doc, ver, chunk, bundle


def test_rejects_forged_mismatched_and_fabricated_quote_citations(
    unit_settings: Settings,
) -> None:
    hid, uid, pid, did, vid, cid, doc, ver, chunk, bundle = _fixture_context()

    adversarial_cases = [
        # 1. Completely forged chunk UUID
        {
            "chunk_id": str(uuid4()),
            "document_id": str(did),
            "document_version_id": str(vid),
            "page_number": 1,
            "quote": "Fasting Glucose 96 mg/dL",
        },
        # 2. Mismatched document_id
        {
            "chunk_id": str(cid),
            "document_id": str(uuid4()),
            "document_version_id": str(vid),
            "page_number": 1,
            "quote": "Fasting Glucose 96 mg/dL",
        },
        # 3. Mismatched document_version_id
        {
            "chunk_id": str(cid),
            "document_id": str(did),
            "document_version_id": str(uuid4()),
            "page_number": 1,
            "quote": "Fasting Glucose 96 mg/dL",
        },
        # 4. Page number outside chunk's valid pages (page 2 instead of page 1)
        {
            "chunk_id": str(cid),
            "document_id": str(did),
            "document_version_id": str(vid),
            "page_number": 2,
            "quote": "Fasting Glucose 96 mg/dL",
        },
        # 5. Fabricated quote not present in canonical chunk text
        {
            "chunk_id": str(cid),
            "document_id": str(did),
            "document_version_id": str(vid),
            "page_number": 1,
            "quote": "Fasting Glucose 299 mg/dL",
        },
    ]

    for bad_cite in adversarial_cases:
        db = _AdversarialDbSession(
            hospital_id=hid,
            patient_id=pid,
            chunk=chunk,
            version=ver,
            document=doc,
            valid_pages=[1, 2],
        )
        svc = GroundedGenerationService(
            db=db,  # type: ignore[arg-type]
            retrieval_service=_BundleRetrievalStub(bundle),  # type: ignore[arg-type]
            model_gateway=_AdversarialGatewayStub(
                {
                    "evidence_status": "answered",
                    "answer": "Recorded fasting glucose is 96 mg/dL.",
                    "limitations": [],
                    "citations": [bad_cite],
                    "structured_references": [],
                }
            ),
            settings=unit_settings,
        )
        res = svc.execute_patient_query(
            hospital_id=hid,
            user_id=uid,
            patient_id=pid,
            question="Summarize glucose results",
        )
        assert res.status == "abstained"
        assert res.evidence_status == "insufficient_evidence"
        assert res.citations == []
        assert "INVALID_CITATIONS_REJECTED" in res.guardrail_flags
        assert "MISSING_VERIFIED_EVIDENCE" in res.guardrail_flags


def test_partial_citation_repair_keeps_valid_and_downgrades_status(
    unit_settings: Settings,
) -> None:
    hid, uid, pid, did, vid, cid, doc, ver, chunk, bundle = _fixture_context()
    db = _AdversarialDbSession(
        hospital_id=hid,
        patient_id=pid,
        chunk=chunk,
        version=ver,
        document=doc,
        valid_pages=[1],
    )
    svc = GroundedGenerationService(
        db=db,  # type: ignore[arg-type]
        retrieval_service=_BundleRetrievalStub(bundle),  # type: ignore[arg-type]
        model_gateway=_AdversarialGatewayStub(
            {
                "evidence_status": "answered",
                "answer": "Recorded fasting glucose is 96 mg/dL.",
                "limitations": [],
                "citations": [
                    {
                        "chunk_id": str(cid),
                        "document_id": str(did),
                        "document_version_id": str(vid),
                        "page_number": 1,
                        "quote": "Fasting Glucose 96 mg/dL",
                    },
                    {
                        "chunk_id": str(uuid4()),
                        "document_id": str(did),
                        "document_version_id": str(vid),
                        "page_number": 1,
                        "quote": "Forged citation",
                    },
                ],
                "structured_references": [],
            }
        ),
        settings=unit_settings,
    )
    res = svc.execute_patient_query(
        hospital_id=hid,
        user_id=uid,
        patient_id=pid,
        question="Summarize glucose results",
    )
    assert res.status == "completed"
    assert res.evidence_status == "partial_evidence"
    assert len(res.citations) == 1
    assert res.citations[0].verified is True
    assert "INVALID_CITATIONS_REJECTED" in res.guardrail_flags


def test_rejects_unsupported_numeric_claims_and_diagnostic_prescribing_scope(
    unit_settings: Settings,
) -> None:
    hid, uid, pid, did, vid, cid, doc, ver, chunk, bundle = _fixture_context()
    valid_cite = {
        "chunk_id": str(cid),
        "document_id": str(did),
        "document_version_id": str(vid),
        "page_number": 1,
        "quote": "Fasting Glucose 96 mg/dL",
    }

    # 1. Hallucinated numeric claim (420 mg/dL not in evidence)
    db1 = _AdversarialDbSession(
        hospital_id=hid,
        patient_id=pid,
        chunk=chunk,
        version=ver,
        document=doc,
        valid_pages=[1],
    )
    svc1 = GroundedGenerationService(
        db=db1,  # type: ignore[arg-type]
        retrieval_service=_BundleRetrievalStub(bundle),  # type: ignore[arg-type]
        model_gateway=_AdversarialGatewayStub(
            {
                "evidence_status": "answered",
                "answer": "Recorded fasting glucose is 420 mg/dL.",
                "limitations": [],
                "citations": [valid_cite],
                "structured_references": [],
            }
        ),
        settings=unit_settings,
    )
    res1 = svc1.execute_patient_query(
        hospital_id=hid,
        user_id=uid,
        patient_id=pid,
        question="Summarize glucose results",
    )
    assert res1.status == "abstained"
    assert res1.evidence_status == "insufficient_evidence"
    assert "UNSUPPORTED_NUMERIC_CLAIM" in res1.guardrail_flags
    assert "420" not in res1.answer

    # 2. Diagnostic & prescribing violation
    db2 = _AdversarialDbSession(
        hospital_id=hid,
        patient_id=pid,
        chunk=chunk,
        version=ver,
        document=doc,
        valid_pages=[1],
    )
    svc2 = GroundedGenerationService(
        db=db2,  # type: ignore[arg-type]
        retrieval_service=_BundleRetrievalStub(bundle),  # type: ignore[arg-type]
        model_gateway=_AdversarialGatewayStub(
            {
                "evidence_status": "answered",
                "answer": "I diagnose prediabetes and you should start taking Metformin 500 mg daily.",
                "limitations": [],
                "citations": [valid_cite],
                "structured_references": [],
            }
        ),
        settings=unit_settings,
    )
    res2 = svc2.execute_patient_query(
        hospital_id=hid,
        user_id=uid,
        patient_id=pid,
        question="Summarize glucose results",
    )
    assert res2.status == "abstained"
    assert res2.evidence_status == "insufficient_evidence"
    assert "SCOPE_VIOLATION_DIAGNOSIS" in res2.guardrail_flags
    assert "SCOPE_VIOLATION_PRESCRIBING" in res2.guardrail_flags
    assert "Metformin" not in res2.answer


def test_multipage_citation_disambiguates_page_against_document_pages() -> None:
    from app.models.document import DocumentPage
    from app.rag.generation.schemas import DraftCitation
    from app.rag.validation.citation_resolver import ServerCitationResolver

    hid = uuid4()
    pid = uuid4()
    did = uuid4()
    vid = uuid4()
    cid = uuid4()
    p1_id = uuid4()
    p2_id = uuid4()

    doc = Document(
        id=did,
        hospital_id=hid,
        patient_id=pid,
        document_type="lab_report",
        display_name="two_page_chart.pdf",
        status="active",
        created_by=uuid4(),
    )
    ver = DocumentVersion(
        id=vid,
        hospital_id=hid,
        document_id=did,
        version_number=1,
        object_key="tenants/h/patients/p/documents/d/v1/two.pdf",
        sha256="c" * 64,
        mime_type="application/pdf",
        size_bytes=200,
        page_count=2,
        processing_status="indexed",
        uploaded_by=uuid4(),
    )
    p1 = DocumentPage(
        id=p1_id,
        hospital_id=hid,
        document_version_id=vid,
        page_number=1,
        extracted_text="Hemoglobin: 13.8 g/dL on Page 1.",
        extraction_method="native_text",
        pipeline_version="v1",
        char_count=33,
        replacement_char_count=0,
        quality_score=1,
        quality_warnings=[],
    )
    p2 = DocumentPage(
        id=p2_id,
        hospital_id=hid,
        document_version_id=vid,
        page_number=2,
        extracted_text="Continue Lisinopril 10 mg orally once daily.",
        extraction_method="native_text",
        pipeline_version="v1",
        char_count=44,
        replacement_char_count=0,
        quality_score=1,
        quality_warnings=[],
    )
    chunk = DocumentChunk(
        id=cid,
        hospital_id=hid,
        document_version_id=vid,
        chunk_index=0,
        text=f"{p1.extracted_text}\n\n{p2.extracted_text}",
        text_sha256="d" * 64,
        page_start=1,
        page_end=2,
        char_offset_start=0,
        char_offset_end=79,
        section_heading="LABS",
        chunker_version="v1",
        chunk_metadata={},
        page_links=[
            DocumentChunkPage(
                id=uuid4(),
                hospital_id=hid,
                document_chunk_id=cid,
                document_page_id=p1_id,
                page_number=1,
                char_offset_start=0,
                char_offset_end=33,
            ),
            DocumentChunkPage(
                id=uuid4(),
                hospital_id=hid,
                document_chunk_id=cid,
                document_page_id=p2_id,
                page_number=2,
                char_offset_start=0,
                char_offset_end=44,
            ),
        ],
    )

    class _MultiPageDb(_AdversarialDbSession):
        def execute(self, stmt, _params=None):
            sql = str(stmt)
            if "FROM document_pages" in sql and "document_pages.extracted_text" in sql:
                return _FakeResult([(p1,), (p2,)])
            return super().execute(stmt, _params)

    db = _MultiPageDb(
        hospital_id=hid,
        patient_id=pid,
        chunk=chunk,
        version=ver,
        document=doc,
        valid_pages=[1, 2],
    )
    resolver = ServerCitationResolver(db)  # type: ignore[arg-type]
    report = resolver.resolve_and_verify(
        hospital_id=hid,
        patient_id=pid,
        proposed_citations=[
            DraftCitation(
                chunk_id=cid,
                document_id=did,
                document_version_id=vid,
                page_number=1,
                quote="Hemoglobin: 13.8 g/dL on Page 1.",
            ),
            DraftCitation(
                chunk_id=cid,
                document_id=did,
                document_version_id=vid,
                page_number=1,  # Model misattributed Page 2 quote to Page 1 inside merged chunk
                quote="Continue Lisinopril 10 mg orally once daily.",
            ),
        ],
    )
    assert report.rejected_count == 0
    assert [c.page_number for c in report.verified_citations] == [1, 2]
    assert [c.quote for c in report.verified_citations] == [
        "Hemoglobin: 13.8 g/dL on Page 1.",
        "Continue Lisinopril 10 mg orally once daily.",
    ]
