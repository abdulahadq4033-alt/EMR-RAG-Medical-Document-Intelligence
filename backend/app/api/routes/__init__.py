"""API route registrations."""

from fastapi import APIRouter

from app.api.routes.auth import router as auth_router
from app.api.routes.documents import router as documents_router
from app.api.routes.health import router as health_router
from app.api.routes.patients import router as patients_router
from app.api.routes.queries import router as queries_router
from app.api.routes.retrieval import router as retrieval_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(health_router)
api_router.include_router(patients_router)
api_router.include_router(documents_router)
api_router.include_router(retrieval_router)
api_router.include_router(queries_router)

__all__ = ["api_router"]
