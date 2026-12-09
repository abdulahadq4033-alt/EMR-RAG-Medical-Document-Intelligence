"""API dependency exports."""

from app.api.dependencies.auth import (
    AuthenticatedPrincipal,
    get_current_principal,
    require_clinical_read,
    require_clinical_write,
    require_document_upload,
)

__all__ = [
    "AuthenticatedPrincipal",
    "get_current_principal",
    "require_clinical_read",
    "require_clinical_write",
    "require_document_upload",
]
