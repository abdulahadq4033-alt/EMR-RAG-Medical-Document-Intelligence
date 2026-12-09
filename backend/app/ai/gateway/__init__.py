"""Provider-neutral generation gateway interfaces and errors."""

from app.ai.gateway.base import (
    GenerationRequest,
    GenerationResponse,
    ModelGatewayError,
    ModelGatewayProtocol,
    ModelInvalidOutputError,
    ModelRuntimeMetadata,
    ModelTimeoutError,
    ModelUnavailableError,
    resolve_model_verification,
)

__all__ = [
    "GenerationRequest",
    "GenerationResponse",
    "ModelGatewayError",
    "ModelGatewayProtocol",
    "ModelInvalidOutputError",
    "ModelRuntimeMetadata",
    "ModelTimeoutError",
    "ModelUnavailableError",
    "resolve_model_verification",
]
