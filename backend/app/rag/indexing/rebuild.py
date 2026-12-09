"""CLI command to rebuild the ChromaDB vector index from PostgreSQL canonical chunks."""

import argparse
import sys
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.database.connection import session_scope
from app.rag.embeddings.adapter import build_embedding_adapter
from app.rag.indexing.chroma_store import build_chroma_index
from app.services.vector_index_service import RebuildIndexResult, VectorIndexService


def run_rebuild_index(
    *,
    settings: Settings | None = None,
    hospital_id: UUID | None = None,
    reset: bool = False,
    batch_size: int = 64,
) -> RebuildIndexResult:
    """Execute a full or tenant-scoped ChromaDB index rebuild from PostgreSQL."""
    cfg = settings or get_settings()
    embedding_adapter = build_embedding_adapter(cfg)
    vector_index = build_chroma_index(cfg)

    if hospital_id is not None:
        with session_scope() as db:
            service = VectorIndexService(
                db=db,
                vector_index=vector_index,
                embedding_adapter=embedding_adapter,
            )
            return service.rebuild_index(
                hospital_id=hospital_id,
                reset=reset,
                batch_size=batch_size,
                commit=False,
            )

    # Cross-tenant full rebuild uses the administrative engine (RLS bypass owner)
    admin_engine = create_engine(cfg.alembic_database_url)
    try:
        with Session(admin_engine) as admin_db:
            service = VectorIndexService(
                db=admin_db,
                vector_index=vector_index,
                embedding_adapter=embedding_adapter,
            )
            return service.rebuild_index(
                hospital_id=None,
                reset=reset,
                batch_size=batch_size,
                commit=True,
            )
    finally:
        admin_engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild ChromaDB vector index from PostgreSQL canonical chunks."
    )
    parser.add_argument(
        "--hospital-id",
        type=UUID,
        default=None,
        help="Optional hospital UUID to scope rebuild to a single tenant.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset/recreate the target ChromaDB collection before re-indexing.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=64,
        help="Number of chunks to embed and upsert per batch.",
    )
    args = parser.parse_args(argv)
    result = run_rebuild_index(
        hospital_id=args.hospital_id,
        reset=args.reset,
        batch_size=args.batch_size,
    )
    print(
        f"Rebuilt collection={result.collection_name} "
        f"versions={result.versions_indexed} chunks={result.chunks_indexed} "
        f"reset={result.reset_performed}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
