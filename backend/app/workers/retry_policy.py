"""Error classification and bounded exponential backoff for background tasks."""

from dataclasses import dataclass
import random

from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.processing.ocr.tesseract_ocr import (
    OcrExecutionError,
    OcrTimeoutError,
    OcrUnavailableError,
)
from app.processing.pdf.extractor import PdfExtractionError
from app.rag.embeddings.adapter import EmbeddingError, EmbeddingUnavailableError
from app.rag.indexing.chroma_store import VectorIndexError, VectorIndexUnavailableError
from app.services.object_storage import ObjectNotFoundError, ObjectStorageError


class TransientProcessingError(RuntimeError):
    """Error indicating a temporary dependency failure eligible for retry."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


class PermanentProcessingError(RuntimeError):
    """Error indicating a non-retryable validation or missing-resource failure."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


@dataclass(frozen=True)
class FailureClassification:
    """Safe classification result stored on failed/retried processing jobs."""

    is_transient: bool
    error_code: str


def classify_processing_error(exc: Exception) -> FailureClassification:
    """Map an exception into a transient/permanent classification and safe error code."""
    if isinstance(exc, TransientProcessingError):
        return FailureClassification(is_transient=True, error_code=exc.error_code)
    if isinstance(exc, PermanentProcessingError):
        return FailureClassification(is_transient=False, error_code=exc.error_code)
    if isinstance(exc, ObjectNotFoundError):
        return FailureClassification(is_transient=False, error_code="OBJECT_NOT_FOUND")
    if isinstance(exc, ObjectStorageError):
        return FailureClassification(
            is_transient=True, error_code="OBJECT_STORAGE_UNAVAILABLE"
        )
    if isinstance(exc, OcrTimeoutError):
        return FailureClassification(is_transient=True, error_code="OCR_TIMEOUT")
    if isinstance(exc, OcrUnavailableError):
        return FailureClassification(
            is_transient=False, error_code="OCR_ENGINE_UNAVAILABLE"
        )
    if isinstance(exc, OcrExecutionError):
        return FailureClassification(
            is_transient=False, error_code="OCR_EXECUTION_FAILED"
        )
    if isinstance(exc, PdfExtractionError):
        return FailureClassification(
            is_transient=False, error_code="PDF_EXTRACTION_FAILED"
        )
    if isinstance(exc, EmbeddingUnavailableError):
        return FailureClassification(
            is_transient=True, error_code="EMBEDDING_MODEL_UNAVAILABLE"
        )
    if isinstance(exc, EmbeddingError):
        return FailureClassification(
            is_transient=False, error_code="EMBEDDING_FAILED"
        )
    if isinstance(exc, VectorIndexUnavailableError):
        return FailureClassification(
            is_transient=True, error_code="VECTOR_INDEX_UNAVAILABLE"
        )
    if isinstance(exc, VectorIndexError):
        return FailureClassification(
            is_transient=False, error_code="VECTOR_INDEX_FAILED"
        )
    if isinstance(exc, (OperationalError, SQLAlchemyError)):
        return FailureClassification(
            is_transient=True, error_code="DATABASE_UNAVAILABLE"
        )
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return FailureClassification(is_transient=True, error_code="DEPENDENCY_TIMEOUT")
    return FailureClassification(is_transient=False, error_code="PROCESSING_FAILED")


def compute_retry_countdown(
    attempt: int,
    *,
    base_seconds: float = 2.0,
    max_seconds: float = 60.0,
    jitter_ratio: float = 0.25,
    rng: random.Random | None = None,
) -> int:
    """Calculate bounded exponential backoff in seconds with non-negative jitter."""
    exponent = max(0, attempt - 1)
    raw = min(max_seconds, base_seconds * (2**exponent))
    generator = rng or random
    jitter = generator.uniform(0.0, raw * max(0.0, jitter_ratio))
    return max(1, int(round(raw + jitter)))
