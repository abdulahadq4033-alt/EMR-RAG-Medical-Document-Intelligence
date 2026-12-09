"""Vector indexing, PostgreSQL ownership revalidation, and index rebuild service."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.models.document import Document, DocumentChunk, DocumentVersion
from app.rag.embeddings.adapter import EmbeddingAdapterProtocol
from app.rag.indexing.chroma_store import (
    VectorCandidate,
    VectorIndexProtocol,
    VectorRecordInput,
)
from app.workers.retry_policy import PermanentProcessingError


@dataclass(frozen=True)
class IndexVersionResult:
    """Summary of indexing a single document version into ChromaDB."""

    document_version_id: UUID
    vectors_upserted: int
    collection_name: str
    processing_status: str


@dataclass(frozen=True)
class RebuildIndexResult:
    """Summary of rebuilding the ChromaDB index from PostgreSQL canonical chunks."""

    collection_name: str
    versions_indexed: int
    chunks_indexed: int
    reset_performed: bool


@dataclass(frozen=True)
class ValidatedChunkCandidate:
    """Authoritative canonical chunk revalidated against PostgreSQL ownership."""

    chunk_id: UUID
    hospital_id: UUID
    patient_id: UUID
    document_id: UUID
    document_version_id: UUID
    document_type: str
    display_name: str
    chunk_index: int
    page_start: int
    page_end: int
    section_heading: str | None
    text: str
    text_sha256: str
    chunker_version: str
    embedding_model_id: str | None
    vector_score: float
    distance: float
    page_numbers: tuple[int, ...]
    chunk_metadata: dict[str, object]


class VectorIndexService:
    """Coordinates ChromaDB indexing/rebuild and authoritative DB revalidation."""

    def __init__(
        self,
        *,
        db: Session,
        vector_index: VectorIndexProtocol,
        embedding_adapter: EmbeddingAdapterProtocol,
    ) -> None:
        self.db = db
        self.vector_index = vector_index
        self.embedding_adapter = embedding_adapter

    def _set_tenant_context(self, hospital_id: UUID) -> None:
        self.db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hospital_id)},
        )

    def index_document_version(
        self,
        *,
        hospital_id: UUID,
        document_version_id: UUID,
        commit: bool = True,
    ) -> IndexVersionResult:
        """Embed and upsert canonical chunks for one document version using stable IDs."""
        self._set_tenant_context(hospital_id)

        row = self.db.execute(
            select(DocumentVersion, Document)
            .join(
                Document,
                (Document.hospital_id == DocumentVersion.hospital_id)
                & (Document.id == DocumentVersion.document_id),
            )
            .where(
                DocumentVersion.hospital_id == hospital_id,
                DocumentVersion.id == document_version_id,
            )
        ).first()
        if row is None:
            raise PermanentProcessingError(
                "DOCUMENT_VERSION_NOT_FOUND",
                "Document version was not found for tenant.",
            )

        version, document = row
        chunks = list(
            self.db.execute(
                select(DocumentChunk)
                .where(
                    DocumentChunk.hospital_id == hospital_id,
                    DocumentChunk.document_version_id == document_version_id,
                )
                .order_by(DocumentChunk.chunk_index.asc())
            )
            .scalars()
            .all()
        )
        if not chunks:
            raise PermanentProcessingError(
                "NO_CHUNKS_TO_INDEX",
                "Cannot index document version before canonical chunks exist.",
            )

        embed_result = self.embedding_adapter.embed_texts(
            [chunk.text for chunk in chunks]
        )
        if len(embed_result.vectors) != len(chunks):
            raise RuntimeError("Embedding count mismatch during indexing.")

        meta = embed_result.metadata
        records = [
            VectorRecordInput(
                chunk_id=chunk.id,
                embedding=vector,
                hospital_id=hospital_id,
                patient_id=document.patient_id,
                document_id=document.id,
                document_version_id=version.id,
                chunk_index=chunk.chunk_index,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                chunker_version=chunk.chunker_version,
                embedding_model_id=meta.model_id,
                embedding_model_revision=meta.model_revision,
                embedding_dimension=meta.dimension,
            )
            for chunk, vector in zip(chunks, embed_result.vectors)
        ]

        upserted = self.vector_index.upsert_chunks(records)

        for chunk in chunks:
            chunk.embedding_model_id = meta.model_id
            chunk.embedding_model_revision = meta.model_revision
            chunk.embedding_dimension = meta.dimension
            chunk.embedding_preprocessing_version = meta.preprocessing_version
        version.processing_status = "indexed"

        if commit:
            self.db.commit()
        else:
            self.db.flush()

        return IndexVersionResult(
            document_version_id=version.id,
            vectors_upserted=upserted,
            collection_name=self.vector_index.collection_name,
            processing_status=version.processing_status,
        )

    def revalidate_candidates(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        candidates: Sequence[VectorCandidate],
    ) -> list[ValidatedChunkCandidate]:
        """Revalidate vector candidates against PostgreSQL ownership and fetch canonical text."""
        if not candidates:
            return []

        self._set_tenant_context(hospital_id)
        candidate_ids = [c.chunk_id for c in candidates]
        rows = self.db.execute(
            select(DocumentChunk, DocumentVersion, Document)
            .join(
                DocumentVersion,
                (DocumentVersion.hospital_id == DocumentChunk.hospital_id)
                & (DocumentVersion.id == DocumentChunk.document_version_id),
            )
            .join(
                Document,
                (Document.hospital_id == DocumentVersion.hospital_id)
                & (Document.id == DocumentVersion.document_id),
            )
            .options(selectinload(DocumentChunk.page_links))
            .where(
                DocumentChunk.hospital_id == hospital_id,
                DocumentChunk.id.in_(candidate_ids),
                Document.hospital_id == hospital_id,
                Document.patient_id == patient_id,
                Document.status == "active",
                DocumentVersion.processing_status.in_(("extracted", "indexed")),
            )
        ).all()

        authorized_by_id = {
            chunk.id: (chunk, version, document)
            for chunk, version, document in rows
        }

        validated: list[ValidatedChunkCandidate] = []
        seen: set[UUID] = set()
        for cand in candidates:
            if cand.chunk_id in seen:
                continue
            match = authorized_by_id.get(cand.chunk_id)
            if match is None:
                continue
            seen.add(cand.chunk_id)
            chunk, version, document = match
            page_nums = tuple(
                sorted({link.page_number for link in chunk.page_links})
                or list(range(chunk.page_start, chunk.page_end + 1))
            )
            validated.append(
                ValidatedChunkCandidate(
                    chunk_id=chunk.id,
                    hospital_id=document.hospital_id,
                    patient_id=document.patient_id,
                    document_id=document.id,
                    document_version_id=version.id,
                    document_type=document.document_type,
                    display_name=document.display_name,
                    chunk_index=chunk.chunk_index,
                    page_start=chunk.page_start,
                    page_end=chunk.page_end,
                    section_heading=chunk.section_heading,
                    text=chunk.text,
                    text_sha256=chunk.text_sha256,
                    chunker_version=chunk.chunker_version,
                    embedding_model_id=chunk.embedding_model_id,
                    vector_score=cand.score,
                    distance=cand.distance,
                    page_numbers=page_nums,
                    chunk_metadata=dict(chunk.chunk_metadata or {}),
                )
            )
        return validated

    def query_and_revalidate(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        query_embedding: Sequence[float],
        top_k: int = 10,
        document_id: UUID | None = None,
    ) -> list[ValidatedChunkCandidate]:
        """Search ChromaDB with tenant/patient filters and revalidate every hit in DB."""
        raw_candidates = self.vector_index.query_patient_chunks(
            hospital_id=hospital_id,
            patient_id=patient_id,
            query_embedding=query_embedding,
            top_k=top_k,
            document_id=document_id,
        )
        return self.revalidate_candidates(
            hospital_id=hospital_id,
            patient_id=patient_id,
            candidates=raw_candidates,
        )

    def rebuild_index(
        self,
        *,
        hospital_id: UUID | None = None,
        reset: bool = False,
        batch_size: int = 64,
        commit: bool = True,
    ) -> RebuildIndexResult:
        """Rebuild ChromaDB vectors deterministically from PostgreSQL canonical chunks."""
        if reset:
            self.vector_index.reset_collection()

        if hospital_id is not None:
            self._set_tenant_context(hospital_id)

        stmt = (
            select(DocumentChunk, DocumentVersion, Document)
            .join(
                DocumentVersion,
                (DocumentVersion.hospital_id == DocumentChunk.hospital_id)
                & (DocumentVersion.id == DocumentChunk.document_version_id),
            )
            .join(
                Document,
                (Document.hospital_id == DocumentVersion.hospital_id)
                & (Document.id == DocumentVersion.document_id),
            )
            .where(
                Document.status == "active",
                DocumentVersion.processing_status.in_(("extracted", "indexed")),
            )
            .order_by(
                DocumentChunk.hospital_id.asc(),
                DocumentChunk.document_version_id.asc(),
                DocumentChunk.chunk_index.asc(),
            )
        )
        if hospital_id is not None:
            stmt = stmt.where(DocumentChunk.hospital_id == hospital_id)

        rows = self.db.execute(stmt).all()
        if not rows:
            return RebuildIndexResult(
                collection_name=self.vector_index.collection_name,
                versions_indexed=0,
                chunks_indexed=0,
                reset_performed=reset,
            )

        version_ids: set[UUID] = set()
        total_chunks = 0
        for offset in range(0, len(rows), batch_size):
            batch = rows[offset : offset + batch_size]
            embed_result = self.embedding_adapter.embed_texts(
                [chunk.text for chunk, _ver, _doc in batch]
            )
            meta = embed_result.metadata
            records = [
                VectorRecordInput(
                    chunk_id=chunk.id,
                    embedding=vec,
                    hospital_id=document.hospital_id,
                    patient_id=document.patient_id,
                    document_id=document.id,
                    document_version_id=version.id,
                    chunk_index=chunk.chunk_index,
                    page_start=chunk.page_start,
                    page_end=chunk.page_end,
                    chunker_version=chunk.chunker_version,
                    embedding_model_id=meta.model_id,
                    embedding_model_revision=meta.model_revision,
                    embedding_dimension=meta.dimension,
                )
                for (chunk, version, document), vec in zip(batch, embed_result.vectors)
            ]
            total_chunks += self.vector_index.upsert_chunks(records)
            for chunk, version, _doc in batch:
                chunk.embedding_model_id = meta.model_id
                chunk.embedding_model_revision = meta.model_revision
                chunk.embedding_dimension = meta.dimension
                chunk.embedding_preprocessing_version = meta.preprocessing_version
                version.processing_status = "indexed"
                version_ids.add(version.id)

        if commit:
            self.db.commit()
        else:
            self.db.flush()

        return RebuildIndexResult(
            collection_name=self.vector_index.collection_name,
            versions_indexed=len(version_ids),
            chunks_indexed=total_chunks,
            reset_performed=reset,
        )
