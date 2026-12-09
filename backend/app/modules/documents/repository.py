"""Tenant-scoped repository for Document, DocumentVersion, and ProcessingJob."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.document import (
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentVersion,
    ProcessingJob,
)


class DocumentRepository:
    """Persistence helpers strictly scoped by hospital_id."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def find_version_by_patient_sha256(
        self, *, hospital_id: UUID, patient_id: UUID, sha256: str
    ) -> DocumentVersion | None:
        return self.db.execute(
            select(DocumentVersion)
            .join(
                Document,
                (Document.hospital_id == DocumentVersion.hospital_id)
                & (Document.id == DocumentVersion.document_id),
            )
            .where(
                Document.hospital_id == hospital_id,
                Document.patient_id == patient_id,
                DocumentVersion.sha256 == sha256,
            )
        ).scalar_one_or_none()

    def get_document(self, *, hospital_id: UUID, document_id: UUID) -> Document | None:
        return self.db.execute(
            select(Document).where(
                Document.hospital_id == hospital_id,
                Document.id == document_id,
            )
        ).scalar_one_or_none()

    def list_for_patient(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Document], int]:
        base = select(Document).where(
            Document.hospital_id == hospital_id,
            Document.patient_id == patient_id,
        )
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(Document.created_at.desc(), Document.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total

    def list_versions(
        self, *, hospital_id: UUID, document_id: UUID
    ) -> list[DocumentVersion]:
        return list(
            self.db.execute(
                select(DocumentVersion)
                .where(
                    DocumentVersion.hospital_id == hospital_id,
                    DocumentVersion.document_id == document_id,
                )
                .order_by(DocumentVersion.version_number.desc())
            )
            .scalars()
            .all()
        )

    def get_processing_job(
        self, *, hospital_id: UUID, job_id: UUID
    ) -> ProcessingJob | None:
        return self.db.execute(
            select(ProcessingJob).where(
                ProcessingJob.hospital_id == hospital_id,
                ProcessingJob.id == job_id,
            )
        ).scalar_one_or_none()

    def get_version(
        self, *, hospital_id: UUID, version_id: UUID
    ) -> DocumentVersion | None:
        return self.db.execute(
            select(DocumentVersion).where(
                DocumentVersion.hospital_id == hospital_id,
                DocumentVersion.id == version_id,
            )
        ).scalar_one_or_none()

    def list_version_pages(
        self, *, hospital_id: UUID, version_id: UUID
    ) -> list[DocumentPage]:
        return list(
            self.db.execute(
                select(DocumentPage)
                .where(
                    DocumentPage.hospital_id == hospital_id,
                    DocumentPage.document_version_id == version_id,
                )
                .order_by(DocumentPage.page_number.asc())
            )
            .scalars()
            .all()
        )

    def get_version_page(
        self, *, hospital_id: UUID, version_id: UUID, page_number: int
    ) -> DocumentPage | None:
        return self.db.execute(
            select(DocumentPage).where(
                DocumentPage.hospital_id == hospital_id,
                DocumentPage.document_version_id == version_id,
                DocumentPage.page_number == page_number,
            )
        ).scalar_one_or_none()

    def list_version_chunks(
        self, *, hospital_id: UUID, version_id: UUID
    ) -> list[DocumentChunk]:
        return list(
            self.db.execute(
                select(DocumentChunk)
                .options(selectinload(DocumentChunk.page_links))
                .where(
                    DocumentChunk.hospital_id == hospital_id,
                    DocumentChunk.document_version_id == version_id,
                )
                .order_by(DocumentChunk.chunk_index.asc())
            )
            .scalars()
            .all()
        )

    def list_for_hospital(
        self,
        *,
        hospital_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Document], int]:
        base = select(Document).where(Document.hospital_id == hospital_id)
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(Document.created_at.desc(), Document.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total

    def list_processing_jobs(
        self,
        *,
        hospital_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[ProcessingJob], int]:
        base = select(ProcessingJob).where(
            ProcessingJob.hospital_id == hospital_id
        )
        total = self.db.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                base.order_by(ProcessingJob.created_at.desc(), ProcessingJob.id)
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return items, total
