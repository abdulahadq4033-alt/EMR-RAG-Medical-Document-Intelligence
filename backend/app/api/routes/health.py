"""Liveness and readiness endpoints without exposing secrets or internals."""

from collections.abc import Callable

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings
from app.database.connection import check_database_health

router = APIRouter(prefix="/health", tags=["health"])


def get_db_health_checker() -> Callable[[], bool]:
    """Dependency returning the callable used to probe database readiness."""
    return check_database_health


@router.get("/live", status_code=status.HTTP_200_OK)
def liveness(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Report process liveness."""
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
    }


@router.get("/ready")
def readiness(
    db_check: Callable[[], bool] = Depends(get_db_health_checker),
) -> JSONResponse:
    """Report dependency readiness without leaking connection details."""
    db_up = db_check()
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
