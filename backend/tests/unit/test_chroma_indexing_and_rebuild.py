"""Unit tests for Task 10 ChromaDB indexing, rebuild, outage, and DB revalidation."""

from uuid import UUID, uuid4

import chromadb
import pytest

from app.core.config import Settings
from app.models.document import Document, DocumentChunk, DocumentVersion
from app.rag.embeddings import DeterministicHashEmbeddingAdapter
from app.rag.indexing import (
    ChromaVectorIndex,
    VectorCandidate,
    VectorIndexError,
    VectorIndexUnavailableError,
    VectorRecordInput,
    build_chroma_collection_name,
)
from app.services.vector_index_service import VectorIndexService
import app.workers.tasks  # noqa: F401
from app.workers.celery_app import celery_app
from app.workers.retry_policy import classify_processing_error


def _make_ephemeral_index(dim: int = 32) -> ChromaVectorIndex:
    client = chromadb.EphemeralClient()
    return ChromaVectorIndex(
        client=client,
        collection_name=f"test_emr_{uuid4().hex[:8]}",
        expected_dimension=dim,
    )


def test_chroma_collection_naming_and_task_registration(unit_settings: Settings) -> None:
    c1 = build_chroma_collection_name(
        prefix=unit_settings.CHROMA_COLLECTION_PREFIX,
        embedding_model_id="BAAI/bge-small-en-v1.5",
        embedding_dimension=384,
    )
    c2 = build_chroma_collection_name(
        prefix=unit_settings.CHROMA_COLLECTION_PREFIX,
        embedding_model_id="BAAI/bge-base-en-v1.5",
        embedding_dimension=768,
    )
    assert c1 != c2
    assert c1 == "emr_chunks_BAAI_bge-small-en-v1.5_384"
    assert "app.workers.tasks.index_document_version" in celery_app.tasks


def test_chroma_upsert_is_idempotent_omits_documents_and_filters_by_scope() -> None:
    embedder = DeterministicHashEmbeddingAdapter(dimension=32)
    index = _make_ephemeral_index(dim=32)

    hosp_a = uuid4()
    hosp_b = uuid4()
    pat_a1 = uuid4()
    pat_a2 = uuid4()
    pat_b1 = uuid4()
    doc_a1 = uuid4()
    doc_a2 = uuid4()
    doc_b1 = uuid4()
    ver_a1 = uuid4()
    ver_a2 = uuid4()
    ver_b1 = uuid4()

    texts = [
        "Hemoglobin 13.8 g/dL in synthetic lab report.",
        "Patient A2 chest radiograph normal.",
        "Hospital B confidential synthetic record.",
    ]
    vecs = embedder.embed_texts(texts).vectors
    chunk_ids = [uuid4(), uuid4(), uuid4()]

    records = [
        VectorRecordInput(
            chunk_id=chunk_ids[0],
            embedding=vecs[0],
            hospital_id=hosp_a,
            patient_id=pat_a1,
            document_id=doc_a1,
            document_version_id=ver_a1,
            chunk_index=0,
            page_start=1,
            page_end=1,
            chunker_version="v1",
            embedding_model_id=embedder.metadata.model_id,
            embedding_model_revision=embedder.metadata.model_revision,
            embedding_dimension=32,
        ),
        VectorRecordInput(
            chunk_id=chunk_ids[1],
            embedding=vecs[1],
            hospital_id=hosp_a,
            patient_id=pat_a2,
            document_id=doc_a2,
            document_version_id=ver_a2,
            chunk_index=0,
            page_start=1,
            page_end=1,
            chunker_version="v1",
            embedding_model_id=embedder.metadata.model_id,
            embedding_model_revision=embedder.metadata.model_revision,
            embedding_dimension=32,
        ),
        VectorRecordInput(
            chunk_id=chunk_ids[2],
            embedding=vecs[2],
            hospital_id=hosp_b,
            patient_id=pat_b1,
            document_id=doc_b1,
            document_version_id=ver_b1,
            chunk_index=0,
            page_start=1,
            page_end=1,
            chunker_version="v1",
            embedding_model_id=embedder.metadata.model_id,
            embedding_model_revision=embedder.metadata.model_revision,
            embedding_dimension=32,
        ),
    ]

    assert index.upsert_chunks(records) == 3
    assert index.count() == 3

    # Duplicate upsert with same stable IDs must not create duplicate vectors
    assert index.upsert_chunks(records) == 3
    assert index.count() == 3

    # Canonical text must NOT be stored inside ChromaDB documents
    raw = index._get_collection().get(ids=[str(chunk_ids[0])], include=["documents", "metadatas"])
    assert raw["documents"] == [None]
    assert raw["metadatas"][0]["hospital_id"] == str(hosp_a)
    assert raw["metadatas"][0]["patient_id"] == str(pat_a1)

    # Scoped query returns only matching tenant & patient
    q_vec = embedder.embed_query("Hemoglobin lab report")
    hits_a1 = index.query_patient_chunks(
        hospital_id=hosp_a, patient_id=pat_a1, query_embedding=q_vec, top_k=10
    )
    assert [h.chunk_id for h in hits_a1] == [chunk_ids[0]]

    # Cross-tenant query for Patient A1 using Hospital B returns zero hits
    cross_hits = index.query_patient_chunks(
        hospital_id=hosp_b, patient_id=pat_a1, query_embedding=q_vec, top_k=10
    )
    assert cross_hits == []


def test_chroma_outage_handling_and_retry_classification() -> None:
    class _BrokenClient:
        def get_or_create_collection(self, **_kwargs):
            raise ConnectionError("ChromaDB unavailable")

        def delete_collection(self, **_kwargs):
            raise ConnectionError("ChromaDB unavailable")

        def heartbeat(self):
            raise ConnectionError("ChromaDB unavailable")

    broken_index = ChromaVectorIndex(
        client=_BrokenClient(),  # type: ignore[arg-type]
        collection_name="broken_collection",
        expected_dimension=32,
    )
    assert broken_index.health_check() is False

    record = VectorRecordInput(
        chunk_id=uuid4(),
        embedding=[0.1] * 32,
        hospital_id=uuid4(),
        patient_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        chunk_index=0,
        page_start=1,
        page_end=1,
        chunker_version="v1",
        embedding_model_id="test",
        embedding_model_revision="v1",
        embedding_dimension=32,
    )

    with pytest.raises(VectorIndexUnavailableError) as exc_info:
        broken_index.upsert_chunks([record])

    classification = classify_processing_error(exc_info.value)
    assert classification.is_transient is True
    assert classification.error_code == "VECTOR_INDEX_UNAVAILABLE"

    with pytest.raises(VectorIndexUnavailableError):
        broken_index.query_patient_chunks(
            hospital_id=uuid4(), patient_id=uuid4(), query_embedding=[0.1] * 32
        )

    assert classify_processing_error(VectorIndexError("bad dim")).is_transient is False


class _FakeResult:
    def __init__(self, items):
        self._items = list(items)

    def first(self):
        return self._items[0] if self._items else None

    def scalars(self):
        return self

    def all(self):
        return list(self._items)


class _FakeIndexSession:
    """In-memory session double storing canonical Document, Version, and Chunks."""

    def __init__(self, rows: list[tuple[DocumentChunk, DocumentVersion, Document]]) -> None:
        self.rows = rows
        self.commits = 0

    def execute(self, stmt, _params=None):
        sql = str(stmt)
        if "set_config" in sql:
            return _FakeResult([])
        if "FROM document_chunks" in sql and "JOIN document_versions" in sql:
            # Filter out inactive or cross-patient items when revalidating in unit test
            return _FakeResult(self._filter_rows(stmt))
        if "FROM document_versions" in sql:
            return _FakeResult([(self.rows[0][1], self.rows[0][2])])
        if "FROM document_chunks" in sql:
            return _FakeResult([r[0] for r in self.rows])
        raise AssertionError(f"Unexpected SQL: {sql}")

    def _filter_rows(self, stmt):
        # Extract literal/bound criteria for patient/hospital in revalidate tests
        params = stmt.compile().params
        target_ids = None
        target_patient = None
        target_hospital = None
        for key, val in params.items():
            if "id" in key and isinstance(val, (list, tuple)):
                target_ids = set(val)
            elif "patient_id" in key and isinstance(val, UUID):
                target_patient = val
            elif "hospital_id" in key and isinstance(val, UUID) and target_hospital is None:
                target_hospital = val

        out = []
        for chunk, ver, doc in self.rows:
            if doc.status != "active":
                continue
            if ver.processing_status not in ("extracted", "indexed"):
                continue
            if target_ids is not None and chunk.id not in target_ids:
                continue
            if target_hospital is not None and doc.hospital_id != target_hospital:
                continue
            if target_patient is not None and doc.patient_id != target_patient:
                continue
            out.append((chunk, ver, doc))
        return out

    def commit(self) -> None:
        self.commits += 1

    def flush(self) -> None:
        pass


def test_db_ownership_revalidation_and_rebuild_from_canonical_chunks() -> None:
    embedder = DeterministicHashEmbeddingAdapter(dimension=32)
    index = _make_ephemeral_index(dim=32)

    hosp_a = uuid4()
    pat_a = uuid4()
    pat_other = uuid4()
    doc_a = uuid4()
    doc_other = uuid4()
    ver_a = uuid4()
    ver_other = uuid4()

    doc_row_a = Document(
        id=doc_a,
        hospital_id=hosp_a,
        patient_id=pat_a,
        document_type="lab_report",
        display_name="panel.pdf",
        status="active",
        created_by=uuid4(),
    )
    ver_row_a = DocumentVersion(
        id=ver_a,
        hospital_id=hosp_a,
        document_id=doc_a,
        version_number=1,
        object_key="tenants/a/patients/p/documents/d/v1/x.pdf",
        sha256="a" * 64,
        mime_type="application/pdf",
        size_bytes=100,
        page_count=1,
        processing_status="extracted",
        uploaded_by=uuid4(),
    )
    chunk_a = DocumentChunk(
        id=uuid4(),
        hospital_id=hosp_a,
        document_version_id=ver_a,
        chunk_index=0,
        text="Canonical PostgreSQL text: Glucose 95 mg/dL.",
        text_sha256="b" * 64,
        page_start=1,
        page_end=1,
        char_offset_start=0,
        char_offset_end=42,
        section_heading="LAB",
        chunker_version="v1",
        chunk_metadata={},
        page_links=[],
    )

    # Another patient's chunk in same hospital
    doc_row_other = Document(
        id=doc_other,
        hospital_id=hosp_a,
        patient_id=pat_other,
        document_type="lab_report",
        display_name="other.pdf",
        status="active",
        created_by=uuid4(),
    )
    ver_row_other = DocumentVersion(
        id=ver_other,
        hospital_id=hosp_a,
        document_id=doc_other,
        version_number=1,
        object_key="tenants/a/patients/o/documents/d/v1/y.pdf",
        sha256="c" * 64,
        mime_type="application/pdf",
        size_bytes=100,
        page_count=1,
        processing_status="extracted",
        uploaded_by=uuid4(),
    )
    chunk_other = DocumentChunk(
        id=uuid4(),
        hospital_id=hosp_a,
        document_version_id=ver_other,
        chunk_index=0,
        text="Other patient confidential clinical text.",
        text_sha256="d" * 64,
        page_start=1,
        page_end=1,
        char_offset_start=0,
        char_offset_end=40,
        section_heading="LAB",
        chunker_version="v1",
        chunk_metadata={},
        page_links=[],
    )

    db = _FakeIndexSession(
        [
            (chunk_a, ver_row_a, doc_row_a),
            (chunk_other, ver_row_other, doc_row_other),
        ]
    )
    service = VectorIndexService(
        db=db,  # type: ignore[arg-type]
        vector_index=index,
        embedding_adapter=embedder,
    )

    # 1. Full rebuild indexes both canonical chunks and transitions versions to indexed
    rebuild_res = service.rebuild_index(reset=True)
    assert rebuild_res.versions_indexed == 2
    assert rebuild_res.chunks_indexed == 2
    assert index.count() == 2
    assert ver_row_a.processing_status == "indexed"

    # 2. Wipe Chroma completely and verify rebuild restores exact count without losing text
    index.reset_collection()
    assert index.count() == 0
    rebuild_2 = service.rebuild_index(reset=False)
    assert rebuild_2.chunks_indexed == 2
    assert index.count() == 2

    # 3. Ownership revalidation rejects forged/unauthorized candidate IDs returned by vector layer
    forged_or_other_id = chunk_other.id
    nonexistent_id = uuid4()
    revalidated = service.revalidate_candidates(
        hospital_id=hosp_a,
        patient_id=pat_a,
        candidates=[
            VectorCandidate(chunk_id=forged_or_other_id, distance=0.05, score=0.95, metadata={}),
            VectorCandidate(chunk_id=nonexistent_id, distance=0.10, score=0.90, metadata={}),
            VectorCandidate(chunk_id=chunk_a.id, distance=0.15, score=0.85, metadata={}),
        ],
    )
    assert len(revalidated) == 1
    assert revalidated[0].chunk_id == chunk_a.id
    assert revalidated[0].text == "Canonical PostgreSQL text: Glucose 95 mg/dL."
