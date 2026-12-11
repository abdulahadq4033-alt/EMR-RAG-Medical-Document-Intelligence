"""HTTP adapters for Ollama and OpenAI-compatible local model runtimes."""

import json
import logging
from threading import Lock
import time

import httpx

from app.ai.gateway.base import (
    GenerationRequest,
    GenerationResponse,
    ModelGatewayProtocol,
    ModelInvalidOutputError,
    ModelRuntimeMetadata,
    ModelTimeoutError,
    ModelUnavailableError,
    resolve_model_verification,
)
from app.core.config import Settings
from app.core.metrics import metrics_registry

logger = logging.getLogger(__name__)

_THINKING_CACHE_LOCK = Lock()
_THINKING_SUPPORT_CACHE: dict[tuple[str, str], bool] = {}


def _extract_http_error_summary(response: httpx.Response) -> str:
    """Extract a bounded, non-PHI error summary from a failed LLM HTTP response."""
    try:
        payload = response.json()
        if isinstance(payload, dict) and payload.get("error"):
            return str(payload["error"])[:240]
    except Exception:
        pass
    text_val = (response.text or "").strip()
    return text_val[:240] if text_val else f"HTTP {response.status_code}"


def _parse_json_object(raw_text: str) -> dict[str, object]:
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            stripped = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ModelInvalidOutputError("Model output was not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ModelInvalidOutputError("Model output JSON root must be an object.")
    return parsed


class OllamaModelGateway:
    """Provider adapter targeting a local Ollama HTTP runtime."""

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        model_revision: str,
        prompt_version: str,
        timeout_seconds: float = 30.0,
        num_gpu: int | None = None,
        num_ctx: int | None = None,
        keep_alive: str | None = None,
        verified: bool = False,
        verification_note: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._num_gpu = num_gpu
        self._num_ctx = num_ctx
        self._keep_alive = keep_alive
        self._client = client
        self._supports_thinking: bool | None = None
        self._metadata = ModelRuntimeMetadata(
            provider="ollama",
            model_id=model_id,
            model_revision=model_revision,
            runtime="ollama",
            prompt_version=prompt_version,
            verified=verified,
            verification_note=verification_note,
        )

    @property
    def metadata(self) -> ModelRuntimeMetadata:
        return self._metadata

    def _request(self, method: str, path: str, *, timeout: float, json_body: dict | None = None) -> httpx.Response:
        if self._client is not None:
            return self._client.request(
                method, f"{self._base_url}{path}", json=json_body, timeout=timeout
            )
        with httpx.Client(timeout=timeout) as client:
            return client.request(
                method, f"{self._base_url}{path}", json=json_body
            )

    def _model_supports_thinking(self) -> bool:
        if self._supports_thinking is not None:
            return self._supports_thinking
        cache_key = (self._base_url, self._metadata.model_id)
        if self._client is None:
            with _THINKING_CACHE_LOCK:
                if cache_key in _THINKING_SUPPORT_CACHE:
                    self._supports_thinking = _THINKING_SUPPORT_CACHE[cache_key]
                    return self._supports_thinking
        try:
            resp = self._request(
                "POST",
                "/api/show",
                timeout=min(self._timeout_seconds, 5.0),
                json_body={"model": self._metadata.model_id},
            )
            if resp.status_code == 200:
                caps = resp.json().get("capabilities") or []
                self._supports_thinking = "thinking" in {str(c).lower() for c in caps}
            else:
                self._supports_thinking = False
        except Exception:
            self._supports_thinking = False
        if self._client is None:
            with _THINKING_CACHE_LOCK:
                _THINKING_SUPPORT_CACHE[cache_key] = self._supports_thinking
        return self._supports_thinking

    def _build_chat_payload(
        self, request: GenerationRequest, *, override_num_gpu: int | None = None
    ) -> dict[str, object]:
        options: dict[str, object] = {
            "temperature": request.temperature,
            "num_predict": request.max_tokens,
        }
        if self._num_ctx is not None:
            options["num_ctx"] = self._num_ctx
        effective_num_gpu = (
            override_num_gpu if override_num_gpu is not None else self._num_gpu
        )
        if effective_num_gpu is not None:
            options["num_gpu"] = effective_num_gpu

        payload: dict[str, object] = {
            "model": self._metadata.model_id,
            "stream": False,
            "format": request.response_schema or "json",
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "options": options,
        }
        if self._keep_alive:
            payload["keep_alive"] = self._keep_alive
        if request.response_schema is not None and self._model_supports_thinking():
            # Prevent thinking-capable models (e.g. MedGemma 2) from exhausting num_predict on reasoning tokens
            payload["think"] = False
        return payload

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        timeout = request.timeout_seconds or self._timeout_seconds
        payload = self._build_chat_payload(request)
        started = time.perf_counter()
        try:
            resp = self._request("POST", "/api/chat", timeout=timeout, json_body=payload)
            resp.raise_for_status()
        except httpx.TimeoutException as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            metrics_registry.record_gateway_call(provider="ollama", outcome="timeout")
            logger.warning(
                "Model gateway request timed out",
                extra={
                    "provider": "ollama",
                    "model_id": self._metadata.model_id,
                    "timeout_seconds": timeout,
                    "latency_ms": latency_ms,
                },
            )
            raise ModelTimeoutError("Model generation timed out.") from exc
        except httpx.HTTPStatusError as exc:
            err_summary = _extract_http_error_summary(exc.response)
            is_runner_cuda_crash = (
                self._num_gpu is None
                and exc.response.status_code >= 500
                and any(
                    tok in err_summary.lower()
                    for tok in ("cuda", "llama-server", "exit status", "load failed")
                )
            )
            if is_runner_cuda_crash:
                logger.warning(
                    "Ollama GPU runner failed; retrying generation on CPU (num_gpu=0)",
                    extra={
                        "provider": "ollama",
                        "model_id": self._metadata.model_id,
                        "status_code": exc.response.status_code,
                    },
                )
                try:
                    cpu_payload = self._build_chat_payload(request, override_num_gpu=0)
                    resp = self._request(
                        "POST", "/api/chat", timeout=timeout, json_body=cpu_payload
                    )
                    resp.raise_for_status()
                except httpx.TimeoutException as retry_exc:
                    latency_ms = round((time.perf_counter() - started) * 1000, 2)
                    metrics_registry.record_gateway_call(provider="ollama", outcome="timeout")
                    raise ModelTimeoutError("Model generation timed out.") from retry_exc
                except httpx.HTTPError as retry_exc:
                    latency_ms = round((time.perf_counter() - started) * 1000, 2)
                    metrics_registry.record_gateway_call(provider="ollama", outcome="unavailable")
                    logger.error(
                        "Model gateway CPU fallback failed",
                        extra={
                            "provider": "ollama",
                            "model_id": self._metadata.model_id,
                            "error_type": retry_exc.__class__.__name__,
                            "latency_ms": latency_ms,
                        },
                    )
                    raise ModelUnavailableError("Model runtime is unavailable.") from retry_exc
            else:
                latency_ms = round((time.perf_counter() - started) * 1000, 2)
                metrics_registry.record_gateway_call(provider="ollama", outcome="unavailable")
                logger.error(
                    "Model gateway HTTP error from Ollama",
                    extra={
                        "provider": "ollama",
                        "model_id": self._metadata.model_id,
                        "status_code": exc.response.status_code,
                        "error_type": exc.__class__.__name__,
                        "latency_ms": latency_ms,
                    },
                )
                raise ModelUnavailableError(
                    f"Model runtime returned HTTP {exc.response.status_code}."
                ) from exc
        except httpx.HTTPError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            metrics_registry.record_gateway_call(provider="ollama", outcome="unavailable")
            logger.error(
                "Model gateway runtime unavailable",
                extra={
                    "provider": "ollama",
                    "model_id": self._metadata.model_id,
                    "error_type": exc.__class__.__name__,
                    "latency_ms": latency_ms,
                },
            )
            raise ModelUnavailableError("Model runtime is unavailable.") from exc

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        try:
            data = resp.json()
            raw_text = str(((data.get("message") or {}).get("content")) or "")
            structured = _parse_json_object(raw_text)
        except ModelInvalidOutputError:
            metrics_registry.record_gateway_call(provider="ollama", outcome="invalid_output")
            logger.warning(
                "Model gateway returned non-JSON or invalid structured output",
                extra={
                    "provider": "ollama",
                    "model_id": self._metadata.model_id,
                    "latency_ms": latency_ms,
                },
            )
            raise
        except Exception as exc:
            metrics_registry.record_gateway_call(provider="ollama", outcome="invalid_output")
            logger.warning(
                "Malformed response envelope from Ollama",
                extra={
                    "provider": "ollama",
                    "model_id": self._metadata.model_id,
                    "error_type": exc.__class__.__name__,
                    "latency_ms": latency_ms,
                },
            )
            raise ModelInvalidOutputError("Malformed response envelope from Ollama.") from exc

        metrics_registry.record_gateway_call(provider="ollama", outcome="success")
        return GenerationResponse(
            raw_text=raw_text,
            structured_payload=structured,
            metadata=self._metadata,
            latency_ms=latency_ms,
        )

    def health_check(self) -> dict[str, object]:
        available = False
        model_present = False
        model_loaded = False
        try:
            probe_timeout = min(self._timeout_seconds, 3.0)
            resp = self._request("GET", "/api/tags", timeout=probe_timeout)
            if resp.status_code == 200:
                available = True
                models = resp.json().get("models") or []
                names = {str(m.get("name", "")) for m in models if isinstance(m, dict)}
                model_present = self._metadata.model_id in names
                try:
                    ps_resp = self._request("GET", "/api/ps", timeout=probe_timeout)
                    if ps_resp.status_code == 200:
                        running = ps_resp.json().get("models") or []
                        running_names = {
                            str(m.get("name", "")) for m in running if isinstance(m, dict)
                        }
                        model_loaded = self._metadata.model_id in running_names
                except Exception:
                    model_loaded = False
        except Exception:
            available = False

        return {
            "available": available,
            "model_present": model_present,
            "model_loaded": model_loaded,
            "provider": self._metadata.provider,
            "model_id": self._metadata.model_id,
            "verified": self._metadata.verified,
            "verification_note": self._metadata.verification_note,
        }


class OpenAICompatibleGateway:
    """Provider adapter targeting local OpenAI-compatible servers (vLLM/llama.cpp)."""

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        model_revision: str,
        prompt_version: str,
        api_key: str | None = None,
        timeout_seconds: float = 30.0,
        verified: bool = False,
        verification_note: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._client = client
        self._metadata = ModelRuntimeMetadata(
            provider="openai_compatible",
            model_id=model_id,
            model_revision=model_revision,
            runtime="openai_compatible",
            prompt_version=prompt_version,
            verified=verified,
            verification_note=verification_note,
        )

    @property
    def metadata(self) -> ModelRuntimeMetadata:
        return self._metadata

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _request(self, method: str, path: str, *, timeout: float, json_body: dict | None = None) -> httpx.Response:
        if self._client is not None:
            return self._client.request(
                method,
                f"{self._base_url}{path}",
                headers=self._headers(),
                json=json_body,
                timeout=timeout,
            )
        with httpx.Client(timeout=timeout) as client:
            return client.request(
                method,
                f"{self._base_url}{path}",
                headers=self._headers(),
                json=json_body,
            )

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        timeout = request.timeout_seconds or self._timeout_seconds
        payload: dict[str, object] = {
            "model": self._metadata.model_id,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
        }
        started = time.perf_counter()
        try:
            resp = self._request(
                "POST", "/v1/chat/completions", timeout=timeout, json_body=payload
            )
            resp.raise_for_status()
        except httpx.TimeoutException as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            metrics_registry.record_gateway_call(
                provider="openai_compatible", outcome="timeout"
            )
            logger.warning(
                "Model gateway request timed out",
                extra={
                    "provider": "openai_compatible",
                    "model_id": self._metadata.model_id,
                    "timeout_seconds": timeout,
                    "latency_ms": latency_ms,
                },
            )
            raise ModelTimeoutError("Model generation timed out.") from exc
        except httpx.HTTPStatusError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            metrics_registry.record_gateway_call(
                provider="openai_compatible", outcome="unavailable"
            )
            logger.error(
                "Model gateway HTTP error from OpenAI-compatible runtime",
                extra={
                    "provider": "openai_compatible",
                    "model_id": self._metadata.model_id,
                    "status_code": exc.response.status_code,
                    "error_type": exc.__class__.__name__,
                    "latency_ms": latency_ms,
                },
            )
            raise ModelUnavailableError(
                f"Model runtime returned HTTP {exc.response.status_code}."
            ) from exc
        except httpx.HTTPError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            metrics_registry.record_gateway_call(
                provider="openai_compatible", outcome="unavailable"
            )
            logger.error(
                "Model gateway runtime unavailable",
                extra={
                    "provider": "openai_compatible",
                    "model_id": self._metadata.model_id,
                    "error_type": exc.__class__.__name__,
                    "latency_ms": latency_ms,
                },
            )
            raise ModelUnavailableError("Model runtime is unavailable.") from exc

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        try:
            data = resp.json()
            raw_text = str(data["choices"][0]["message"]["content"])
            structured = _parse_json_object(raw_text)
        except ModelInvalidOutputError:
            metrics_registry.record_gateway_call(
                provider="openai_compatible", outcome="invalid_output"
            )
            logger.warning(
                "Model gateway returned invalid JSON output",
                extra={
                    "provider": "openai_compatible",
                    "model_id": self._metadata.model_id,
                    "latency_ms": latency_ms,
                },
            )
            raise
        except Exception as exc:
            metrics_registry.record_gateway_call(
                provider="openai_compatible", outcome="invalid_output"
            )
            logger.warning(
                "Malformed response envelope from OpenAI-compatible runtime",
                extra={
                    "provider": "openai_compatible",
                    "model_id": self._metadata.model_id,
                    "error_type": exc.__class__.__name__,
                    "latency_ms": latency_ms,
                },
            )
            raise ModelInvalidOutputError(
                "Malformed response envelope from OpenAI-compatible runtime."
            ) from exc

        metrics_registry.record_gateway_call(
            provider="openai_compatible", outcome="success"
        )
        return GenerationResponse(
            raw_text=raw_text,
            structured_payload=structured,
            metadata=self._metadata,
            latency_ms=latency_ms,
        )

    def health_check(self) -> dict[str, object]:
        available = False
        model_present = False
        try:
            resp = self._request(
                "GET", "/v1/models", timeout=min(self._timeout_seconds, 3.0)
            )
            if resp.status_code == 200:
                available = True
                items = resp.json().get("data") or []
                ids = {str(m.get("id", "")) for m in items if isinstance(m, dict)}
                model_present = self._metadata.model_id in ids
        except Exception:
            available = False

        return {
            "available": available,
            "model_present": model_present,
            "provider": self._metadata.provider,
            "model_id": self._metadata.model_id,
            "verified": self._metadata.verified,
            "verification_note": self._metadata.verification_note,
        }


def build_model_gateway(settings: Settings) -> ModelGatewayProtocol:
    """Construct the configured provider-neutral model gateway from Settings."""
    verified, note = resolve_model_verification(
        model_id=settings.LLM_MODEL_ID,
        configured_verified=settings.LLM_MODEL_VERIFIED,
    )
    if settings.LLM_PROVIDER == "openai_compatible":
        return OpenAICompatibleGateway(
            base_url=settings.LLM_BASE_URL,
            model_id=settings.LLM_MODEL_ID,
            model_revision=settings.LLM_MODEL_REVISION,
            prompt_version=settings.PROMPT_VERSION,
            api_key=(
                settings.LLM_API_KEY.get_secret_value()
                if settings.LLM_API_KEY
                else None
            ),
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            verified=verified,
            verification_note=note,
        )
    return OllamaModelGateway(
        base_url=settings.LLM_BASE_URL,
        model_id=settings.LLM_MODEL_ID,
        model_revision=settings.LLM_MODEL_REVISION,
        prompt_version=settings.PROMPT_VERSION,
        timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        num_gpu=settings.LLM_NUM_GPU,
        num_ctx=settings.LLM_NUM_CTX,
        keep_alive=settings.LLM_KEEP_ALIVE,
        verified=verified,
        verification_note=note,
    )
