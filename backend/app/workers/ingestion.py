"""Idempotent document version page extraction and OCR orchestration."""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import time
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.logging import job_id_ctx
from app.core.metrics import metrics_registry
from app.models.document import DocumentPage, DocumentVersion, ProcessingJob
from app.processing.pdf.extractor import ExtractedPage, PdfPageExtractor
from app.services.object_storage import ObjectStorageProtocol
from app.workers.retry_policy import (
    PermanentProcessingError,
    classify_processing_error,
    compute_retry_countdown,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProcessingOutcome:
    """Result summary returned by DocumentIngestionProcessor."""

    job_id: UUID
    document_version_id: UUID
    status: str
    pages_extracted: int
    skipped_already_completed: bool = False
    retry_scheduled: bool = False
    retry_countdown: int | None = None
    error_code: str | None = None


def _set_tenant_context(db: Session, hospital_id: UUID) -> None:
    db.execute(
        text("SELECT set_config('app.current_hospital_id', :hid, true)"),
        {"hid": str(hospital_id)},
    )


class DocumentIngestionProcessor:
    """Executes idempotent PDF text extraction and OCR fallback for a processing job."""

    def __init__(
        self,
        *,
        db: Session,
        storage: ObjectStorageProtocol,
        extractor: PdfPageExtractor,
        max_retries: int = 3,
    ) -> None:
        self.db = db
        self.storage = storage
        self.extractor = extractor
        self.max_retries = max_retries

    def _upsert_pages(
        self,
        *,
        hospital_id: UUID,
        document_version_id: UUID,
        extracted_pages: list[ExtractedPage],
        extracted_at: datetime,
    ) -> None:
        existing_rows = {
            row.page_number: row
            for row in self.db.execute(
                select(DocumentPage).where(
                    DocumentPage.hospital_id == hospital_id,
                    DocumentPage.document_version_id == document_version_id,
                )
            )
            .scalars()
            .all()
        }

        for page in extracted_pages:
            existing = existing_rows.get(page.page_number)
            if existing is not None:
                existing.extracted_text = page.extracted_text
                existing.extraction_method = page.extraction_method
                existing.pipeline_version = page.pipeline_version
                existing.char_count = page.char_count
                existing.replacement_char_count = page.replacement_char_count
                existing.ocr_confidence = page.ocr_confidence
                existing.quality_score = page.quality_score
                existing.quality_warnings = list(page.quality_warnings)
                existing.extracted_at = extracted_at
            else:
                self.db.add(
                    DocumentPage(
                        hospital_id=hospital_id,
                        document_version_id=document_version_id,
                        page_number=page.page_number,
                        extracted_text=page.extracted_text,
                        extraction_method=page.extraction_method,
                        pipeline_version=page.pipeline_version,
                        char_count=page.char_count,
                        replacement_char_count=page.replacement_char_count,
                        ocr_confidence=page.ocr_confidence,
                        quality_score=page.quality_score,
                        quality_warnings=list(page.quality_warnings),
                        extracted_at=extracted_at,
                    )
                )

    def process_job(self, *, hospital_id: UUID, job_id: UUID) -> ProcessingOutcome:
        started = time.perf_counter()
        job_token = job_id_ctx.set(str(job_id))
        try:
            return self._process_job_inner(
                hospital_id=hospital_id, job_id=job_id, started=started
            )
        finally:
            job_id_ctx.reset(job_token)

    def _process_job_inner(
        self, *, hospital_id: UUID, job_id: UUID, started: float
    ) -> ProcessingOutcome:
        _set_tenant_context(self.db, hospital_id)

        job = self.db.execute(
            select(ProcessingJob).where(
                ProcessingJob.hospital_id == hospital_id,
                ProcessingJob.id == job_id,
            )
        ).scalar_one_or_none()
        if job is None:
            raise PermanentProcessingError(
                "PROCESSING_JOB_NOT_FOUND",
                "Processing job was not found for tenant.",
            )

        version = self.db.execute(
            select(DocumentVersion).where(
                DocumentVersion.hospital_id == hospital_id,
                DocumentVersion.id == job.document_version_id,
            )
        ).scalar_one_or_none()
        if version is None:
            raise PermanentProcessingError(
                "DOCUMENT_VERSION_NOT_FOUND",
                "Document version was not found for tenant.",
            )

        if job.status == "cancelled" or version.processing_status == "cancelled":
            return ProcessingOutcome(
                job_id=job.id,
                document_version_id=version.id,
                status="cancelled",
                pages_extracted=0,
                skipped_already_completed=True,
            )

        if job.status == "completed" and version.processing_status in (
            "extracted",
            "indexed",
        ):
            existing_count = len(
                self.db.execute(
                    select(DocumentPage.id).where(
                        DocumentPage.hospital_id == hospital_id,
                        DocumentPage.document_version_id == version.id,
                    )
                ).all()
            )
            return ProcessingOutcome(
                job_id=job.id,
                document_version_id=version.id,
                status="completed",
                pages_extracted=existing_count,
                skipped_already_completed=True,
            )

        now = datetime.now(timezone.utc)
        job.status = "running"
        job.attempt_count = job.attempt_count + 1
        if job.started_at is None:
            job.started_at = now
        job.error_code = None
        version.processing_status = "processing"
        self.db.commit()
        logger.info(
            "Document extraction started",
            extra={
                "hospital_id": str(hospital_id),
                "job_id": str(job.id),
                "document_version_id": str(version.id),
                "attempt_count": job.attempt_count,
            },
        )

        try:
            pdf_bytes = self.storage.get_object(object_key=version.object_key)
            extracted_pages = self.extractor.extract_pages(
                pdf_bytes,
                expected_page_count=version.page_count,
            )

            _set_tenant_context(self.db, hospital_id)
            completed_at = datetime.now(timezone.utc)
            self._upsert_pages(
                hospital_id=hospital_id,
                document_version_id=version.id,
                extracted_pages=extracted_pages,
                extracted_at=completed_at,
            )
            version.processing_status = "extracted"
            job.status = "completed"
            job.error_code = None
            job.completed_at = completed_at
            self.db.commit()

            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            metrics_registry.record_processing_stage(
                stage="extraction", outcome="success", duration_ms=duration_ms
            )
            logger.info(
                "Document extraction completed",
                extra={
                    "hospital_id": str(hospital_id),
                    "job_id": str(job.id),
                    "document_version_id": str(version.id),
                    "pages_extracted": len(extracted_pages),
                    "duration_ms": duration_ms,
                },
            )
            return ProcessingOutcome(
                job_id=job.id,
                document_version_id=version.id,
                status="completed",
                pages_extracted=len(extracted_pages),
            )
        except Exception as exc:
            self.db.rollback()
            classification = classify_processing_error(exc)
            _set_tenant_context(self.db, hospital_id)

            refreshed_job = self.db.execute(
                select(ProcessingJob).where(
                    ProcessingJob.hospital_id == hospital_id,
                    ProcessingJob.id == job_id,
                )
            ).scalar_one()
            refreshed_version = self.db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.hospital_id == hospital_id,
                    DocumentVersion.id == refreshed_job.document_version_id,
                )
            ).scalar_one()

            can_retry = (
                classification.is_transient
                and refreshed_job.attempt_count <= self.max_retries
            )
            if can_retry:
                countdown = compute_retry_countdown(refreshed_job.attempt_count)
                refreshed_job.status = "queued"
                refreshed_job.error_code = classification.error_code
                refreshed_version.processing_status = "queued"
                self.db.commit()
                duration_ms = round((time.perf_counter() - started) * 1000, 2)
                metrics_registry.record_processing_stage(
                    stage="extraction",
                    outcome="retry",
                    error_code=classification.error_code,
                    duration_ms=duration_ms,
                )
                logger.warning(
                    "Transient document extraction failure; retry scheduled",
                    extra={
                        "hospital_id": str(hospital_id),
                        "job_id": str(refreshed_job.id),
                        "document_version_id": str(refreshed_version.id),
                        "error_code": classification.error_code,
                        "attempt_count": refreshed_job.attempt_count,
                        "retry_countdown": countdown,
                        "duration_ms": duration_ms,
                    },
                )
                return ProcessingOutcome(
                    job_id=refreshed_job.id,
                    document_version_id=refreshed_version.id,
                    status="queued",
                    pages_extracted=0,
                    retry_scheduled=True,
                    retry_countdown=countdown,
                    error_code=classification.error_code,
                )

            refreshed_job.status = "failed"
            refreshed_job.error_code = classification.error_code
            refreshed_job.completed_at = datetime.now(timezone.utc)
            refreshed_version.processing_status = "failed"
            self.db.commit()
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            metrics_registry.record_processing_stage(
                stage="extraction",
                outcome="failed",
                error_code=classification.error_code,
                duration_ms=duration_ms,
            )
            logger.error(
                "Document extraction failed permanently",
                extra={
                    "hospital_id": str(hospital_id),
                    "job_id": str(refreshed_job.id),
                    "document_version_id": str(refreshed_version.id),
                    "error_code": classification.error_code,
                    "attempt_count": refreshed_job.attempt_count,
                    "duration_ms": duration_ms,
                },
            )
            return ProcessingOutcome(
                job_id=refreshed_job.id,
                document_version_id=refreshed_version.id,
                status="failed",
                pages_extracted=0,
                retry_scheduled=False,
                error_code=classification.error_code,
            )
