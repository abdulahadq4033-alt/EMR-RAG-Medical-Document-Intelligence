"""Celery task entrypoints for asynchronous document ingestion."""

import logging
from uuid import UUID

from celery import chain, shared_task

from app.core.config import get_settings
from app.database.connection import session_scope
from app.processing.chunking.chunker import StructureAwareChunker
from app.processing.pdf.extractor import PdfPageExtractor
from app.rag.embeddings.adapter import build_embedding_adapter
from app.rag.indexing.chroma_store import build_chroma_index
from app.services.chunking_service import DocumentChunkingService
from app.services.object_storage import MinioObjectStorage
from app.services.vector_index_service import VectorIndexService
from app.workers.ingestion import DocumentIngestionProcessor
from app.workers.retry_policy import TransientProcessingError, classify_processing_error, compute_retry_countdown

logger = logging.getLogger(__name__)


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
            chain(
                chunk_and_embed_document_version.si(
                    hospital_id, str(outcome.document_version_id)
                ),
                index_document_version.si(
                    hospital_id, str(outcome.document_version_id)
                ),
            ).apply_async()
        except Exception as exc:
            logger.warning(
                "Failed to enqueue downstream chunk/index pipeline",
                extra={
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
        classification = classify_processing_error(exc)
        if classification.is_transient and self.request.retries < self.max_retries:
            countdown = compute_retry_countdown(self.request.retries + 1)
            raise self.retry(
                exc=TransientProcessingError(
                    classification.error_code,
                    "Transient vector index failure; retrying.",
                ),
                countdown=countdown,
            )
        raise

    return {
        "document_version_id": str(result.document_version_id),
        "vectors_upserted": result.vectors_upserted,
        "collection_name": result.collection_name,
        "processing_status": result.processing_status,
    }
