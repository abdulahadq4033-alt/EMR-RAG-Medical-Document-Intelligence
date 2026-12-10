"""Celery task entrypoints for asynchronous document ingestion."""

from datetime import datetime, timezone
import logging
import time
from uuid import UUID

from celery import chain, shared_task
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.logging import request_id_ctx
from app.core.metrics import metrics_registry
from app.database.connection import session_scope
from app.models.document import DocumentVersion, ProcessingJob
from app.processing.chunking.chunker import StructureAwareChunker
from app.processing.pdf.extractor import PdfPageExtractor
from app.rag.embeddings.adapter import build_embedding_adapter
from app.rag.indexing.chroma_store import build_chroma_index
from app.services.chunking_service import DocumentChunkingService
from app.services.object_storage import MinioObjectStorage
from app.services.vector_index_service import VectorIndexService
from app.workers.ingestion import DocumentIngestionProcessor
from app.workers.retry_policy import (
    TransientProcessingError,
    classify_processing_error,
    compute_retry_countdown,
)

logger = logging.getLogger(__name__)


def _mark_version_pipeline_failed(
    *,
    hospital_id: UUID,
    document_version_id: UUID,
    error_code: str,
) -> None:
    """Best-effort persistence of downstream chunk/index failures without masking root error."""
    try:
        with session_scope() as db:
            db.execute(
                text("SELECT set_config('app.current_hospital_id', :hid, true)"),
                {"hid": str(hospital_id)},
            )
            version = db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.hospital_id == hospital_id,
                    DocumentVersion.id == document_version_id,
                )
            ).scalar_one_or_none()
            if version is not None:
                version.processing_status = "failed"
            latest_job = db.execute(
                select(ProcessingJob)
                .where(
                    ProcessingJob.hospital_id == hospital_id,
                    ProcessingJob.document_version_id == document_version_id,
                )
                .order_by(ProcessingJob.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if latest_job is not None:
                latest_job.status = "failed"
                latest_job.error_code = error_code
                latest_job.completed_at = datetime.now(timezone.utc)
    except Exception as db_exc:
        logger.warning(
            "Unable to persist downstream processing failure status",
            extra={
                "hospital_id": str(hospital_id),
                "document_version_id": str(document_version_id),
                "error_code": error_code,
                "error_type": db_exc.__class__.__name__,
            },
        )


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

    if outcome.status == "completed" and not outcome.skipped_already_completed:
        try:
            req_id = request_id_ctx.get()
            chunk_sig = chunk_and_embed_document_version.si(
                hospital_id, str(outcome.document_version_id)
            )
            index_sig = index_document_version.si(
                hospital_id, str(outcome.document_version_id)
            )
            if req_id:
                chunk_sig.set(headers={"X-Request-ID": req_id})
                index_sig.set(headers={"X-Request-ID": req_id})
            chain(chunk_sig, index_sig).apply_async()
        except Exception as exc:
            logger.warning(
                "Failed to enqueue downstream chunk/index pipeline",
                extra={
                    "hospital_id": hospital_id,
                    "job_id": str(outcome.job_id),
                    "document_version_id": str(outcome.document_version_id),
                    "error_type": exc.__class__.__name__,
                },
            )

    return {
        "job_id": str(outcome.job_id),
        "document_version_id": str(outcome.document_version_id),
        "status": outcome.status,
        "pages_extracted": outcome.pages_extracted,
        "skipped_already_completed": outcome.skipped_already_completed,
        "error_code": outcome.error_code,
    }


@shared_task(
    bind=True,
    name="app.workers.tasks.chunk_and_embed_document_version",
    max_retries=3,
)
def chunk_and_embed_document_version(
    self,
    hospital_id: str,
    document_version_id: str,
) -> dict[str, object]:
    """Chunk extracted pages and compute separate embeddings idempotently."""
    settings = get_settings()
    chunker = StructureAwareChunker.from_settings(settings)
    embedding_adapter = build_embedding_adapter(settings)
    started = time.perf_counter()

    try:
        with session_scope() as db:
            service = DocumentChunkingService(
                db=db,
                chunker=chunker,
                embedding_adapter=embedding_adapter,
            )
            result = service.chunk_and_embed_version(
                hospital_id=UUID(hospital_id),
                document_version_id=UUID(document_version_id),
                commit=False,
            )
    except Exception as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        classification = classify_processing_error(exc)
        if classification.is_transient and self.request.retries < self.max_retries:
            countdown = compute_retry_countdown(self.request.retries + 1)
            metrics_registry.record_processing_stage(
                stage="chunking_embedding",
                outcome="retry",
                error_code=classification.error_code,
                duration_ms=duration_ms,
            )
            logger.warning(
                "Transient chunking/embedding failure; retry scheduled",
                extra={
                    "hospital_id": hospital_id,
                    "document_version_id": document_version_id,
                    "error_code": classification.error_code,
                    "retry_countdown": countdown,
                    "duration_ms": duration_ms,
                },
            )
            raise self.retry(
                exc=TransientProcessingError(
                    classification.error_code,
                    "Transient chunking/embedding failure; retrying.",
                ),
                countdown=countdown,
            )
        metrics_registry.record_processing_stage(
            stage="chunking_embedding",
            outcome="failed",
            error_code=classification.error_code,
            duration_ms=duration_ms,
        )
        logger.error(
            "Chunking/embedding stage failed",
            extra={
                "hospital_id": hospital_id,
                "document_version_id": document_version_id,
                "error_code": classification.error_code,
                "error_type": exc.__class__.__name__,
                "duration_ms": duration_ms,
            },
        )
        _mark_version_pipeline_failed(
            hospital_id=UUID(hospital_id),
            document_version_id=UUID(document_version_id),
            error_code=classification.error_code,
        )
        raise

    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    metrics_registry.record_processing_stage(
        stage="chunking_embedding", outcome="success", duration_ms=duration_ms
    )
    logger.info(
        "Document chunking and embedding completed",
        extra={
            "hospital_id": hospital_id,
            "document_version_id": str(result.document_version_id),
            "chunks_persisted": result.chunks_persisted,
            "duration_ms": duration_ms,
        },
    )

    return {
        "document_version_id": str(result.document_version_id),
        "chunks_persisted": result.chunks_persisted,
        "chunker_version": result.chunker_version,
        "embedding_model_id": (
            result.embedding_metadata.model_id if result.embedding_metadata else None
        ),
    }


@shared_task(
    bind=True,
    name="app.workers.tasks.index_document_version",
    max_retries=3,
)
def index_document_version(
    self,
    hospital_id: str,
    document_version_id: str,
) -> dict[str, object]:
    """Index canonical PostgreSQL chunks for a document version into ChromaDB."""
    settings = get_settings()
    embedding_adapter = build_embedding_adapter(settings)
    vector_index = build_chroma_index(settings)
    started = time.perf_counter()

    try:
        with session_scope() as db:
            service = VectorIndexService(
                db=db,
                vector_index=vector_index,
                embedding_adapter=embedding_adapter,
            )
            result = service.index_document_version(
                hospital_id=UUID(hospital_id),
                document_version_id=UUID(document_version_id),
                commit=False,
            )
    except Exception as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        classification = classify_processing_error(exc)
        if classification.is_transient and self.request.retries < self.max_retries:
            countdown = compute_retry_countdown(self.request.retries + 1)
            metrics_registry.record_processing_stage(
                stage="vector_indexing",
                outcome="retry",
                error_code=classification.error_code,
                duration_ms=duration_ms,
            )
            logger.warning(
                "Transient vector indexing failure; retry scheduled",
                extra={
                    "hospital_id": hospital_id,
                    "document_version_id": document_version_id,
                    "error_code": classification.error_code,
                    "retry_countdown": countdown,
                    "duration_ms": duration_ms,
                },
            )
            raise self.retry(
                exc=TransientProcessingError(
                    classification.error_code,
                    "Transient vector index failure; retrying.",
                ),
                countdown=countdown,
            )
        metrics_registry.record_processing_stage(
            stage="vector_indexing",
            outcome="failed",
            error_code=classification.error_code,
            duration_ms=duration_ms,
        )
        logger.error(
            "Vector indexing stage failed",
            extra={
                "hospital_id": hospital_id,
                "document_version_id": document_version_id,
                "error_code": classification.error_code,
                "error_type": exc.__class__.__name__,
                "duration_ms": duration_ms,
            },
        )
        _mark_version_pipeline_failed(
            hospital_id=UUID(hospital_id),
            document_version_id=UUID(document_version_id),
            error_code=classification.error_code,
        )
        raise

    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    metrics_registry.record_processing_stage(
        stage="vector_indexing", outcome="success", duration_ms=duration_ms
    )
    logger.info(
        "Vector indexing completed",
        extra={
            "hospital_id": hospital_id,
            "document_version_id": str(result.document_version_id),
            "vectors_upserted": result.vectors_upserted,
            "collection_name": result.collection_name,
            "duration_ms": duration_ms,
        },
    )

    return {
        "document_version_id": str(result.document_version_id),
        "vectors_upserted": result.vectors_upserted,
        "collection_name": result.collection_name,
        "processing_status": result.processing_status,
    }
