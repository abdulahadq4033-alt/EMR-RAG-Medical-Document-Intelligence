"""ORM model registry exported for application code and Alembic metadata discovery."""

from app.models.clinical import (
    Appointment,
    ClinicalNote,
    Encounter,
    Patient,
    StaffProfile,
)
from app.models.document import (
    Document,
    DocumentChunk,
    DocumentChunkPage,
    DocumentPage,
    DocumentVersion,
    ProcessingJob,
)
from app.models.hospital import Department, Hospital
from app.models.identity import (
    Permission,
    Role,
    User,
    UserHospitalMembership,
    UserRole,
)
from app.models.rag import AiCitation, AiQuery, AiResponse, RetrievalRun

__all__ = [
    "AiCitation",
    "AiQuery",
    "AiResponse",
    "Appointment",
    "ClinicalNote",
    "Department",
    "Document",
    "DocumentChunk",
    "DocumentChunkPage",
    "DocumentPage",
    "DocumentVersion",
    "Encounter",
    "Hospital",
    "Patient",
    "Permission",
    "ProcessingJob",
    "RetrievalRun",
    "Role",
    "StaffProfile",
    "User",
    "UserHospitalMembership",
    "UserRole",
]
