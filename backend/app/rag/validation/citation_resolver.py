"""Server-side verification of citations against PostgreSQL chunks, versions, and pages."""

from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.models.document import (
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentVersion,
)
from app.rag.generation.schemas import DraftCitation, DraftStructuredReference
from app.services.retrieval_service import RetrievalBundle


@dataclass(frozen=True)
class VerifiedCitation:
    """Server-verified citation backed by authoritative PostgreSQL records."""

    chunk_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int
    quote: str
    quote_hash: str
    verified: bool = True


@dataclass(frozen=True)
class CitationResolutionReport:
    """Result of resolving and validating model-proposed citations."""

    verified_citations: list[VerifiedCitation]
    rejected_reasons: list[str]
    rejected_count: int


def _normalize_for_match(value: str) -> str:
    return " ".join(value.lower().split())


class ServerCitationResolver:
    """Validates model-proposed citations against PostgreSQL ownership and provenance."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def resolve_and_verify(
        self,
        *,
        hospital_id: UUID,
        patient_id: UUID,
        proposed_citations: Sequence[DraftCitation],
        bundle: RetrievalBundle | None = None,
    ) -> CitationResolutionReport:
        if not proposed_citations:
            return CitationResolutionReport(
                verified_citations=[], rejected_reasons=[], rejected_count=0
            )

        self.db.execute(
            text("SELECT set_config('app.current_hospital_id', :hid, true)"),
            {"hid": str(hospital_id)},
        )

        chunk_ids = list({c.chunk_id for c in proposed_citations})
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
                DocumentChunk.id.in_(chunk_ids),
                Document.hospital_id == hospital_id,
                Document.patient_id == patient_id,
                Document.status == "active",
                DocumentVersion.processing_status.in_(("extracted", "indexed")),
            )
        ).all()

        chunk_map = {
            chunk.id: (chunk, version, document) for chunk, version, document in rows
        }

        version_ids = list({version.id for _chunk, version, _doc in rows})
        valid_pages_by_version: dict[UUID, set[int]] = {}
        page_texts_by_version: dict[UUID, dict[int, str]] = {}
        if version_ids:
            page_rows = self.db.execute(
                select(DocumentPage.document_version_id, DocumentPage.page_number).where(
                    DocumentPage.hospital_id == hospital_id,
                    DocumentPage.document_version_id.in_(version_ids),
                )
            ).all()
            for ver_id, page_num in page_rows:
                valid_pages_by_version.setdefault(ver_id, set()).add(int(page_num))

            multipage_version_ids = list(
                {
                    version.id
                    for chunk, version, _doc in rows
                    if len(
                        {link.page_number for link in chunk.page_links}
                        or set(range(chunk.page_start, chunk.page_end + 1))
                    )
                    > 1
                }
            )
            if multipage_version_ids:
                text_rows = self.db.execute(
                    select(DocumentPage).where(
                        DocumentPage.hospital_id == hospital_id,
                        DocumentPage.document_version_id.in_(multipage_version_ids),
                    )
                ).all()
                for row in text_rows:
                    page_obj = row[0] if isinstance(row, tuple) or hasattr(row, "__getitem__") else row
                    if isinstance(page_obj, DocumentPage):
                        page_texts_by_version.setdefault(
                            page_obj.document_version_id, {}
                        )[int(page_obj.page_number)] = page_obj.extracted_text

        allowed_bundle_ids = (
            {c.chunk_id for c in bundle.evidence_chunks} if bundle is not None else None
        )

        verified: list[VerifiedCitation] = []
        rejected_reasons: list[str] = []
        seen_pairs: set[tuple[UUID, int]] = set()
        rejected_count = 0

        for cite in proposed_citations:
            if allowed_bundle_ids is not None and cite.chunk_id not in allowed_bundle_ids:
                rejected_count += 1
                rejected_reasons.append(
                    f"Citation chunk {cite.chunk_id} was not in the authorized retrieval context."
                )
                continue

            match = chunk_map.get(cite.chunk_id)
            if match is None:
                rejected_count += 1
                rejected_reasons.append(
                    f"Citation chunk {cite.chunk_id} does not exist or is unauthorized for patient."
                )
                continue

            chunk, version, document = match
            if cite.document_id != document.id:
                rejected_count += 1
                rejected_reasons.append(
                    f"Citation document_id {cite.document_id} does not match authoritative document {document.id}."
                )
                continue

            if cite.document_version_id != version.id:
                rejected_count += 1
                rejected_reasons.append(
                    f"Citation document_version_id {cite.document_version_id} does not match authoritative version {version.id}."
                )
                continue

            chunk_pages = {link.page_number for link in chunk.page_links} or set(
                range(chunk.page_start, chunk.page_end + 1)
            )
            if cite.page_number not in chunk_pages:
                rejected_count += 1
                rejected_reasons.append(
                    f"Citation page_number {cite.page_number} is outside chunk page span {sorted(chunk_pages)}."
                )
                continue

            version_pages = valid_pages_by_version.get(version.id)
            if version_pages is not None and cite.page_number not in version_pages:
                rejected_count += 1
                rejected_reasons.append(
                    f"Citation page_number {cite.page_number} does not exist in document_pages for version {version.id}."
                )
                continue

            quote_clean = cite.quote.strip()
            if quote_clean and _normalize_for_match(quote_clean) not in _normalize_for_match(
                chunk.text
            ):
                rejected_count += 1
                rejected_reasons.append(
                    f"Citation quote did not match canonical chunk {chunk.id} text."
                )
                continue

            resolved_page = cite.page_number
            version_page_texts = page_texts_by_version.get(version.id)
            if len(chunk_pages) > 1 and quote_clean and version_page_texts:
                norm_quote = _normalize_for_match(quote_clean)
                matched_pages = [
                    p
                    for p in sorted(chunk_pages)
                    if p in version_page_texts
                    and norm_quote in _normalize_for_match(version_page_texts[p])
                ]
                if matched_pages and resolved_page not in matched_pages:
                    if len(matched_pages) == 1:
                        resolved_page = matched_pages[0]
                    else:
                        rejected_count += 1
                        rejected_reasons.append(
                            f"Citation quote on page {cite.page_number} did not match that page's text."
                        )
                        continue

            pair = (chunk.id, resolved_page)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)

            final_quote = quote_clean if quote_clean else chunk.text[:240].strip()
            quote_hash = hashlib.sha256(final_quote.encode("utf-8")).hexdigest()
            verified.append(
                VerifiedCitation(
                    chunk_id=chunk.id,
                    document_id=document.id,
                    document_version_id=version.id,
                    page_number=resolved_page,
                    quote=final_quote,
                    quote_hash=quote_hash,
                    verified=True,
                )
            )

        return CitationResolutionReport(
            verified_citations=verified,
            rejected_reasons=list(dict.fromkeys(rejected_reasons)),
            rejected_count=rejected_count,
        )

    @staticmethod
    def verify_structured_references(
        *,
        proposed_refs: Sequence[DraftStructuredReference],
        bundle: RetrievalBundle,
    ) -> tuple[list[DraftStructuredReference], int]:
        """Keep only structured record references present in the authorized bundle."""
        allowed = {(r.record_type, r.record_id) for r in bundle.structured_records}
        verified: list[DraftStructuredReference] = []
        seen: set[tuple[str, UUID]] = set()
        rejected = 0
        for ref in proposed_refs:
            key = (ref.record_type, ref.record_id)
            if key not in allowed:
                rejected += 1
                continue
            if key in seen:
                continue
            seen.add(key)
            verified.append(ref)
        return verified, rejected
