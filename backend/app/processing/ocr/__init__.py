"""OCR engine availability checks and Tesseract adapter."""

from app.processing.ocr.tesseract_ocr import (
    OcrEngineProtocol,
    OcrExecutionError,
    OcrPageResult,
    OcrTimeoutError,
    OcrUnavailableError,
    TesseractAvailability,
    TesseractOcrEngine,
    check_tesseract_availability,
    resolve_tesseract_executable,
)

__all__ = [
    "OcrEngineProtocol",
    "OcrExecutionError",
    "OcrPageResult",
    "OcrTimeoutError",
    "OcrUnavailableError",
    "TesseractAvailability",
    "TesseractOcrEngine",
    "check_tesseract_availability",
    "resolve_tesseract_executable",
]
