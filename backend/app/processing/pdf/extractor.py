"""PyMuPDF page-by-page extraction with selective OCR fallback and quality scoring."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Literal

import pymupdf

from app.core.config import Settings
from app.processing.ocr.tesseract_ocr import OcrEngineProtocol, TesseractOcrEngine

_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


class PdfExtractionError(RuntimeError):
    """Raised when a PDF cannot be opened or parsed reliably."""


@dataclass(frozen=True)
class ExtractedPage:
    """Normalized page extraction output with provenance and quality metrics."""

    page_number: int
    extracted_text: str
    extraction_method: Literal["native_text", "ocr"]
    pipeline_version: str
    char_count: int
    replacement_char_count: int
    ocr_confidence: Decimal | None
    quality_score: Decimal
    quality_warnings: tuple[str, ...]


def normalize_extracted_text(raw_text: str) -> str:
    """Normalize line endings and whitespace without altering clinical meaning."""
    cleaned = raw_text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [
        _MULTI_SPACE_RE.sub(" ", line).strip()
        for line in cleaned.split("\n")
    ]
    joined = "\n".join(lines).strip()
    return _MULTI_NEWLINE_RE.sub("\n\n", joined)


def _compute_quality_score(
    *,
    char_count: int,
    replacement_char_count: int,
    extraction_method: Literal["native_text", "ocr"],
    ocr_confidence: Decimal | None,
    min_char_threshold: int,
) -> Decimal:
    if char_count == 0:
        return Decimal("0.0000")

    score = 1.0
    if char_count < min_char_threshold:
        score -= 0.35

    replacement_ratio = replacement_char_count / max(char_count, 1)
    if replacement_ratio > 0:
        score -= min(0.5, replacement_ratio * 2.0)

    if extraction_method == "ocr":
        if ocr_confidence is not None:
            conf_factor = float(ocr_confidence) / 100.0
            score = min(score, max(0.0, conf_factor))
        else:
            score -= 0.15

    bounded = max(0.0, min(1.0, score))
    return Decimal(str(bounded)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


class PdfPageExtractor:
    """Extracts PDF text page-by-page using PyMuPDF and selective OCR fallback."""

    def __init__(
        self,
        *,
        settings: Settings,
        ocr_engine: OcrEngineProtocol | None = None,
    ) -> None:
        self._settings = settings
        self._ocr_engine = ocr_engine or TesseractOcrEngine(
            tesseract_cmd=settings.TESSERACT_CMD,
            language=settings.OCR_LANGUAGE,
        )

    def _needs_ocr(self, *, normalized_text: str, replacement_chars: int) -> bool:
        compact_len = len(normalized_text.strip())
        if compact_len < self._settings.OCR_MIN_CHAR_THRESHOLD:
            return True
        if compact_len > 0 and (replacement_chars / compact_len) > 0.15:
            return True
        return False

    def extract_pages(
        self,
        pdf_bytes: bytes,
        *,
        expected_page_count: int | None = None,
    ) -> list[ExtractedPage]:
        if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
            raise PdfExtractionError("Input bytes do not start with a PDF header.")

        try:
            doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        except Exception as exc:
            raise PdfExtractionError("Failed to open PDF document.") from exc

        try:
            if doc.is_encrypted:
                raise PdfExtractionError("Encrypted PDF documents are unsupported.")

            actual_pages = doc.page_count
            if actual_pages <= 0:
                raise PdfExtractionError("PDF document contains no pages.")
            if expected_page_count is not None and actual_pages != expected_page_count:
                raise PdfExtractionError(
                    f"PDF page count {actual_pages} does not match expected {expected_page_count}."
                )

            results: list[ExtractedPage] = []
            for idx in range(actual_pages):
                page_number = idx + 1
                page = doc.load_page(idx)
                raw_native = page.get_text("text") or ""
                normalized = normalize_extracted_text(raw_native)
                replacement_count = normalized.count("\ufffd")
                warnings: list[str] = []
                method: Literal["native_text", "ocr"] = "native_text"
                ocr_confidence: Decimal | None = None

                if self._needs_ocr(
                    normalized_text=normalized, replacement_chars=replacement_count
                ):
                    pix = page.get_pixmap(dpi=self._settings.OCR_DPI, alpha=False)
                    ocr_result = self._ocr_engine.extract_text_from_png(
                        pix.tobytes("png")
                    )
                    ocr_text = normalize_extracted_text(ocr_result.text)
                    normalized = ocr_text
                    replacement_count = normalized.count("\ufffd")
                    method = "ocr"
                    ocr_confidence = ocr_result.confidence
                    warnings.append("ocr_fallback_used")
                    warnings.extend(ocr_result.warnings)

                char_count = len(normalized)
                if char_count == 0:
                    warnings.append("empty_text")
                elif char_count < self._settings.OCR_MIN_CHAR_THRESHOLD:
                    warnings.append("low_text_volume")
                if replacement_count > 0:
                    warnings.append("replacement_characters_detected")

                quality_score = _compute_quality_score(
                    char_count=char_count,
                    replacement_char_count=replacement_count,
                    extraction_method=method,
                    ocr_confidence=ocr_confidence,
                    min_char_threshold=self._settings.OCR_MIN_CHAR_THRESHOLD,
                )

                results.append(
                    ExtractedPage(
                        page_number=page_number,
                        extracted_text=normalized,
                        extraction_method=method,
                        pipeline_version=self._settings.PIPELINE_VERSION,
                        char_count=char_count,
                        replacement_char_count=replacement_count,
                        ocr_confidence=ocr_confidence,
                        quality_score=quality_score,
                        quality_warnings=tuple(dict.fromkeys(warnings)),
                    )
                )

            return results
        finally:
            doc.close()
