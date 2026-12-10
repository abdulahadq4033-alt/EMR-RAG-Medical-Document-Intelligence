"""Idempotent structure-aware chunking, embedding, and PostgreSQL persistence."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.document import (
    DocumentChunk,
    DocumentChunkPage,
    DocumentPage,
    DocumentVersion,
)
from app.processing.chunking.chunker import (
    PageTextInput,
    StructureAwareChunker,
    StructuredChunk,
)
from app.rag.embeddings.adapter import (
    EmbeddingAdapterProtocol,
    EmbeddingMetadata,
)
from app.workers.retry_policy import PermanentProcessingError


@dataclass(frozen=True)
class ChunkPersistenceResult:
    """Summary of persisted canonical chunks and computed embedding vectors."""

    document_version_id: UUID
    chunks_persisted: int
    chunk_ids: tuple[UUID, ...]
    vectors: list[list[float]]
    chunker_version: str
    embedding_metadata: EmbeddingMetadata | None


class DocumentChunkingService:
    """Builds canonical chunks and multi-page provenance without duplicates on retry."""

    def __init__(
        self,
        *,
        db: Session,
        chunker: StructureAwareChunker,
        embedding_adapter: EmbeddingAdapterProtocol | None = None,
    ) -> None:
        self.db = db
        self.chunker = chunker
        self.embedding_adapter = embedding_adapter

    def _upsert_chunk_page_links(
        self,
        *,
        hospital_id: UUID,
        chunk_row: DocumentChunk,
        structured_chunk: StructuredChunk,
        existing_links: list[DocumentChunkPage],
    ) -> None:
        by_page_id = {link.document_page_id: link for link in existing_links}
        target_page_ids = {span.document_page_id for span in structured_chunk.page_spans}

        for link in existing_links:
            if link.document_page_id not in target_page_ids:
                self.db.delete(link)

        for span in structured_chunk.page_spans:
            existing_link = by_page_id.get(span.document_page_id)
            if existing_link is not None:
                existing_link.page_number = span.page_number
                existing_link.char_offset_start = span.char_offset_start
                existing_link.char_offset_end = span.char_offset_end
            else:
                self.db.add(
                    DocumentChunkPage(
                        id=uuid4(),
                        hospital_id=hospital_id,
                        document_chunk_id=chunk_row.id,
                        document_page_id=span.document_page_id,
                        page_number=span.page_number,
                        char_offset_start=span.char_offset_start,
                        char_offset_end=span.char_offset_end,
                    )
                )

    def chunk_and_embed_version(
        self,
        *,
        hospital_id: UUID,
        document_version_id: UUID,
        commit: bool = True,
    ) -> ChunkPersistenceResult:
        self.db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hospital_id)},
        )

        version = self.db.execute(
            select(DocumentVersion).where(
                DocumentVersion.hospital_id == hospital_id,
                DocumentVersion.id == document_version_id,
            )
        ).scalar_one_or_none()
        if version is None:
            raise PermanentProcessingError(
                "DOCUMENT_VERSION_NOT_FOUND",
                "Document version was not found for tenant.",
            )

        pages = list(
            self.db.execute(
                select(DocumentPage)
                .where(
                    DocumentPage.hospital_id == hospital_id,
                    DocumentPage.document_version_id == document_version_id,
                )
                .order_by(DocumentPage.page_number.asc())
            )
            .scalars()
            .all()
        )
        if not pages:
            raise PermanentProcessingError(
                "NO_EXTRACTED_PAGES",
                "Cannot chunk document version before pages are extracted.",
            )

        page_inputs = [
            PageTextInput(
                document_page_id=page.id,
                page_number=page.page_number,
                extracted_text=page.extracted_text,
                extraction_method=page.extraction_method,
                quality_warnings=tuple(page.quality_warnings or ()),
            )
            for page in pages
        ]
        structured_chunks = self.chunker.chunk_pages(page_inputs)

        vectors: list[list[float]] = []
        embedding_meta: EmbeddingMetadata | None = None
        if self.embedding_adapter is not None and structured_chunks:
            embed_result = self.embedding_adapter.embed_texts(
                [chunk.text for chunk in structured_chunks]
            )
            vectors = embed_result.vectors
            embedding_meta = embed_result.metadata
            if len(vectors) != len(structured_chunks):
                raise RuntimeError(
                    "Embedding adapter returned unexpected vector count."
                )

        existing_chunks = list(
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
        existing_by_index = {row.chunk_index: row for row in existing_chunks}

        existing_chunk_ids = [row.id for row in existing_chunks]
        links_by_chunk_id: dict[UUID, list[DocumentChunkPage]] = {}
        if existing_chunk_ids:
            all_links = (
                self.db.execute(
                    select(DocumentChunkPage).where(
                        DocumentChunkPage.hospital_id == hospital_id,
                        DocumentChunkPage.document_chunk_id.in_(existing_chunk_ids),
                    )
                )
                .scalars()
                .all()
            )
            for link in all_links:
                links_by_chunk_id.setdefault(link.document_chunk_id, []).append(link)

        # Delete excess chunks (and their page links first due to ON DELETE RESTRICT)
        max_valid_index = len(structured_chunks) - 1
        for chunk_row in existing_chunks:
            if chunk_row.chunk_index > max_valid_index:
                for link in links_by_chunk_id.get(chunk_row.id, []):
                    self.db.delete(link)
                self.db.flush()
                self.db.delete(chunk_row)

        persisted_ids: list[UUID] = []
        for s_chunk in structured_chunks:
            enriched_meta = {
                **dict(s_chunk.metadata),
                "parent_document_id": str(version.document_id),
                "document_version_id": str(version.id),
            }
            chunk_row = existing_by_index.get(s_chunk.chunk_index)
            if chunk_row is not None:
                chunk_row.text = s_chunk.text
                chunk_row.text_sha256 = s_chunk.text_sha256
                chunk_row.page_start = s_chunk.page_start
                chunk_row.page_end = s_chunk.page_end
                chunk_row.char_offset_start = s_chunk.char_offset_start
                chunk_row.char_offset_end = s_chunk.char_offset_end
                chunk_row.section_heading = s_chunk.section_heading
                chunk_row.chunker_version = s_chunk.chunker_version
                chunk_row.chunk_metadata = enriched_meta
            else:
                chunk_row = DocumentChunk(
                    id=uuid4(),
                    hospital_id=hospital_id,
                    document_version_id=document_version_id,
                    chunk_index=s_chunk.chunk_index,
                    text=s_chunk.text,
                    text_sha256=s_chunk.text_sha256,
                    page_start=s_chunk.page_start,
                    page_end=s_chunk.page_end,
                    char_offset_start=s_chunk.char_offset_start,
                    char_offset_end=s_chunk.char_offset_end,
                    section_heading=s_chunk.section_heading,
                    chunker_version=s_chunk.chunker_version,
                    chunk_metadata=enriched_meta,
                )
                self.db.add(chunk_row)
                self.db.flush()

            if embedding_meta is not None:
                chunk_row.embedding_model_id = embedding_meta.model_id
                chunk_row.embedding_model_revision = embedding_meta.model_revision
                chunk_row.embedding_dimension = embedding_meta.dimension
                chunk_row.embedding_preprocessing_version = (
                    embedding_meta.preprocessing_version
                )

            self._upsert_chunk_page_links(
                hospital_id=hospital_id,
                chunk_row=chunk_row,
                structured_chunk=s_chunk,
                existing_links=links_by_chunk_id.get(chunk_row.id, []),
            )
            persisted_ids.append(chunk_row.id)

        if commit:
            self.db.commit()
        else:
            self.db.flush()

        return ChunkPersistenceResult(
            document_version_id=document_version_id,
            chunks_persisted=len(persisted_ids),
            chunk_ids=tuple(persisted_ids),
            vectors=vectors,
            chunker_version=self.chunker.chunker_version,
            embedding_metadata=embedding_meta,
        )
