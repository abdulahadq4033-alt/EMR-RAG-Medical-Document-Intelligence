"""Liveness, dependency readiness, and lightweight operational metrics endpoints."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse, PlainTextResponse
import redis

from app.ai.providers.http_providers import build_model_gateway
from app.core.config import Settings, get_settings
from app.core.metrics import metrics_registry
from app.database.connection import check_database_health
from app.rag.indexing.chroma_store import build_chroma_index
from app.services.object_storage import MinioObjectStorage

router = APIRouter(tags=["health"])


@dataclass(frozen=True)
class DependencyProbes:
    """Injectable health probe callables for all operational dependencies."""

    database: Callable[[], bool]
    redis: Callable[[], bool]
    minio: Callable[[], bool]
    chroma: Callable[[], bool]
    celery_worker: Callable[[], bool]
    llm_gateway: Callable[[], bool]


def get_db_health_checker() -> Callable[[], bool]:
    """Dependency returning the callable used to probe database readiness."""
    return check_database_health


def _check_redis(settings: Settings) -> bool:
    timeout = settings.HEALTH_CHECK_TIMEOUT_SECONDS
    client = None
    try:
        client = redis.Redis.from_url(
            settings.CELERY_BROKER_URL,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
        )
        return bool(client.ping())
    except Exception:
        return False
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def _check_minio(settings: Settings) -> bool:
    try:
        return MinioObjectStorage(settings).health_check()
    except Exception:
        return False


def _check_chroma(settings: Settings) -> bool:
    try:
        return build_chroma_index(settings).health_check()
    except Exception:
        return False


def _check_celery_worker(settings: Settings) -> bool:
    try:
        from app.workers.celery_app import celery_app

        timeout = min(settings.HEALTH_CHECK_TIMEOUT_SECONDS, 1.0)
        replies = celery_app.control.inspect(timeout=timeout).ping()
        return bool(replies)
    except Exception:
        return False


def _check_llm_gateway(settings: Settings) -> bool:
    try:
        result = build_model_gateway(settings).health_check()
        return bool(result.get("available"))
    except Exception:
        return False


def get_dependency_probes(
    settings: Settings = Depends(get_settings),
    db_check: Callable[[], bool] = Depends(get_db_health_checker),
) -> DependencyProbes:
    """Build dependency probes bound to runtime Settings."""
    return DependencyProbes(
        database=db_check,
        redis=lambda: _check_redis(settings),
        minio=lambda: _check_minio(settings),
        chroma=lambda: _check_chroma(settings),
        celery_worker=lambda: _check_celery_worker(settings),
        llm_gateway=lambda: _check_llm_gateway(settings),
    )


@router.get("/health/live", status_code=status.HTTP_200_OK)
def liveness(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Report process liveness."""
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
    }


@router.get("/health/ready")
def readiness(
    db_check: Callable[[], bool] = Depends(get_db_health_checker),
) -> JSONResponse:
    """Report core database readiness without leaking connection details."""
    db_up = db_check()
    metrics_registry.set_dependency_states({"database": db_up})
    http_status = (
        status.HTTP_200_OK if db_up else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    payload = {
        "status": "ready" if db_up else "not_ready",
        "checks": {
            "database": "up" if db_up else "down",
        },
    }
    return JSONResponse(status_code=http_status, content=payload)


@router.get("/health/dependencies")
def dependency_health(
    probes: DependencyProbes = Depends(get_dependency_probes),
) -> JSONResponse:
    """Report full dependency availability without exposing secrets or host details."""
    states = {
        "database": bool(probes.database()),
        "redis": bool(probes.redis()),
        "minio": bool(probes.minio()),
        "chroma": bool(probes.chroma()),
        "celery_worker": bool(probes.celery_worker()),
        "llm_gateway": bool(probes.llm_gateway()),
    }
    metrics_registry.set_dependency_states(states)

    core_ready = states["database"] and states["redis"] and states["minio"]
    rag_ready = (
        core_ready
        and states["chroma"]
        and states["llm_gateway"]
    )
    if not core_ready:
        overall = "not_ready"
        http_status = status.HTTP_503_SERVICE_UNAVAILABLE
    elif not (rag_ready and states["celery_worker"]):
        overall = "degraded"
        http_status = status.HTTP_200_OK
    else:
        overall = "ready"
        http_status = status.HTTP_200_OK

    return JSONResponse(
        status_code=http_status,
        content={
            "status": overall,
            "core_ready": core_ready,
            "rag_ready": rag_ready,
            "checks": {name: ("up" if up else "down") for name, up in states.items()},
        },
    )


@router.get("/metrics")
def operational_metrics(
    format: Literal["prometheus", "json"] = Query(default="prometheus"),
) -> Response:
    """Expose low-cardinality operational metrics without PHI or secrets."""
    if format == "json":
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=metrics_registry.snapshot(),
        )
    return PlainTextResponse(
        content=metrics_registry.render_prometheus(),
        status_code=status.HTTP_200_OK,
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
