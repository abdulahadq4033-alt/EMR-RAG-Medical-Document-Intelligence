"""Explicit Tesseract executable discovery, language checks, and image OCR."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
from typing import Protocol

from PIL import Image
import pytesseract

# Guard against image decompression bombs during OCR rendering
if Image.MAX_IMAGE_PIXELS is None or Image.MAX_IMAGE_PIXELS > 50_000_000:
    Image.MAX_IMAGE_PIXELS = 50_000_000

_WINDOWS_DEFAULT_TESSERACT_PATHS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


class OcrUnavailableError(RuntimeError):
    """Raised when Tesseract binary or required language pack is unavailable."""


class OcrTimeoutError(RuntimeError):
    """Raised when OCR execution exceeds the configured timeout."""


class OcrExecutionError(RuntimeError):
    """Raised when OCR fails due to an unexpected engine or image error."""


@dataclass(frozen=True)
class TesseractAvailability:
    """Explicit diagnostic report of Tesseract executable and language pack readiness."""

    available: bool
    executable_path: str | None
    version: str | None
    languages: tuple[str, ...]
    required_language: str
    has_required_language: bool
    reason: str | None = None


@dataclass(frozen=True)
class OcrPageResult:
    """OCR output and confidence score for a single rendered PDF page."""

    text: str
    confidence: Decimal | None
    warnings: tuple[str, ...] = ()


class OcrEngineProtocol(Protocol):
    """Protocol for page-level OCR fallback engines."""

    def check_availability(self) -> TesseractAvailability: ...

    def extract_text_from_png(self, png_bytes: bytes) -> OcrPageResult: ...


def resolve_tesseract_executable(configured_cmd: str | None = None) -> str | None:
    """Resolve the Tesseract binary path from config, PATH, or standard Windows paths."""
    if configured_cmd and configured_cmd.strip():
        candidate = configured_cmd.strip()
        if Path(candidate).is_file():
            return str(Path(candidate))
        resolved = shutil.which(candidate)
        return resolved

    which_path = shutil.which("tesseract")
    if which_path:
        return which_path

    if os.name == "nt":
        for win_path in _WINDOWS_DEFAULT_TESSERACT_PATHS:
            if Path(win_path).is_file():
                return win_path

    return None


def _parse_version_line(stdout: str) -> str | None:
    for line in stdout.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return None


def _parse_languages(stdout: str) -> tuple[str, ...]:
    langs: list[str] = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped or stripped.lower().startswith("list of available languages"):
            continue
        langs.append(stripped)
    return tuple(langs)


def check_tesseract_availability(
    *,
    tesseract_cmd: str | None = None,
    required_language: str = "eng",
    timeout_seconds: int = 5,
) -> TesseractAvailability:
    """Verify Tesseract executable presence, version, and required language packs."""
    exe = resolve_tesseract_executable(tesseract_cmd)
    if exe is None:
        return TesseractAvailability(
            available=False,
            executable_path=None,
            version=None,
            languages=(),
            required_language=required_language,
            has_required_language=False,
            reason="Tesseract executable was not found on PATH or TESSERACT_CMD.",
        )

    try:
        version_proc = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return TesseractAvailability(
            available=False,
            executable_path=exe,
            version=None,
            languages=(),
            required_language=required_language,
            has_required_language=False,
            reason=f"Failed to execute Tesseract binary: {exc.__class__.__name__}",
        )

    if version_proc.returncode != 0:
        return TesseractAvailability(
            available=False,
            executable_path=exe,
            version=None,
            languages=(),
            required_language=required_language,
            has_required_language=False,
            reason="Tesseract --version exited with non-zero status.",
        )

    version = _parse_version_line(version_proc.stdout or version_proc.stderr)

    try:
        langs_proc = subprocess.run(
            [exe, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return TesseractAvailability(
            available=False,
            executable_path=exe,
            version=version,
            languages=(),
            required_language=required_language,
            has_required_language=False,
            reason=f"Failed to list Tesseract language packs: {exc.__class__.__name__}",
        )

    if langs_proc.returncode != 0:
        return TesseractAvailability(
            available=False,
            executable_path=exe,
            version=version,
            languages=(),
            required_language=required_language,
            has_required_language=False,
            reason="Tesseract --list-langs exited with non-zero status.",
        )

    languages = _parse_languages(langs_proc.stdout or "")
    required_parts = [part.strip() for part in required_language.split("+") if part.strip()]
    has_required = bool(required_parts) and all(lang in languages for lang in required_parts)

    if not has_required:
        return TesseractAvailability(
            available=False,
            executable_path=exe,
            version=version,
            languages=languages,
            required_language=required_language,
            has_required_language=False,
            reason=f"Required Tesseract language pack '{required_language}' is not installed.",
        )

    return TesseractAvailability(
        available=True,
        executable_path=exe,
        version=version,
        languages=languages,
        required_language=required_language,
        has_required_language=True,
        reason=None,
    )


def _compute_mean_confidence(raw_confs: list[object]) -> Decimal | None:
    scores: list[float] = []
    for item in raw_confs:
        try:
            val = float(str(item))
        except (TypeError, ValueError):
            continue
        if 0.0 <= val <= 100.0:
            scores.append(val)
    if not scores:
        return None
    mean_val = sum(scores) / len(scores)
    return Decimal(str(mean_val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class TesseractOcrEngine:
    """PyTesseract wrapper with explicit binary verification and confidence scoring."""

    def __init__(
        self,
        *,
        tesseract_cmd: str | None = None,
        language: str = "eng",
        timeout_seconds: int = 30,
    ) -> None:
        self._tesseract_cmd = tesseract_cmd
        self._language = language
        self._timeout_seconds = timeout_seconds

    def check_availability(self) -> TesseractAvailability:
        return check_tesseract_availability(
            tesseract_cmd=self._tesseract_cmd,
            required_language=self._language,
        )

    def extract_text_from_png(self, png_bytes: bytes) -> OcrPageResult:
        availability = self.check_availability()
        if not availability.available or not availability.executable_path:
            raise OcrUnavailableError(
                availability.reason or "Tesseract OCR engine is unavailable."
            )

        pytesseract.pytesseract.tesseract_cmd = availability.executable_path

        try:
            with Image.open(BytesIO(png_bytes)) as img:
                data = pytesseract.image_to_data(
                    img,
                    lang=self._language,
                    output_type=pytesseract.Output.DICT,
                    timeout=self._timeout_seconds,
                )
        except RuntimeError as exc:
            if "timeout" in str(exc).lower():
                raise OcrTimeoutError("Tesseract OCR timed out.") from exc
            raise OcrExecutionError("Tesseract OCR execution failed.") from exc
        except OSError as exc:
            raise OcrExecutionError("Failed to decode rendered page image.") from exc
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrUnavailableError("Tesseract executable is unavailable.") from exc
        except pytesseract.TesseractError as exc:
            raise OcrExecutionError("Tesseract OCR engine returned an error.") from exc

        words = [
            str(word).strip()
            for word in (data.get("text") or [])
            if str(word).strip()
        ]
        confidence = _compute_mean_confidence(list(data.get("conf") or []))
        warnings: list[str] = []
        if confidence is not None and confidence < Decimal("60.00"):
            warnings.append("low_ocr_confidence")

        return OcrPageResult(
            text=" ".join(words),
            confidence=confidence,
            warnings=tuple(warnings),
        )
