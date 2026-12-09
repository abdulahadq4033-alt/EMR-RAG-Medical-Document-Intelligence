"""ChromaDB vector index adapter using stable chunk IDs and restrictive metadata."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Protocol
from uuid import UUID

import chromadb
from chromadb.api import ClientAPI

from app.core.config import Settings

_COLLECTION_SANITIZE_RE = re.compile(r"[^a-zA-Z0-9._-]+")


class VectorIndexError(RuntimeError):
    """Base error for vector index configuration or metadata validation."""


class VectorIndexUnavailableError(VectorIndexError):
    """Raised when ChromaDB cannot be reached or fails during an operation."""


@dataclass(frozen=True)
class VectorRecordInput:
    """Derived vector record keyed by stable PostgreSQL DocumentChunk UUID."""

    chunk_id: UUID
    embedding: list[float]
    hospital_id: UUID
    patient_id: UUID
    document_id: UUID
    document_version_id: UUID
    chunk_index: int
    page_start: int
    page_end: int
    chunker_version: str
    embedding_model_id: str
    embedding_model_revision: str
    embedding_dimension: int


@dataclass(frozen=True)
class VectorCandidate:
    """Candidate chunk returned by vector similarity search before DB revalidation."""

    chunk_id: UUID
    distance: float
    score: float
    metadata: dict[str, object]


class VectorIndexProtocol(Protocol):
    """Interface for derived, rebuildable vector storage."""

    @property
    def collection_name(self) -> str: ...

    def upsert_chunks(self, records: Sequence[VectorRecordInput]) -> int: ...

    def query_patient_chunks(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        query_embedding: Sequence[float],
        top_k: int = 10,
        document_id: UUID | None = None,
    ) -> list[VectorCandidate]: ...

    def delete_by_document_version(
        self, *, hospital_id: UUID, document_version_id: UUID
    ) -> None: ...

    def reset_collection(self) -> None: ...

    def count(self) -> int: ...

    def health_check(self) -> bool: ...


def build_chroma_collection_name(
    *,
    prefix: str,
    embedding_model_id: str,
    embedding_dimension: int,
) -> str:
    """Generate a valid, model-isolated ChromaDB collection name."""
    raw = f"{prefix}_{embedding_model_id}_{embedding_dimension}"
    sanitized = _COLLECTION_SANITIZE_RE.sub("_", raw).strip("._-")
    if len(sanitized) < 3:
        sanitized = f"{sanitized}_idx"
    return sanitized[:128].strip("._-")


class ChromaVectorIndex:
    """ChromaDB vector index storing only embeddings, stable chunk IDs, and metadata."""

    def __init__(
        self,
        *,
        client: ClientAPI,
        collection_name: str,
        expected_dimension: int | None = None,
    ) -> None:
        self._client = client
        self._collection_name = collection_name
        self._expected_dimension = expected_dimension

    @property
    def collection_name(self) -> str:
        return self._collection_name

    def _get_collection(self):
        try:
            return self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as exc:
            raise VectorIndexUnavailableError(
                "ChromaDB collection is unavailable."
            ) from exc

    def _validate_record(self, record: VectorRecordInput) -> dict[str, str | int]:
        if not record.embedding:
            raise VectorIndexError("Cannot upsert empty embedding vector.")
        if (
            self._expected_dimension is not None
            and len(record.embedding) != self._expected_dimension
        ):
            raise VectorIndexError(
                f"Embedding dimension {len(record.embedding)} does not match expected {self._expected_dimension}."
            )
        if not record.chunker_version.strip() or not record.embedding_model_id.strip():
            raise VectorIndexError(
                "chunker_version and embedding_model_id are mandatory vector metadata."
            )
        return {
            "hospital_id": str(record.hospital_id),
            "patient_id": str(record.patient_id),
            "document_id": str(record.document_id),
            "document_version_id": str(record.document_version_id),
            "chunk_index": int(record.chunk_index),
            "page_start": int(record.page_start),
            "page_end": int(record.page_end),
            "chunker_version": record.chunker_version,
            "embedding_model_id": record.embedding_model_id,
            "embedding_model_revision": record.embedding_model_revision,
            "embedding_dimension": int(record.embedding_dimension),
        }

    def upsert_chunks(self, records: Sequence[VectorRecordInput]) -> int:
        if not records:
            return 0

        ids: list[str] = []
        embeddings: list[list[float]] = []
        metadatas: list[dict[str, str | int]] = []
        seen_ids: set[str] = set()

        for record in records:
            sid = str(record.chunk_id)
            if sid in seen_ids:
                raise VectorIndexError(f"Duplicate chunk_id in upsert batch: {sid}")
            seen_ids.add(sid)
            metadatas.append(self._validate_record(record))
            ids.append(sid)
            embeddings.append([float(x) for x in record.embedding])

        collection = self._get_collection()
        try:
            # Canonical chunk text lives strictly in PostgreSQL; omit documents here
            collection.upsert(
                ids=ids,
                embeddings=embeddings,
                metadatas=metadatas,
            )
            return len(ids)
        except VectorIndexError:
            raise
        except Exception as exc:
            raise VectorIndexUnavailableError(
                "Failed to upsert vectors into ChromaDB."
            ) from exc

    def query_patient_chunks(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        query_embedding: Sequence[float],
        top_k: int = 10,
        document_id: UUID | None = None,
    ) -> list[VectorCandidate]:
        if top_k < 1:
            return []
        if (
            self._expected_dimension is not None
            and len(query_embedding) != self._expected_dimension
        ):
            raise VectorIndexError(
                f"Query embedding dimension {len(query_embedding)} does not match expected {self._expected_dimension}."
            )

        collection = self._get_collection()
        try:
            total = collection.count()
            if total == 0:
                return []

            clauses: list[dict[str, str]] = [
                {"hospital_id": str(hospital_id)},
                {"patient_id": str(patient_id)},
            ]
            if document_id is not None:
                clauses.append({"document_id": str(document_id)})

            res = collection.query(
                query_embeddings=[[float(x) for x in query_embedding]],
                n_results=min(top_k, total),
                where={"$and": clauses},
                include=["metadatas", "distances"],
            )
        except Exception as exc:
            raise VectorIndexUnavailableError(
                "Failed to query ChromaDB vector index."
            ) from exc

        raw_ids = (res.get("ids") or [[]])[0]
        raw_distances = (res.get("distances") or [[]])[0]
        raw_metadatas = (res.get("metadatas") or [[]])[0]

        candidates: list[VectorCandidate] = []
        for idx, raw_id in enumerate(raw_ids):
            try:
                chunk_uuid = UUID(str(raw_id))
            except ValueError:
                continue
            distance = float(raw_distances[idx]) if idx < len(raw_distances) else 1.0
            meta = dict(raw_metadatas[idx]) if idx < len(raw_metadatas) and raw_metadatas[idx] else {}
            candidates.append(
                VectorCandidate(
                    chunk_id=chunk_uuid,
                    distance=distance,
                    score=max(0.0, 1.0 - distance),
                    metadata=meta,
                )
            )
        return candidates

    def delete_by_document_version(
        self, *, hospital_id: UUID, document_version_id: UUID
    ) -> None:
        collection = self._get_collection()
        try:
            collection.delete(
                where={
                    "$and": [
                        {"hospital_id": str(hospital_id)},
                        {"document_version_id": str(document_version_id)},
                    ]
                }
            )
        except Exception as exc:
            raise VectorIndexUnavailableError(
                "Failed to delete vectors from ChromaDB."
            ) from exc

    def reset_collection(self) -> None:
        try:
            try:
                self._client.delete_collection(name=self._collection_name)
            except Exception:
                pass
            self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as exc:
            raise VectorIndexUnavailableError(
                "Failed to reset ChromaDB collection."
            ) from exc

    def count(self) -> int:
        collection = self._get_collection()
        try:
            return int(collection.count())
        except Exception as exc:
            raise VectorIndexUnavailableError(
                "Failed to count vectors in ChromaDB."
            ) from exc

    def health_check(self) -> bool:
        try:
            self._client.heartbeat()
            return True
        except Exception:
            return False


def build_chroma_index(settings: Settings) -> ChromaVectorIndex:
    """Create a ChromaVectorIndex configured from Settings."""
    collection_name = build_chroma_collection_name(
        prefix=settings.CHROMA_COLLECTION_PREFIX,
        embedding_model_id=settings.EMBEDDING_MODEL_ID,
        embedding_dimension=settings.EMBEDDING_DIMENSION,
    )
    if settings.CHROMA_MODE == "ephemeral":
        client = chromadb.EphemeralClient()
    elif settings.CHROMA_MODE == "http":
        client = chromadb.HttpClient(
            host=settings.CHROMA_HOST,
            port=settings.CHROMA_PORT,
        )
    else:
        persist_path = Path(settings.CHROMA_PERSIST_DIR)
        persist_path.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(persist_path))

    return ChromaVectorIndex(
        client=client,
        collection_name=collection_name,
        expected_dimension=settings.EMBEDDING_DIMENSION,
    )
