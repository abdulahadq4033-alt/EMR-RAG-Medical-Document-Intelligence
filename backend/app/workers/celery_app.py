"""Celery application configuration backed by Redis broker and result backend."""

from celery import Celery

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging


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


celery_app = create_celery_app()
