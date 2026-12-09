"""Provider-neutral model gateway protocol, metadata, and error types."""

from dataclasses import dataclass
from typing import Protocol


class ModelGatewayError(RuntimeError):
    """Base error for model gateway operations."""


class ModelTimeoutError(ModelGatewayError):
    """Raised when model inference exceeds the configured timeout."""


class ModelUnavailableError(ModelGatewayError):
    """Raised when the configured model runtime cannot be reached or fails."""


class ModelInvalidOutputError(ModelGatewayError):
    """Raised when model output is not valid JSON or fails schema validation."""


@dataclass(frozen=True)
class ModelRuntimeMetadata:
    """Recorded provenance and verification state of the generation model."""

    provider: str
    model_id: str
    model_revision: str
    runtime: str
    prompt_version: str
    verified: bool
    verification_note: str | None = None


@dataclass(frozen=True)
class GenerationRequest:
    """Provider-neutral generation request."""

    system_prompt: str
    user_prompt: str
    max_tokens: int = 1024
    temperature: float = 0.0
    timeout_seconds: float | None = None
    response_schema: dict[str, object] | None = None


@dataclass(frozen=True)
class GenerationResponse:
    """Provider-neutral generation output with latency and model metadata."""

    raw_text: str
    metadata: ModelRuntimeMetadata
    latency_ms: float
    structured_payload: dict[str, object] | None = None


class ModelGatewayProtocol(Protocol):
    """Provider-neutral interface for grounded text generation."""

    @property
    def metadata(self) -> ModelRuntimeMetadata: ...

    def generate(self, request: GenerationRequest) -> GenerationResponse: ...

    def health_check(self) -> dict[str, object]: ...


def resolve_model_verification(
    *, model_id: str, configured_verified: bool
) -> tuple[bool, str | None]:
    """Ensure MedGemma 2 E4B is explicitly marked unverified unless verified."""
    if not configured_verified:
        if "medgemma" in model_id.lower():
            return (
                False,
                "MedGemma 2 E4B is unverified until runtime, license, and hardware checks are completed.",
            )
        return (
            False,
            f"Model '{model_id}' has not been marked verified in runtime configuration.",
        )
    return True, None
