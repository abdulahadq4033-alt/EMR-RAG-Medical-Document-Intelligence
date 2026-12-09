"""Celery task entrypoints for asynchronous document ingestion."""

from uuid import UUID

from celery import shared_task

from app.core.config import get_settings
from app.database.connection import session_scope
from app.processing.pdf.extractor import PdfPageExtractor
from app.services.object_storage import MinioObjectStorage
from app.workers.ingestion import DocumentIngestionProcessor
from app.workers.retry_policy import TransientProcessingError


@shared_task(
    bind=True,
    name="app.workers.tasks.ingest_document_version",
    max_retries=3,
)
def ingest_document_version(
    self,
    hospital_id: str,
    job_id: str,
) -> dict[str, object]:
    """Process a queued document ingestion job with bounded transient retries."""
    settings = get_settings()
    storage = MinioObjectStorage(settings)
    extractor = PdfPageExtractor(settings=settings)

    with session_scope() as db:
        processor = DocumentIngestionProcessor(
            db=db,
            storage=storage,
            extractor=extractor,
            max_retries=self.max_retries,
        )
        outcome = processor.process_job(
            hospital_id=UUID(hospital_id),
            job_id=UUID(job_id),
        )

    if outcome.retry_scheduled and outcome.retry_countdown is not None:
        raise self.retry(
            exc=TransientProcessingError(
                outcome.error_code or "TRANSIENT_ERROR",
                "Transient processing failure; retrying.",
            ),
            countdown=outcome.retry_countdown,
        )

    return {
        "job_id": str(outcome.job_id),
        "document_version_id": str(outcome.document_version_id),
        "status": outcome.status,
        "pages_extracted": outcome.pages_extracted,
        "skipped_already_completed": outcome.skipped_already_completed,
        "error_code": outcome.error_code,
    }
