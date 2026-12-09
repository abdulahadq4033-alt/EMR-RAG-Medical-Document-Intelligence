"""Unit tests for Task 08 PyMuPDF extraction, OCR fallback, Tesseract checks, and retry policy."""

from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
import random
import subprocess
import warnings
from uuid import uuid4

from PIL import Image, ImageDraw
import pymupdf
import pytest
from sqlalchemy.exc import OperationalError, SAWarning
from sqlalchemy.orm import configure_mappers

from app.core.config import Settings
from app.database.base import Base
import app.models  # noqa: F401
from app.models import DocumentPage, DocumentVersion, ProcessingJob
from app.processing.ocr.tesseract_ocr import (
    OcrEngineProtocol,
    OcrPageResult,
    OcrTimeoutError,
    OcrUnavailableError,
    TesseractAvailability,
    check_tesseract_availability,
)
from app.processing.pdf.extractor import PdfExtractionError, PdfPageExtractor
from app.services.object_storage import ObjectNotFoundError, ObjectStorageError
from app.workers.celery_app import celery_app, create_celery_app
from app.workers.ingestion import DocumentIngestionProcessor
from app.workers.retry_policy import (
    classify_processing_error,
    compute_retry_countdown,
)
import app.workers.tasks  # noqa: F401


def _build_native_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    try:
        for text_body in pages:
            page = doc.new_page()
            if text_body:
                page.insert_text((72, 72), text_body)
        return doc.tobytes()
    finally:
        doc.close()


def _build_mixed_native_and_scanned_pdf() -> bytes:
    doc = pymupdf.open()
    try:
        p1 = doc.new_page()
        p1.insert_text(
            (72, 72),
            "Synthetic Clinical Discharge Summary: Glucose 98 mg/dL, BP 118/76 mmHg.",
        )

        # Page 2 is an image-only scanned page with zero native PDF text layer
        p2 = doc.new_page()
        img = Image.new("RGB", (600, 200), color="white")
        draw = ImageDraw.Draw(img)
        draw.text((20, 40), "Synthetic Scanned Lab: Hemoglobin 13.8 g/dL", fill="black")
        buf = BytesIO()
        img.save(buf, format="PNG")
        p2.insert_image(pymupdf.Rect(50, 50, 450, 180), stream=buf.getvalue())
        return doc.tobytes()
    finally:
        doc.close()


class _StubOcrEngine(OcrEngineProtocol):
    def __init__(
        self,
        *,
        available: bool = True,
        text: str = "Synthetic OCR Extracted Text: Hemoglobin 13.8 g/dL",
        confidence: Decimal | None = Decimal("88.50"),
        warnings_list: tuple[str, ...] = (),
        raise_exc: Exception | None = None,
    ) -> None:
        self.calls: int = 0
        self._available = available
        self._text = text
        self._confidence = confidence
        self._warnings = warnings_list
        self._raise_exc = raise_exc

    def check_availability(self) -> TesseractAvailability:
        return TesseractAvailability(
            available=self._available,
            executable_path="tesseract" if self._available else None,
            version="tesseract 5.4.0" if self._available else None,
            languages=("eng",) if self._available else (),
            required_language="eng",
            has_required_language=self._available,
            reason=None if self._available else "Tesseract binary unavailable.",
        )

    def extract_text_from_png(self, png_bytes: bytes) -> OcrPageResult:
        self.calls += 1
        assert png_bytes.startswith(b"\x89PNG")
        if self._raise_exc is not None:
            raise self._raise_exc
        if not self._available:
            raise OcrUnavailableError("Tesseract executable is unavailable.")
        return OcrPageResult(
            text=self._text,
            confidence=self._confidence,
            warnings=self._warnings,
        )


def test_document_page_model_registered_and_restrict_fks(
    unit_settings: Settings,
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        configure_mappers()

    assert "document_pages" in Base.metadata.tables
    for fk in DocumentPage.__table__.foreign_keys:
        assert fk.ondelete == "RESTRICT"

    celery = create_celery_app(unit_settings)
    assert celery.conf.task_serializer == "json"
    assert celery.conf.timezone == "UTC"
    assert celery.conf.task_acks_late is True
    assert "app.workers.tasks.ingest_document_version" in celery.tasks
    assert "app.workers.tasks.ingest_document_version" in celery_app.tasks


def test_native_pdf_extraction_skips_ocr_and_preserves_provenance(
    unit_settings: Settings,
) -> None:
    pdf_bytes = _build_native_pdf(
        [
            "Synthetic Lab Report Page 1: Potassium 4.1 mmol/L, Sodium 140 mmol/L.",
            "Synthetic Lab Report Page 2: Creatinine 0.9 mg/dL, eGFR > 90.",
        ]
    )
    ocr_stub = _StubOcrEngine()
    extractor = PdfPageExtractor(settings=unit_settings, ocr_engine=ocr_stub)

    pages = extractor.extract_pages(pdf_bytes, expected_page_count=2)
    assert len(pages) == 2
    assert ocr_stub.calls == 0

    assert pages[0].page_number == 1
    assert pages[0].extraction_method == "native_text"
    assert pages[0].pipeline_version == unit_settings.PIPELINE_VERSION
    assert "Potassium 4.1 mmol/L" in pages[0].extracted_text
    assert pages[0].ocr_confidence is None
    assert pages[0].quality_score == Decimal("1.0000")
    assert pages[0].quality_warnings == ()

    assert pages[1].page_number == 2
    assert pages[1].extraction_method == "native_text"
    assert "Creatinine 0.9 mg/dL" in pages[1].extracted_text


def test_mixed_pdf_invokes_ocr_only_on_low_text_page(
    unit_settings: Settings,
) -> None:
    pdf_bytes = _build_mixed_native_and_scanned_pdf()
    ocr_stub = _StubOcrEngine(
        text="OCR Recovered: Hemoglobin 13.8 g/dL",
        confidence=Decimal("54.25"),
        warnings_list=("low_ocr_confidence",),
    )
    extractor = PdfPageExtractor(settings=unit_settings, ocr_engine=ocr_stub)

    pages = extractor.extract_pages(pdf_bytes, expected_page_count=2)
    assert len(pages) == 2
    assert ocr_stub.calls == 1

    assert pages[0].page_number == 1
    assert pages[0].extraction_method == "native_text"

    assert pages[1].page_number == 2
    assert pages[1].extraction_method == "ocr"
    assert pages[1].ocr_confidence == Decimal("54.25")
    assert "Hemoglobin 13.8 g/dL" in pages[1].extracted_text
    assert "ocr_fallback_used" in pages[1].quality_warnings
    assert "low_ocr_confidence" in pages[1].quality_warnings
    assert pages[1].quality_score < Decimal("0.6000")


def test_low_text_page_raises_explicit_error_when_tesseract_unavailable(
    unit_settings: Settings,
) -> None:
    pdf_bytes = _build_native_pdf([""])
    ocr_stub = _StubOcrEngine(available=False)
    extractor = PdfPageExtractor(settings=unit_settings, ocr_engine=ocr_stub)

    with pytest.raises(OcrUnavailableError):
        extractor.extract_pages(pdf_bytes, expected_page_count=1)


def test_corrupt_or_mismatched_page_count_pdf_raises_extraction_error(
    unit_settings: Settings,
) -> None:
    extractor = PdfPageExtractor(settings=unit_settings, ocr_engine=_StubOcrEngine())

    with pytest.raises(PdfExtractionError):
        extractor.extract_pages(b"not-a-pdf")

    pdf_bytes = _build_native_pdf(["Synthetic single page with sufficient clinical text content."])
    with pytest.raises(PdfExtractionError, match="does not match expected"):
        extractor.extract_pages(pdf_bytes, expected_page_count=3)


def test_explicit_tesseract_availability_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Missing binary returns available=False cleanly
    monkeypatch.setattr(
        "app.processing.ocr.tesseract_ocr.resolve_tesseract_executable",
        lambda _cmd=None: None,
    )
    missing = check_tesseract_availability(required_language="eng")
    assert missing.available is False
    assert missing.executable_path is None
    assert missing.has_required_language is False
    assert "not found" in (missing.reason or "").lower()

    # 2. Binary present without required language pack
    monkeypatch.setattr(
        "app.processing.ocr.tesseract_ocr.resolve_tesseract_executable",
        lambda _cmd=None: "/usr/bin/tesseract",
    )

    def _fake_run_missing_lang(args, **_kwargs):
        if "--version" in args:
            return subprocess.CompletedProcess(args, 0, stdout="tesseract 5.4.0\n", stderr="")
        return subprocess.CompletedProcess(
            args, 0, stdout="List of available languages in \"/usr/share/tessdata/\" (1):\nfra\n", stderr=""
        )

    monkeypatch.setattr("app.processing.ocr.tesseract_ocr.subprocess.run", _fake_run_missing_lang)
    no_lang = check_tesseract_availability(required_language="eng")
    assert no_lang.available is False
    assert no_lang.version == "tesseract 5.4.0"
    assert no_lang.languages == ("fra",)
    assert no_lang.has_required_language is False

    # 3. Binary present with required language pack
    def _fake_run_ok(args, **_kwargs):
        if "--version" in args:
            return subprocess.CompletedProcess(args, 0, stdout="tesseract 5.4.0\n", stderr="")
        return subprocess.CompletedProcess(
            args, 0, stdout="List of available languages (2):\neng\nosd\n", stderr=""
        )

    monkeypatch.setattr("app.processing.ocr.tesseract_ocr.subprocess.run", _fake_run_ok)
    ready = check_tesseract_availability(required_language="eng")
    assert ready.available is True
    assert ready.has_required_language is True
    assert ready.languages == ("eng", "osd")


def test_retry_classification_and_bounded_backoff() -> None:
    assert classify_processing_error(ObjectStorageError("down")).is_transient is True
    assert classify_processing_error(OcrTimeoutError("slow")).is_transient is True
    assert classify_processing_error(
        OperationalError("SELECT 1", {}, Exception("conn"))
    ).is_transient is True
    assert classify_processing_error(TimeoutError("timeout")).is_transient is True

    assert classify_processing_error(ObjectNotFoundError("missing")).is_transient is False
    assert classify_processing_error(OcrUnavailableError("no binary")).is_transient is False
    assert classify_processing_error(PdfExtractionError("corrupt")).is_transient is False
    assert classify_processing_error(RuntimeError("unexpected")).error_code == "PROCESSING_FAILED"

    rng = random.Random(42)
    c1 = compute_retry_countdown(1, base_seconds=2.0, max_seconds=60.0, rng=rng)
    c2 = compute_retry_countdown(2, base_seconds=2.0, max_seconds=60.0, rng=rng)
    c10 = compute_retry_countdown(10, base_seconds=2.0, max_seconds=60.0, rng=rng)
    assert 2 <= c1 <= 3
    assert 4 <= c2 <= 5
    assert 60 <= c10 <= 75


class _FakeResult:
    def __init__(self, items):
        self._items = list(items)

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalar_one(self):
        return self._items[0]

    def scalars(self):
        return self

    def all(self):
        return list(self._items)


class _FakeSession:
    """Minimal in-memory SQLAlchemy Session double for unit-testing worker transitions."""

    def __init__(self, job: ProcessingJob, version: DocumentVersion) -> None:
        self.job = job
        self.version = version
        self.pages: dict[int, DocumentPage] = {}
        self.commits = 0
        self.rollbacks = 0

    def execute(self, stmt, params=None):
        sql_text = str(stmt)
        if "set_config" in sql_text:
            return _FakeResult([])
        if "FROM processing_jobs" in sql_text:
            return _FakeResult([self.job])
        if "FROM document_versions" in sql_text:
            return _FakeResult([self.version])
        if "FROM document_pages" in sql_text:
            return _FakeResult(list(self.pages.values()))
        raise AssertionError(f"Unexpected query in unit test: {sql_text}")

    def add(self, obj) -> None:
        if isinstance(obj, DocumentPage):
            self.pages[obj.page_number] = obj

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


class _MemoryStorage:
    def __init__(self, data: bytes | None = None, exc: Exception | None = None) -> None:
        self._data = data or b""
        self._exc = exc

    def build_object_key(self, **_kwargs) -> str:
        return "tenants/a/patients/b/documents/c/v1/file.pdf"

    def put_object(self, **_kwargs) -> None:
        pass

    def get_object(self, *, object_key: str) -> bytes:
        if self._exc is not None:
            raise self._exc
        return self._data

    def delete_object(self, *, object_key: str) -> None:
        pass

    def health_check(self) -> bool:
        return True


def test_processor_idempotency_and_transient_vs_permanent_transitions(
    unit_settings: Settings,
) -> None:
    hid = uuid4()
    vid = uuid4()
    jid = uuid4()
    pdf_bytes = _build_native_pdf(
        ["Synthetic clinical page with enough text to avoid OCR fallback."]
    )

    job = ProcessingJob(
        id=jid,
        hospital_id=hid,
        document_version_id=vid,
        job_type="document_ingestion",
        status="queued",
        attempt_count=0,
        idempotency_key=f"ingest:{vid}:v1",
    )
    version = DocumentVersion(
        id=vid,
        hospital_id=hid,
        document_id=uuid4(),
        version_number=1,
        object_key="tenants/h/patients/p/documents/d/v1/test.pdf",
        sha256="a" * 64,
        mime_type="application/pdf",
        size_bytes=len(pdf_bytes),
        page_count=1,
        processing_status="queued",
        uploaded_by=uuid4(),
    )
    db = _FakeSession(job=job, version=version)
    extractor = PdfPageExtractor(settings=unit_settings, ocr_engine=_StubOcrEngine())

    # 1. Transient MinIO outage schedules retry & preserves queued state
    transient_proc = DocumentIngestionProcessor(
        db=db,
        storage=_MemoryStorage(exc=ObjectStorageError("MinIO down")),
        extractor=extractor,
        max_retries=2,
    )
    retry_outcome = transient_proc.process_job(hospital_id=hid, job_id=jid)
    assert retry_outcome.status == "queued"
    assert retry_outcome.retry_scheduled is True
    assert retry_outcome.retry_countdown is not None
    assert retry_outcome.error_code == "OBJECT_STORAGE_UNAVAILABLE"
    assert job.attempt_count == 1
    assert version.processing_status == "queued"

    # 2. Recovery succeeds, extracts 1 page, and marks completed
    ok_proc = DocumentIngestionProcessor(
        db=db,
        storage=_MemoryStorage(data=pdf_bytes),
        extractor=extractor,
        max_retries=2,
    )
    ok_outcome = ok_proc.process_job(hospital_id=hid, job_id=jid)
    assert ok_outcome.status == "completed"
    assert ok_outcome.pages_extracted == 1
    assert version.processing_status == "extracted"
    assert len(db.pages) == 1

    # 3. Re-running completed job is idempotent (no duplicate page or attempt increment)
    attempts_before = job.attempt_count
    idem_outcome = ok_proc.process_job(hospital_id=hid, job_id=jid)
    assert idem_outcome.skipped_already_completed is True
    assert idem_outcome.pages_extracted == 1
    assert job.attempt_count == attempts_before
    assert len(db.pages) == 1

    # 4. Permanent failure (missing object) transitions straight to failed
    job.status = "queued"
    version.processing_status = "queued"
    perm_proc = DocumentIngestionProcessor(
        db=db,
        storage=_MemoryStorage(exc=ObjectNotFoundError("Gone")),
        extractor=extractor,
        max_retries=2,
    )
    perm_outcome = perm_proc.process_job(hospital_id=hid, job_id=jid)
    assert perm_outcome.status == "failed"
    assert perm_outcome.retry_scheduled is False
    assert perm_outcome.error_code == "OBJECT_NOT_FOUND"
    assert version.processing_status == "failed"
