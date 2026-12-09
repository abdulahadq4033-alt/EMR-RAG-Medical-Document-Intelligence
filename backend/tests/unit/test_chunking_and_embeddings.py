"""Deterministic unit tests for Task 09 chunking, embeddings, and idempotency."""

import warnings
from uuid import UUID, uuid4

import numpy as np
from pydantic import ValidationError
import pytest
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import configure_mappers

from app.core.config import Settings
from app.database.base import Base
import app.models  # noqa: F401
from app.models import (
    DocumentChunk,
    DocumentChunkPage,
    DocumentPage,
    DocumentVersion,
)
from app.processing.chunking import PageTextInput, StructureAwareChunker
from app.rag.embeddings import (
    DeterministicHashEmbeddingAdapter,
    EmbeddingError,
    EmbeddingUnavailableError,
    SentenceTransformerEmbeddingAdapter,
)
from app.services.chunking_service import DocumentChunkingService
import app.workers.tasks  # noqa: F401
from app.workers.celery_app import celery_app


def test_chunk_models_registered_and_config_validates_budget(
    unit_settings: Settings,
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        configure_mappers()

    assert {"document_chunks", "document_chunk_pages"}.issubset(
        set(Base.metadata.tables.keys())
    )
    for model in (DocumentChunk, DocumentChunkPage):
        for fk in model.__table__.foreign_keys:
            assert fk.ondelete == "RESTRICT"

    assert "app.workers.tasks.chunk_and_embed_document_version" in celery_app.tasks

    with pytest.raises(ValidationError, match="CHUNK_OVERLAP_CHARS"):
        Settings(
            _env_file=None,
            CHUNK_MAX_CHARS=300,
            CHUNK_OVERLAP_CHARS=300,
        )

    chunker = StructureAwareChunker.from_settings(unit_settings)
    assert chunker.chunker_version == unit_settings.CHUNKER_VERSION
    assert chunker.max_chars == unit_settings.CHUNK_MAX_CHARS
    assert chunker.overlap_chars == unit_settings.CHUNK_OVERLAP_CHARS


def test_structure_aware_chunker_preserves_headings_tables_and_multipage_spans() -> None:
    p1_id = uuid4()
    p2_id = uuid4()
    pages = [
        PageTextInput(
            document_page_id=p1_id,
            page_number=1,
            extracted_text=(
                "LABORATORY RESULTS\n"
                "Synthetic panel collected on 2026-11-01.\n\n"
                "Test | Result | Unit | Reference Range\n"
                "---|---|---|---\n"
                "Hemoglobin | 13.8 | g/dL | 12.0-16.0\n"
                "Sodium | 140 | mmol/L | 135-145\n"
                "Potassium | 4.2 | mmol/L | 3.5-5.1\n"
                "Creatinine | 0.9 | mg/dL | 0.6-1.2\n"
                "Glucose | 96 | mg/dL | 70-99"
            ),
            extraction_method="native_text",
        ),
        PageTextInput(
            document_page_id=p2_id,
            page_number=2,
            extracted_text=(
                "Continuation of laboratory comments: patient fasted for 10 hours.\n\n"
                "MEDICATIONS:\n"
                "Metformin 500 mg oral twice daily."
            ),
            extraction_method="ocr",
            quality_warnings=("ocr_fallback_used",),
        ),
    ]

    chunker = StructureAwareChunker(
        chunker_version="v1-test",
        max_chars=150,
        overlap_chars=20,
    )
    chunks_run_1 = chunker.chunk_pages(pages)
    chunks_run_2 = chunker.chunk_pages(pages)

    # Deterministic across runs
    assert chunks_run_1 == chunks_run_2
    assert [c.chunk_index for c in chunks_run_1] == list(range(len(chunks_run_1)))
    assert all(c.chunker_version == "v1-test" for c in chunks_run_1)

    # Every table split chunk must keep the table header line intact
    table_chunks = [c for c in chunks_run_1 if c.metadata["has_table"]]
    assert len(table_chunks) >= 2
    for t_chunk in table_chunks:
        assert "Test | Result | Unit | Reference Range" in t_chunk.text

    # At least one chunk spans both page 1 and page 2 (or check multi-page merge with larger budget)
    big_chunker = StructureAwareChunker(
        chunker_version="v1-big",
        max_chars=700,
        overlap_chars=50,
    )
    merged_chunks = big_chunker.chunk_pages(pages)
    multipage = [c for c in merged_chunks if c.page_start < c.page_end]
    assert len(multipage) >= 1
    mp = multipage[0]
    assert mp.page_start == 1
    assert mp.page_end == 2
    assert [s.document_page_id for s in mp.page_spans] == [p1_id, p2_id]
    assert "ocr_fallback_used" in mp.metadata["quality_warnings"]


def test_deterministic_and_sentence_transformer_embedding_adapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = DeterministicHashEmbeddingAdapter(dimension=64)
    res_1 = adapter.embed_texts(["Hemoglobin 13.8 g/dL", "Glucose   96 mg/dL"])
    res_2 = adapter.embed_texts(["Hemoglobin   13.8\ng/dL", "Glucose 96 mg/dL"])

    assert res_1.metadata.model_id == "deterministic-hash-v1"
    assert res_1.metadata.dimension == 64
    assert res_1.metadata.preprocessing_version == "v1"
    assert res_1.vectors == res_2.vectors
    assert len(res_1.vectors[0]) == 64
    assert res_1.vectors[0] != res_1.vectors[1]

    # SentenceTransformer adapter validates dimension mismatch & unavailable models
    class _FakeModelOk:
        def encode(self, texts, **_kwargs):
            return np.ones((len(texts), 4), dtype=np.float32)

    class _FakeModelBadDim:
        def encode(self, texts, **_kwargs):
            return np.ones((len(texts), 8), dtype=np.float32)

    st_adapter = SentenceTransformerEmbeddingAdapter(
        model_id="BAAI/bge-small-en-v1.5",
        model_revision="main",
        expected_dimension=4,
        preprocessing_version="v1",
        local_files_only=True,
    )
    monkeypatch.setattr(st_adapter, "_load_model", lambda: _FakeModelOk())
    st_res = st_adapter.embed_texts(["Synthetic clinical note"])
    assert len(st_res.vectors) == 1
    assert len(st_res.vectors[0]) == 4
    assert st_res.metadata.model_id == "BAAI/bge-small-en-v1.5"
    assert len(st_adapter.embed_query("query")) == 4

    monkeypatch.setattr(st_adapter, "_load_model", lambda: _FakeModelBadDim())
    with pytest.raises(EmbeddingError, match="dimension mismatch"):
        st_adapter.embed_texts(["test"])

    failing_adapter = SentenceTransformerEmbeddingAdapter(
        model_id="nonexistent/missing-local-model",
        expected_dimension=384,
        local_files_only=True,
    )
    with pytest.raises(EmbeddingUnavailableError):
        failing_adapter.embed_texts(["test"])
    assert failing_adapter.health_check() is False


class _FakeResult:
    def __init__(self, items):
        self._items = list(items)

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalars(self):
        return self

    def all(self):
        return list(self._items)


class _FakeChunkSession:
    """In-memory session double verifying idempotent upsert and shrink cleanup."""

    def __init__(
        self,
        *,
        version: DocumentVersion,
        pages: list[DocumentPage],
    ) -> None:
        self.version = version
        self.pages = pages
        self.chunks: dict[UUID, DocumentChunk] = {}
        self.links: dict[UUID, DocumentChunkPage] = {}
        self.commits = 0

    def execute(self, stmt, _params=None):
        sql = str(stmt)
        if "set_config" in sql:
            return _FakeResult([])
        if "FROM document_versions" in sql:
            return _FakeResult([self.version])
        if "FROM document_pages" in sql:
            return _FakeResult(sorted(self.pages, key=lambda p: p.page_number))
        if "FROM document_chunks" in sql:
            return _FakeResult(
                sorted(self.chunks.values(), key=lambda c: c.chunk_index)
            )
        if "FROM document_chunk_pages" in sql:
            return _FakeResult(list(self.links.values()))
        raise AssertionError(f"Unexpected SQL: {sql}")

    def add(self, obj) -> None:
        if isinstance(obj, DocumentChunk):
            self.chunks[obj.id] = obj
        elif isinstance(obj, DocumentChunkPage):
            self.links[obj.id] = obj

    def delete(self, obj) -> None:
        if isinstance(obj, DocumentChunk):
            self.chunks.pop(obj.id, None)
        elif isinstance(obj, DocumentChunkPage):
            self.links.pop(obj.id, None)

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        self.commits += 1


def test_chunking_service_is_idempotent_across_retries_and_rechunking() -> None:
    hid = uuid4()
    vid = uuid4()
    p1_id = uuid4()
    p2_id = uuid4()

    version = DocumentVersion(
        id=vid,
        hospital_id=hid,
        document_id=uuid4(),
        version_number=1,
        object_key="tenants/a/patients/b/documents/c/v1/x.pdf",
        sha256="b" * 64,
        mime_type="application/pdf",
        size_bytes=512,
        page_count=2,
        processing_status="extracted",
        uploaded_by=uuid4(),
    )
    pages = [
        DocumentPage(
            id=p1_id,
            hospital_id=hid,
            document_version_id=vid,
            page_number=1,
            extracted_text="CLINICAL NOTE:\n" + ("Synthetic observation sentence. " * 12),
            extraction_method="native_text",
            pipeline_version="v1",
            char_count=300,
            replacement_char_count=0,
            ocr_confidence=None,
            quality_score=1,
            quality_warnings=[],
        ),
        DocumentPage(
            id=p2_id,
            hospital_id=hid,
            document_version_id=vid,
            page_number=2,
            extracted_text="FOLLOW UP:\n" + ("Synthetic plan details. " * 12),
            extraction_method="native_text",
            pipeline_version="v1",
            char_count=250,
            replacement_char_count=0,
            ocr_confidence=None,
            quality_score=1,
            quality_warnings=[],
        ),
    ]
    db = _FakeChunkSession(version=version, pages=pages)
    embedder = DeterministicHashEmbeddingAdapter(dimension=32)

    svc_small = DocumentChunkingService(
        db=db,
        chunker=StructureAwareChunker(
            chunker_version="v1", max_chars=200, overlap_chars=20
        ),
        embedding_adapter=embedder,
    )
    first = svc_small.chunk_and_embed_version(hospital_id=hid, document_version_id=vid)
    second = svc_small.chunk_and_embed_version(hospital_id=hid, document_version_id=vid)

    # Retrying preserves stable chunk UUIDs and produces zero duplicate chunks or links
    assert first.chunks_persisted == second.chunks_persisted
    assert first.chunk_ids == second.chunk_ids
    assert first.vectors == second.vectors
    assert len(db.chunks) == first.chunks_persisted
    assert all(
        c.embedding_model_id == "deterministic-hash-v1"
        and c.embedding_dimension == 32
        and c.chunker_version == "v1"
        for c in db.chunks.values()
    )

    # Re-chunking with larger budget cleans up excess trailing chunks and links cleanly
    svc_large = DocumentChunkingService(
        db=db,
        chunker=StructureAwareChunker(
            chunker_version="v2", max_chars=2000, overlap_chars=0
        ),
        embedding_adapter=embedder,
    )
    shrunk = svc_large.chunk_and_embed_version(hospital_id=hid, document_version_id=vid)
    assert shrunk.chunks_persisted == 1
    assert len(db.chunks) == 1
    assert len(db.links) == 2
    only_chunk = next(iter(db.chunks.values()))
    assert only_chunk.chunker_version == "v2"
    assert only_chunk.page_start == 1
    assert only_chunk.page_end == 2


def test_from_settings_preserves_page_boundaries_for_two_page_documents(
    unit_settings: Settings,
) -> None:
    p1_id = uuid4()
    p2_id = uuid4()
    chunker = StructureAwareChunker.from_settings(unit_settings)
    chunks = chunker.chunk_pages(
        [
            PageTextInput(
                document_page_id=p1_id,
                page_number=1,
                extracted_text="Hemoglobin: 13.8 g/dL.",
            ),
            PageTextInput(
                document_page_id=p2_id,
                page_number=2,
                extracted_text="Continue Lisinopril 10 mg daily.",
            ),
        ]
    )
    assert len(chunks) == 2
    assert chunks[0].page_start == 1 and chunks[0].page_end == 1
    assert "Hemoglobin" in chunks[0].text
    assert chunks[1].page_start == 2 and chunks[1].page_end == 2
    assert "Lisinopril" in chunks[1].text
