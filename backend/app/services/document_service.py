"""Document upload, validation, object storage, and metadata orchestration."""

from collections.abc import Callable
import logging
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.logging import request_id_ctx
from app.guardrails.document.validator import validate_pdf_upload
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentVersion,
    ProcessingJob,
)
from app.modules.documents.repository import DocumentRepository
from app.modules.documents.schemas import DocumentType, DocumentUploadResponse
from app.modules.patients.repository import PatientRepository
from app.services.object_storage import (
    ObjectNotFoundError,
    ObjectStorageError,
    ObjectStorageProtocol,
)

logger = logging.getLogger(__name__)


def _default_enqueue_ingestion(hospital_id: UUID, job_id: UUID) -> None:
    from app.workers.celery_app import celery_app

    req_id = request_id_ctx.get()
    send_kwargs: dict[str, object] = {
        "args": (str(hospital_id), str(job_id)),
        "retry": False,
    }
    if req_id:
        send_kwargs["headers"] = {"X-Request-ID": req_id}
    celery_app.send_task(
        "app.workers.tasks.ingest_document_version",
        **send_kwargs,
    )


class DocumentService:
    """Coordinates authorized PDF upload, private object write, and DB provenance."""

    def __init__(
        self,
        *,
        db: Session,
        storage: ObjectStorageProtocol,
        settings: Settings,
        task_dispatcher: Callable[[UUID, UUID], None] | None = None,
    ) -> None:
        self.db = db
        self.storage = storage
        self.settings = settings
        self.task_dispatcher = task_dispatcher or _default_enqueue_ingestion
        self.patients = PatientRepository(db)
        self.documents = DocumentRepository(db)

    def _require_patient(self, *, hospital_id: UUID, patient_id: UUID) -> None:
        if (
            self.patients.get_by_id(hospital_id=hospital_id, patient_id=patient_id)
            is None
        ):
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Patient record was not found.",
            )

    def upload_patient_pdf(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        uploaded_by: UUID,
        document_type: DocumentType,
        display_name: str | None,
        filename: str | None,
        declared_content_type: str | None,
        content: bytes,
    ) -> DocumentUploadResponse:
        self._require_patient(hospital_id=hospital_id, patient_id=patient_id)

        validated = validate_pdf_upload(
            content=content,
            filename=filename,
            declared_content_type=declared_content_type,
            display_name=display_name,
            max_size_bytes=self.settings.MAX_UPLOAD_SIZE_BYTES,
            max_pdf_pages=self.settings.MAX_PDF_PAGES,
        )

        duplicate = self.documents.find_version_by_patient_sha256(
            hospital_id=hospital_id,
            patient_id=patient_id,
            sha256=validated.sha256,
        )
        if duplicate is not None:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="DUPLICATE_DOCUMENT",
                message="An identical document already exists for this patient.",
            )

        document_id = uuid4()
        version_id = uuid4()
        job_id = uuid4()
        object_key = self.storage.build_object_key(
            hospital_id=hospital_id,
            patient_id=patient_id,
            document_id=document_id,
            version_number=1,
        )

        try:
            self.storage.put_object(
                object_key=object_key,
                data=content,
                content_type=validated.mime_type,
            )
        except ObjectStorageError as exc:
            raise AppError(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="DEPENDENCY_UNAVAILABLE",
                message="Document object storage is currently unavailable.",
            ) from exc

        doc = Document(
            id=document_id,
            hospital_id=hospital_id,
            patient_id=patient_id,
            document_type=document_type,
            display_name=validated.display_name,
            created_by=uploaded_by,
        )
        version = DocumentVersion(
            id=version_id,
            hospital_id=hospital_id,
            document_id=document_id,
            version_number=1,
            object_key=object_key,
            sha256=validated.sha256,
            mime_type=validated.mime_type,
            size_bytes=validated.size_bytes,
            page_count=validated.page_count,
            processing_status="queued",
            uploaded_by=uploaded_by,
        )
        job = ProcessingJob(
            id=job_id,
            hospital_id=hospital_id,
            document_version_id=version_id,
            job_type="document_ingestion",
            status="queued",
            attempt_count=0,
            idempotency_key=f"ingest:{version_id}:v1",
        )

        try:
            self.db.add(doc)
            self.db.flush()
            self.db.add(version)
            self.db.flush()
            self.db.add(job)
            self.db.flush()
            self.db.commit()
        except Exception:
            self.db.rollback()
            self.storage.delete_object(object_key=object_key)
            raise

        try:
            self.task_dispatcher(hospital_id, job_id)
        except Exception as exc:
            # ProcessingJob stays durably queued in PostgreSQL even if broker publish fails
            logger.warning(
                "Failed to enqueue document ingestion task; job remains queued",
                extra={
                    "job_id": str(job_id),
                    "document_version_id": str(version_id),
                    "error_type": exc.__class__.__name__,
                },
            )

        return DocumentUploadResponse(
            document_id=document_id,
            document_version_id=version_id,
            processing_job_id=job_id,
            status="queued",
        )

    def list_patient_documents(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Document], int]:
        self._require_patient(hospital_id=hospital_id, patient_id=patient_id)
        return self.documents.list_for_patient(
            hospital_id=hospital_id,
            patient_id=patient_id,
            limit=limit,
            offset=offset,
        )

    def get_document(self, *, hospital_id: UUID, document_id: UUID) -> Document:
        doc = self.documents.get_document(
            hospital_id=hospital_id, document_id=document_id
        )
        if doc is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Document was not found.",
            )
        return doc

    def list_document_versions(
        self, *, hospital_id: UUID, document_id: UUID
    ) -> list[DocumentVersion]:
        self.get_document(hospital_id=hospital_id, document_id=document_id)
        return self.documents.list_versions(
            hospital_id=hospital_id, document_id=document_id
        )

    def get_processing_job(
        self, *, hospital_id: UUID, job_id: UUID
    ) -> ProcessingJob:
        job = self.documents.get_processing_job(
            hospital_id=hospital_id, job_id=job_id
        )
        if job is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Processing job was not found.",
            )
        return job

    def list_version_pages(
        self, *, hospital_id: UUID, version_id: UUID
    ) -> list[DocumentPage]:
        version = self.documents.get_version(
            hospital_id=hospital_id, version_id=version_id
        )
        if version is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Document version was not found.",
            )
        return self.documents.list_version_pages(
            hospital_id=hospital_id, version_id=version_id
        )

    def get_version_page(
        self, *, hospital_id: UUID, version_id: UUID, page_number: int
    ) -> DocumentPage:
        page = self.documents.get_version_page(
            hospital_id=hospital_id,
            version_id=version_id,
            page_number=page_number,
        )
        if page is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Document page was not found.",
            )
        return page

    def list_version_chunks(
        self, *, hospital_id: UUID, version_id: UUID
    ) -> list[DocumentChunk]:
        version = self.documents.get_version(
            hospital_id=hospital_id, version_id=version_id
        )
        if version is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Document version was not found.",
            )
        return self.documents.list_version_chunks(
            hospital_id=hospital_id, version_id=version_id
        )

    def list_hospital_documents(
        self, *, hospital_id: UUID, limit: int = 20, offset: int = 0
    ) -> tuple[list[Document], int]:
        return self.documents.list_for_hospital(
            hospital_id=hospital_id, limit=limit, offset=offset
        )

    def list_processing_jobs(
        self, *, hospital_id: UUID, limit: int = 20, offset: int = 0
    ) -> tuple[list[ProcessingJob], int]:
        return self.documents.list_processing_jobs(
            hospital_id=hospital_id, limit=limit, offset=offset
        )

    def get_version_pdf_bytes(
        self, *, hospital_id: UUID, version_id: UUID
    ) -> tuple[bytes, str]:
        version = self.documents.get_version(
            hospital_id=hospital_id, version_id=version_id
        )
        if version is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Document version was not found.",
            )
        try:
            content = self.storage.get_object(object_key=version.object_key)
        except ObjectNotFoundError as exc:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Document PDF content was not found in storage.",
            ) from exc
        except ObjectStorageError as exc:
            raise AppError(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code="DEPENDENCY_UNAVAILABLE",
                message="Document object storage is currently unavailable.",
            ) from exc
        return content, version.mime_type
