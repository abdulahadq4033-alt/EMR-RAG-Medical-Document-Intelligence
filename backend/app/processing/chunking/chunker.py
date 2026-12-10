"""Structure-aware clinical document chunker with page-span provenance."""

from dataclasses import dataclass
import hashlib
import re
from typing import Literal, Sequence
from uuid import UUID

from app.core.config import Settings
from app.processing.chunking.metadata_extractor import (
    extract_chunk_contextual_metadata,
    extract_explicit_report_date,
)
from app.rag.context.table_parser import validate_table_row_completeness

_HEADING_MD_RE = re.compile(r"^#{1,4}\s+(.+)$")
_COLON_HEADING_RE = re.compile(r"^[A-Z][A-Za-z0-9 /&()-]{2,55}:$")
_MULTI_COL_SPACE_RE = re.compile(r"\S {2,}\S")


@dataclass(frozen=True)
class PageTextInput:
    """Canonical extracted page text input for chunking."""

    document_page_id: UUID
    page_number: int
    extracted_text: str
    extraction_method: str = "native_text"
    quality_warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChunkPageSpan:
    """Character-offset provenance linking a chunk to one source page."""

    document_page_id: UUID
    page_number: int
    char_offset_start: int
    char_offset_end: int


@dataclass(frozen=True)
class StructuredChunk:
    """Deterministic structure-aware chunk ready for DB persistence and indexing."""

    chunk_index: int
    text: str
    text_sha256: str
    page_start: int
    page_end: int
    char_offset_start: int
    char_offset_end: int
    section_heading: str | None
    chunker_version: str
    page_spans: tuple[ChunkPageSpan, ...]
    metadata: dict[str, object]


@dataclass(frozen=True)
class _Segment:
    kind: Literal["heading", "table", "paragraph"]
    text: str
    document_page_id: UUID
    page_number: int
    page_char_start: int
    page_char_end: int
    global_char_start: int
    global_char_end: int
    extraction_method: str
    quality_warnings: tuple[str, ...]
    heading_title: str | None = None
    table_header: str | None = None
    is_overlap: bool = False


def _is_heading_line(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or "|" in stripped or "\t" in stripped:
        return None
    md_match = _HEADING_MD_RE.match(stripped)
    if md_match:
        return md_match.group(1).strip()[:255]
    if (
        len(stripped) <= 80
        and any(ch.isalpha() for ch in stripped)
        and stripped.upper() == stripped
        and not stripped.endswith(".")
        and not _MULTI_COL_SPACE_RE.search(stripped)
    ):
        return stripped[:255]
    if _COLON_HEADING_RE.match(stripped):
        return stripped.rstrip(":").strip()[:255]
    return None


def _is_table_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if "|" in stripped and stripped.count("|") >= 1:
        return True
    if "\t" in stripped:
        return True
    return bool(_MULTI_COL_SPACE_RE.search(stripped))


def _is_table_separator(line: str) -> bool:
    stripped = line.strip().replace("|", "").replace("-", "").replace(":", "").strip()
    return stripped == ""


def _split_oversized_text(
    text: str,
    *,
    max_chars: int,
    overlap_chars: int,
) -> list[tuple[str, int, int]]:
    """Split oversized paragraph into bounded windows aligned on word/sentence edges."""
    if len(text) <= max_chars:
        return [(text, 0, len(text))]

    windows: list[tuple[str, int, int]] = []
    start = 0
    total = len(text)
    while start < total:
        end = min(total, start + max_chars)
        if end < total:
            # Prefer breaking on newline or sentence boundary, then space
            split_pos = -1
            for sep in ("\n", ". ", "; ", " "):
                candidate = text.rfind(sep, start + max(1, max_chars // 2), end)
                if candidate != -1:
                    split_pos = candidate + (len(sep) if sep != " " else 0)
                    break
            if split_pos > start:
                end = split_pos

        piece = text[start:end].strip()
        if piece:
            rel_start = text.find(piece, start, end)
            if rel_start == -1:
                rel_start = start
            windows.append((piece, rel_start, rel_start + len(piece)))

        if end >= total:
            break
        next_start = max(start + 1, end - overlap_chars)
        if next_start < total and overlap_chars > 0:
            space_align = text.find(" ", next_start, end)
            if space_align != -1 and space_align + 1 < end:
                next_start = space_align + 1
        start = next_start
    return windows


def _split_table_preserving_header(
    table_text: str,
    *,
    max_chars: int,
) -> list[tuple[str, int, int]]:
    """Split large tables on row boundaries while repeating the header row."""
    if len(table_text) <= max_chars:
        return [(table_text, 0, len(table_text))]

    lines = table_text.splitlines()
    if len(lines) <= 1:
        return _split_oversized_text(table_text, max_chars=max_chars, overlap_chars=0)

    header_lines = [lines[0]]
    body_start_idx = 1
    if len(lines) > 2 and _is_table_separator(lines[1]):
        header_lines.append(lines[1])
        body_start_idx = 2
    header_prefix = "\n".join(header_lines)

    # Precompute offsets for each line in table_text
    line_offsets: list[tuple[str, int, int]] = []
    cursor = 0
    for line in lines:
        idx = table_text.find(line, cursor)
        if idx == -1:
            idx = cursor
        line_offsets.append((line, idx, idx + len(line)))
        cursor = idx + len(line) + 1

    pieces: list[tuple[str, int, int]] = []
    current_rows: list[tuple[str, int, int]] = []
    current_len = len(header_prefix)

    for row_line, r_start, r_end in line_offsets[body_start_idx:]:
        candidate_len = current_len + 1 + len(row_line)
        if current_rows and candidate_len > max_chars:
            joined = header_prefix + "\n" + "\n".join(r[0] for r in current_rows)
            pieces.append((joined, current_rows[0][1], current_rows[-1][2]))
            current_rows = [(row_line, r_start, r_end)]
            current_len = len(header_prefix) + 1 + len(row_line)
        else:
            current_rows.append((row_line, r_start, r_end))
            current_len = candidate_len

    if current_rows:
        joined = header_prefix + "\n" + "\n".join(r[0] for r in current_rows)
        pieces.append((joined, current_rows[0][1], current_rows[-1][2]))

    return pieces or [(table_text, 0, len(table_text))]


class StructureAwareChunker:
    """Segments extracted pages into structure-preserving, deterministic chunks."""

    def __init__(
        self,
        *,
        chunker_version: str = "v1",
        max_chars: int = 1200,
        overlap_chars: int = 150,
        preserve_page_boundaries: bool = False,
    ) -> None:
        if max_chars < 1:
            raise ValueError("max_chars must be positive.")
        if overlap_chars < 0 or overlap_chars >= max_chars:
            raise ValueError("overlap_chars must satisfy 0 <= overlap_chars < max_chars.")
        self.chunker_version = chunker_version
        self.max_chars = max_chars
        self.overlap_chars = overlap_chars
        self.preserve_page_boundaries = preserve_page_boundaries

    @classmethod
    def from_settings(cls, settings: Settings) -> "StructureAwareChunker":
        return cls(
            chunker_version=settings.CHUNKER_VERSION,
            max_chars=settings.CHUNK_MAX_CHARS,
            overlap_chars=settings.CHUNK_OVERLAP_CHARS,
            preserve_page_boundaries=settings.CHUNK_PRESERVE_PAGE_BOUNDARIES,
        )

    def _segment_page(
        self, page: PageTextInput, global_offset: int
    ) -> list[_Segment]:
        text = page.extracted_text
        if not text or not text.strip():
            return []

        lines = text.split("\n")
        line_spans: list[tuple[str, int, int]] = []
        cursor = 0
        for line in lines:
            start = cursor
            end = start + len(line)
            line_spans.append((line, start, end))
            cursor = end + 1

        raw_blocks: list[tuple[Literal["heading", "table", "paragraph"], str, int, int, str | None]] = []
        idx = 0
        n = len(line_spans)
        while idx < n:
            line, l_start, l_end = line_spans[idx]
            if not line.strip():
                idx += 1
                continue

            heading_title = _is_heading_line(line)
            if heading_title is not None:
                raw_blocks.append(("heading", line.strip(), l_start, l_end, heading_title))
                idx += 1
                continue

            if _is_table_line(line):
                t_start = l_start
                t_lines = [line.strip()]
                t_end = l_end
                idx += 1
                while idx < n and line_spans[idx][0].strip() and (
                    _is_table_line(line_spans[idx][0])
                    or _is_table_separator(line_spans[idx][0])
                ):
                    t_lines.append(line_spans[idx][0].strip())
                    t_end = line_spans[idx][2]
                    idx += 1
                if len(t_lines) >= 2 or "|" in t_lines[0] or "\t" in t_lines[0]:
                    raw_blocks.append(
                        ("table", "\n".join(t_lines), t_start, t_end, t_lines[0])
                    )
                    continue
                # Single space-aligned line without table context falls through as paragraph
                p_lines = t_lines
                p_start, p_end = t_start, t_end
            else:
                p_lines = [line.strip()]
                p_start, p_end = l_start, l_end
                idx += 1

            while (
                idx < n
                and line_spans[idx][0].strip()
                and _is_heading_line(line_spans[idx][0]) is None
                and not _is_table_line(line_spans[idx][0])
            ):
                p_lines.append(line_spans[idx][0].strip())
                p_end = line_spans[idx][2]
                idx += 1

            raw_blocks.append(("paragraph", "\n".join(p_lines), p_start, p_end, None))

        segments: list[_Segment] = []
        for kind, block_text, b_start, b_end, meta_title in raw_blocks:
            if kind == "table":
                pieces = _split_table_preserving_header(
                    block_text, max_chars=self.max_chars
                )
                for p_text, rel_s, rel_e in pieces:
                    segments.append(
                        _Segment(
                            kind="table",
                            text=p_text,
                            document_page_id=page.document_page_id,
                            page_number=page.page_number,
                            page_char_start=b_start + rel_s,
                            page_char_end=min(b_end, b_start + rel_e),
                            global_char_start=global_offset + b_start + rel_s,
                            global_char_end=global_offset + min(b_end, b_start + rel_e),
                            extraction_method=page.extraction_method,
                            quality_warnings=page.quality_warnings,
                            table_header=meta_title,
                        )
                    )
            elif kind == "paragraph" and len(block_text) > self.max_chars:
                pieces = _split_oversized_text(
                    block_text,
                    max_chars=self.max_chars,
                    overlap_chars=self.overlap_chars,
                )
                for p_text, rel_s, rel_e in pieces:
                    segments.append(
                        _Segment(
                            kind="paragraph",
                            text=p_text,
                            document_page_id=page.document_page_id,
                            page_number=page.page_number,
                            page_char_start=b_start + rel_s,
                            page_char_end=min(b_end, b_start + rel_e),
                            global_char_start=global_offset + b_start + rel_s,
                            global_char_end=global_offset + min(b_end, b_start + rel_e),
                            extraction_method=page.extraction_method,
                            quality_warnings=page.quality_warnings,
                        )
                    )
            else:
                segments.append(
                    _Segment(
                        kind=kind,
                        text=block_text,
                        document_page_id=page.document_page_id,
                        page_number=page.page_number,
                        page_char_start=b_start,
                        page_char_end=b_end,
                        global_char_start=global_offset + b_start,
                        global_char_end=global_offset + b_end,
                        extraction_method=page.extraction_method,
                        quality_warnings=page.quality_warnings,
                        heading_title=meta_title if kind == "heading" else None,
                    )
                )
        return segments

    def _build_chunk(
        self,
        *,
        chunk_index: int,
        segments: list[_Segment],
        section_heading: str | None,
        fallback_report_date: str | None = None,
    ) -> StructuredChunk:
        chunk_text = "\n\n".join(seg.text for seg in segments).strip()
        text_sha256 = hashlib.sha256(chunk_text.encode("utf-8")).hexdigest()

        per_page_bounds: dict[UUID, tuple[int, int, int]] = {}
        methods: list[str] = []
        warnings_acc: list[str] = []
        has_table = False

        for seg in segments:
            if seg.kind == "table":
                has_table = True
            methods.append(seg.extraction_method)
            warnings_acc.extend(seg.quality_warnings)
            existing = per_page_bounds.get(seg.document_page_id)
            if existing is None:
                per_page_bounds[seg.document_page_id] = (
                    seg.page_number,
                    seg.page_char_start,
                    seg.page_char_end,
                )
            else:
                p_num, p_start, p_end = existing
                per_page_bounds[seg.document_page_id] = (
                    p_num,
                    min(p_start, seg.page_char_start),
                    max(p_end, seg.page_char_end),
                )

        page_spans = tuple(
            ChunkPageSpan(
                document_page_id=page_id,
                page_number=p_num,
                char_offset_start=p_start,
                char_offset_end=p_end,
            )
            for page_id, (p_num, p_start, p_end) in sorted(
                per_page_bounds.items(), key=lambda item: item[1][0]
            )
        )

        non_overlap = [seg for seg in segments if not seg.is_overlap] or segments
        global_start = min(seg.global_char_start for seg in non_overlap)
        global_end = max(seg.global_char_end for seg in non_overlap)

        contextual_meta = extract_chunk_contextual_metadata(
            text=chunk_text,
            section_heading=section_heading,
            page_numbers=[s.page_number for s in page_spans],
            fallback_date=fallback_report_date,
        )
        table_check = validate_table_row_completeness(
            chunk_text,
            date_context=contextual_meta.get("report_date")  # type: ignore[arg-type]
            if isinstance(contextual_meta.get("report_date"), str)
            else None,
        )

        return StructuredChunk(
            chunk_index=chunk_index,
            text=chunk_text,
            text_sha256=text_sha256,
            page_start=page_spans[0].page_number,
            page_end=page_spans[-1].page_number,
            char_offset_start=global_start,
            char_offset_end=global_end,
            section_heading=section_heading,
            chunker_version=self.chunker_version,
            page_spans=page_spans,
            metadata={
                "has_table": has_table,
                "table_context_complete": table_check.is_complete,
                "extraction_methods": list(dict.fromkeys(methods)),
                "quality_warnings": list(dict.fromkeys(warnings_acc)),
                **contextual_meta,
            },
        )

    def _build_overlap_segment(self, segments: list[_Segment]) -> _Segment | None:
        if self.overlap_chars <= 0 or not segments:
            return None
        last = segments[-1]
        if last.kind == "table":
            return None
        raw = last.text.strip()
        if not raw:
            return None
        if len(raw) <= self.overlap_chars:
            overlap_text = raw
            delta = 0
        else:
            tail_start = len(raw) - self.overlap_chars
            space_idx = raw.find(" ", tail_start)
            if space_idx != -1 and space_idx + 1 < len(raw):
                tail_start = space_idx + 1
            overlap_text = raw[tail_start:].strip()
            delta = tail_start

        if not overlap_text:
            return None
        return _Segment(
            kind="paragraph",
            text=overlap_text,
            document_page_id=last.document_page_id,
            page_number=last.page_number,
            page_char_start=min(last.page_char_end, last.page_char_start + delta),
            page_char_end=last.page_char_end,
            global_char_start=min(last.global_char_end, last.global_char_start + delta),
            global_char_end=last.global_char_end,
            extraction_method=last.extraction_method,
            quality_warnings=last.quality_warnings,
            is_overlap=True,
        )

    def chunk_pages(self, pages: Sequence[PageTextInput]) -> list[StructuredChunk]:
        """Chunk ordered extracted pages into deterministic structure-aware chunks."""
        ordered_pages = sorted(pages, key=lambda p: p.page_number)
        doc_report_date: str | None = None
        for page in ordered_pages:
            doc_report_date = extract_explicit_report_date(page.extracted_text)
            if doc_report_date:
                break
        all_segments: list[_Segment] = []
        global_offset = 0
        for page in ordered_pages:
            all_segments.extend(self._segment_page(page, global_offset))
            global_offset += len(page.extracted_text) + 1

        if not all_segments:
            return []

        chunks: list[StructuredChunk] = []
        buffer: list[_Segment] = []
        buffer_len = 0
        active_heading: str | None = None
        chunk_heading: str | None = None

        def flush_buffer(*, keep_overlap: bool) -> None:
            nonlocal buffer, buffer_len, chunk_heading
            if not buffer:
                return
            # Avoid flushing a lone heading with no body if more content follows
            chunks.append(
                self._build_chunk(
                    chunk_index=len(chunks),
                    segments=buffer,
                    section_heading=chunk_heading,
                    fallback_report_date=doc_report_date,
                )
            )
            overlap_seg = self._build_overlap_segment(buffer) if keep_overlap else None
            if overlap_seg is not None:
                buffer = [overlap_seg]
                buffer_len = len(overlap_seg.text)
            else:
                buffer = []
                buffer_len = 0
            chunk_heading = active_heading

        for seg in all_segments:
            if (
                self.preserve_page_boundaries
                and buffer
                and buffer[-1].page_number != seg.page_number
            ):
                flush_buffer(keep_overlap=False)

            if seg.kind == "heading":
                if buffer and buffer_len >= max(1, int(self.max_chars * 0.35)):
                    flush_buffer(keep_overlap=False)
                active_heading = seg.heading_title
                if not buffer:
                    chunk_heading = active_heading
            elif chunk_heading is None:
                chunk_heading = active_heading

            sep_len = 2 if buffer else 0
            projected_len = buffer_len + sep_len + len(seg.text)

            if buffer and projected_len > self.max_chars:
                same_section = seg.kind != "heading"
                flush_buffer(keep_overlap=same_section)
                if len(buffer) == 1 and len(buffer[0].text) + 2 + len(seg.text) > self.max_chars:
                    buffer = []
                    buffer_len = 0

            if seg.kind == "heading" and not buffer:
                chunk_heading = seg.heading_title

            sep_len = 2 if buffer else 0
            buffer.append(seg)
            buffer_len += sep_len + len(seg.text)

        flush_buffer(keep_overlap=False)
        return chunks
