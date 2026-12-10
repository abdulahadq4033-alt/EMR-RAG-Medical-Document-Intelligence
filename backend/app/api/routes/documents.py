"""Document upload, metadata, version, and processing job endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import (
    AuthenticatedPrincipal,
    require_clinical_read,
    require_document_upload,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.database.connection import get_db
from app.modules.documents.schemas import (
    DocumentChunkResponse,
    DocumentListResponse,
    DocumentPageResponse,
    DocumentResponse,
    DocumentType,
    DocumentUploadResponse,
    DocumentVersionResponse,
    ProcessingJobListResponse,
    ProcessingJobResponse,
)
from app.services.document_service import DocumentService
from app.services.object_storage import MinioObjectStorage, ObjectStorageProtocol

router = APIRouter(tags=["documents"])


def get_object_storage(
    settings: Settings = Depends(get_settings),
) -> ObjectStorageProtocol:
    """Provide the configured private MinIO storage adapter."""
    return MinioObjectStorage(settings)


def get_document_service(
    db: Session = Depends(get_db),
    storage: ObjectStorageProtocol = Depends(get_object_storage),
    settings: Settings = Depends(get_settings),
) -> DocumentService:
    """Provide the document service bound to DB session and object storage."""
    return DocumentService(db=db, storage=storage, settings=settings)


@router.post(
    "/patients/{patient_id}/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_patient_document(
    patient_id: UUID,
    file: UploadFile = File(...),
    document_type: DocumentType = Form(...),
    display_name: str | None = Form(default=None, max_length=255),
    principal: AuthenticatedPrincipal = Depends(require_document_upload),
    settings: Settings = Depends(get_settings),
    service: DocumentService = Depends(get_document_service),
) -> DocumentUploadResponse:
    # Read bounded bytes (+1 sentinel) to reject oversized files without unbounded buffering
    max_bytes = settings.MAX_UPLOAD_SIZE_BYTES
    chunks: list[bytes] = []
    total_read = 0
    while True:
        chunk = await file.read(65536)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > max_bytes:
            raise AppError(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                code="PAYLOAD_TOO_LARGE",
                message=f"File exceeds maximum allowed size of {max_bytes} bytes.",
            )
        chunks.append(chunk)

    return service.upload_patient_pdf(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
        uploaded_by=principal.user_id,
        document_type=document_type,
        display_name=display_name,
        filename=file.filename,
        declared_content_type=file.content_type,
        content=b"".join(chunks),
    )


@router.get(
    "/patients/{patient_id}/documents",
    response_model=DocumentListResponse,
)
def list_patient_documents(
    patient_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> DocumentListResponse:
    items, total = service.list_patient_documents(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
        limit=limit,
        offset=offset,
    )
    return DocumentListResponse(
        items=[DocumentResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/documents/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> DocumentResponse:
    doc = service.get_document(
        hospital_id=principal.hospital_id, document_id=document_id
    )
    return DocumentResponse.model_validate(doc)


@router.get(
    "/documents/{document_id}/versions",
    response_model=list[DocumentVersionResponse],
)
def list_document_versions(
    document_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> list[DocumentVersionResponse]:
    versions = service.list_document_versions(
        hospital_id=principal.hospital_id, document_id=document_id
    )
    return [DocumentVersionResponse.model_validate(v) for v in versions]


@router.get(
    "/processing-jobs/{job_id}",
    response_model=ProcessingJobResponse,
)
def get_processing_job(
    job_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> ProcessingJobResponse:
    job = service.get_processing_job(
        hospital_id=principal.hospital_id, job_id=job_id
    )
    return ProcessingJobResponse.model_validate(job)


@router.get(
    "/document-versions/{version_id}/pages",
    response_model=list[DocumentPageResponse],
)
def list_document_version_pages(
    version_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> list[DocumentPageResponse]:
    pages = service.list_version_pages(
        hospital_id=principal.hospital_id, version_id=version_id
    )
    return [DocumentPageResponse.model_validate(page) for page in pages]


@router.get(
    "/document-versions/{version_id}/pages/{page_number}",
    response_model=DocumentPageResponse,
)
def get_document_version_page(
    version_id: UUID,
    page_number: int,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> DocumentPageResponse:
    page = service.get_version_page(
        hospital_id=principal.hospital_id,
        version_id=version_id,
        page_number=page_number,
    )
    return DocumentPageResponse.model_validate(page)


@router.get(
    "/document-versions/{version_id}/chunks",
    response_model=list[DocumentChunkResponse],
)
def list_document_version_chunks(
    version_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> list[DocumentChunkResponse]:
    chunks = service.list_version_chunks(
        hospital_id=principal.hospital_id, version_id=version_id
    )
    return [DocumentChunkResponse.model_validate(chunk) for chunk in chunks]


@router.get("/documents", response_model=DocumentListResponse)
def list_hospital_documents(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> DocumentListResponse:
    items, total = service.list_hospital_documents(
        hospital_id=principal.hospital_id, limit=limit, offset=offset
    )
    return DocumentListResponse(
        items=[DocumentResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/processing-jobs", response_model=ProcessingJobListResponse)
def list_hospital_processing_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> ProcessingJobListResponse:
    items, total = service.list_processing_jobs(
        hospital_id=principal.hospital_id, limit=limit, offset=offset
    )
    return ProcessingJobListResponse(
        items=[ProcessingJobResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/document-versions/{version_id}/content")
def stream_document_version_content(
    version_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: DocumentService = Depends(get_document_service),
) -> Response:
    """Stream authorized PDF bytes inline for browser preview without exposing object_key."""
    content, _mime_type = service.get_version_pdf_bytes(
        hospital_id=principal.hospital_id, version_id=version_id
    )
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "no-store",
            "Pragma": "no-cache",
        },
    )
