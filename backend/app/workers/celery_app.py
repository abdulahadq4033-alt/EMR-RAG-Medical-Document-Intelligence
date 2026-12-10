"""Celery application configuration backed by Redis broker and result backend."""

import logging

from celery import Celery
from celery.signals import task_failure, task_postrun, task_prerun, task_retry

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, request_id_ctx, task_id_ctx

logger = logging.getLogger(__name__)
_TASK_CTX_TOKENS: dict[str, tuple[object, object | None]] = {}


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Create and configure the Celery application instance."""
    cfg = settings or get_settings()
    configure_logging(cfg.LOG_LEVEL)

    celery = Celery(
        "emr_intelligence",
        broker=cfg.CELERY_BROKER_URL,
        backend=cfg.CELERY_RESULT_BACKEND,
        include=["app.workers.tasks"],
    )
    celery.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        task_reject_on_worker_lost=True,
        broker_connection_retry_on_startup=True,
        broker_transport_options={
            "socket_connect_timeout": 1,
            "socket_timeout": 2,
        },
    )
    return celery


@task_prerun.connect
def _on_task_prerun(task_id: str | None = None, task=None, **_kwargs) -> None:
    if not task_id:
        return
    t_token = task_id_ctx.set(task_id)
    r_token = None
    headers = getattr(getattr(task, "request", None), "headers", None) or {}
    req_id = headers.get("X-Request-ID") if isinstance(headers, dict) else None
    if req_id:
        r_token = request_id_ctx.set(str(req_id))
    _TASK_CTX_TOKENS[task_id] = (t_token, r_token)
    logger.info(
        "Celery task started",
        extra={"task_name": getattr(task, "name", "unknown"), "task_id": task_id},
    )


@task_postrun.connect
def _on_task_postrun(
    task_id: str | None = None, task=None, state: str | None = None, **_kwargs
) -> None:
    if task_id:
        logger.info(
            "Celery task finished",
            extra={
                "task_name": getattr(task, "name", "unknown"),
                "task_id": task_id,
                "task_state": state,
            },
        )
        tokens = _TASK_CTX_TOKENS.pop(task_id, None)
        if tokens:
            t_token, r_token = tokens
            task_id_ctx.reset(t_token)  # type: ignore[arg-type]
            if r_token is not None:
                request_id_ctx.reset(r_token)  # type: ignore[arg-type]


@task_retry.connect
def _on_task_retry(request=None, reason=None, **_kwargs) -> None:
    logger.warning(
        "Celery task retry scheduled",
        extra={
            "task_name": getattr(request, "task", "unknown"),
            "task_id": getattr(request, "id", None),
            "error_type": reason.__class__.__name__ if reason else "Retry",
        },
    )


@task_failure.connect
def _on_task_failure(task_id: str | None = None, exception=None, sender=None, **_kwargs) -> None:
    logger.error(
        "Celery task failed",
        extra={
            "task_name": getattr(sender, "name", "unknown"),
            "task_id": task_id,
            "error_type": exception.__class__.__name__ if exception else "Exception",
        },
    )


celery_app = create_celery_app()
