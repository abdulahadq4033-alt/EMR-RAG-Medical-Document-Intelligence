"""Table-aware clinical parsing and label/unit completeness validation."""

from dataclasses import dataclass
import re

_PIPE_OR_TAB_RE = re.compile(r"\||\t")
_MULTI_SPACE_SPLIT_RE = re.compile(r"\s{2,}")
_NUMERIC_VALUE_RE = re.compile(r"^[<>]=?\s*\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?$|\d+(?:\.\d+)?")
_INLINE_UNIT_RE = re.compile(
    r"\b(mg/dl|g/dl|mmol/l|miu/l|u/l|iu/l|ng/ml|ng/dl|pg/ml|ml/min|mmhg|mg|mcg|ug|ml|bpm)\b|%",
    re.IGNORECASE,
)
_SEPARATOR_CELL_RE = re.compile(r"^[\s|:\-]+$")


@dataclass(frozen=True)
class ParsedTableRow:
    """Structured clinical table row preserving test name, value, unit, and context."""

    headers: tuple[str, ...]
    test_name: str
    value: str
    unit: str
    reference_range: str | None
    date_context: str | None


@dataclass(frozen=True)
class TableCompletenessResult:
    """Result of checking whether numeric table rows retain labels and units."""

    has_table: bool
    is_complete: bool
    rows: tuple[ParsedTableRow, ...]
    missing_reasons: tuple[str, ...]


def _split_row_cells(line: str) -> list[str]:
    stripped = line.strip()
    if "|" in stripped:
        return [c.strip() for c in stripped.strip("|").split("|")]
    if "\t" in stripped:
        return [c.strip() for c in stripped.split("\t")]
    return [c.strip() for c in _MULTI_SPACE_SPLIT_RE.split(stripped)]


def _is_table_candidate_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if "|" in stripped or "\t" in stripped:
        return True
    return len(_MULTI_SPACE_SPLIT_RE.split(stripped)) >= 2


def parse_clinical_tables(
    text: str,
    *,
    date_context: str | None = None,
) -> list[ParsedTableRow]:
    """Parse structured pipe/tab/multi-space tables into label-value-unit rows."""
    lines = text.splitlines()
    rows: list[ParsedTableRow] = []
    idx = 0
    n = len(lines)

    while idx < n:
        if not _is_table_candidate_line(lines[idx]):
            idx += 1
            continue

        block: list[str] = []
        while idx < n and lines[idx].strip() and (
            _is_table_candidate_line(lines[idx]) or _SEPARATOR_CELL_RE.match(lines[idx].strip())
        ):
            block.append(lines[idx].strip())
            idx += 1

        if len(block) < 2 and not _PIPE_OR_TAB_RE.search(block[0]):
            continue

        parsed_cells = [_split_row_cells(ln) for ln in block if not _SEPARATOR_CELL_RE.match(ln)]
        if len(parsed_cells) < 2:
            continue

        headers = tuple(parsed_cells[0])
        lower_headers = [h.lower() for h in headers]

        test_col = next(
            (i for i, h in enumerate(lower_headers) if any(k in h for k in ("test", "name", "analyte", "medication", "parameter"))),
            0,
        )
        val_col = next(
            (i for i, h in enumerate(lower_headers) if any(k in h for k in ("value", "result", "dose", "reading", "level"))),
            1 if len(headers) > 1 else -1,
        )
        unit_col = next(
            (i for i, h in enumerate(lower_headers) if "unit" in h),
            2 if len(headers) > 2 else -1,
        )
        ref_col = next(
            (i for i, h in enumerate(lower_headers) if any(k in h for k in ("ref", "range", "normal"))),
            -1,
        )
        date_col = next(
            (i for i, h in enumerate(lower_headers) if "date" in h),
            -1,
        )

        for cells in parsed_cells[1:]:
            if not cells:
                continue
            test_name = cells[test_col].strip() if 0 <= test_col < len(cells) else ""
            raw_val = cells[val_col].strip() if 0 <= val_col < len(cells) else ""
            raw_unit = cells[unit_col].strip() if 0 <= unit_col < len(cells) else ""
            if not raw_unit and raw_val:
                unit_match = _INLINE_UNIT_RE.search(raw_val)
                if unit_match:
                    raw_unit = unit_match.group(0)
            ref_range = cells[ref_col].strip() if 0 <= ref_col < len(cells) else None
            row_date = (
                cells[date_col].strip() if 0 <= date_col < len(cells) and cells[date_col].strip() else date_context
            )
            rows.append(
                ParsedTableRow(
                    headers=headers,
                    test_name=test_name,
                    value=raw_val,
                    unit=raw_unit,
                    reference_range=ref_range or None,
                    date_context=row_date,
                )
            )
    return rows


def validate_table_row_completeness(
    text: str,
    *,
    date_context: str | None = None,
) -> TableCompletenessResult:
    """Verify table numeric measurements retain their corresponding labels and units."""
    rows = parse_clinical_tables(text, date_context=date_context)
    if not rows:
        # Also detect orphaned numeric pipe/tab fragments lacking a header row
        has_fragment = any(
            ("|" in ln or "\t" in ln) and bool(_NUMERIC_VALUE_RE.search(ln))
            for ln in text.splitlines()
        )
        if has_fragment:
            return TableCompletenessResult(
                has_table=True,
                is_complete=False,
                rows=(),
                missing_reasons=("table_rows_missing_header_or_labels",),
            )
        return TableCompletenessResult(
            has_table=False,
            is_complete=True,
            rows=(),
            missing_reasons=(),
        )

    reasons: list[str] = []
    for row in rows:
        has_num_val = bool(_NUMERIC_VALUE_RE.search(row.value))
        if not row.test_name:
            reasons.append("table_row_missing_test_label")
        if has_num_val and not row.unit:
            lower_headers = " ".join(h.lower() for h in row.headers)
            if "unit" in lower_headers:
                reasons.append(f"table_row_missing_unit:{row.test_name or 'unknown'}")

    unique_reasons = tuple(dict.fromkeys(reasons))
    return TableCompletenessResult(
        has_table=True,
        is_complete=len(unique_reasons) == 0,
        rows=tuple(rows),
        missing_reasons=unique_reasons,
    )
