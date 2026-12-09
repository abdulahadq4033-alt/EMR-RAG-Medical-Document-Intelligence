"""ORM model registry exported for application code and Alembic metadata discovery."""

from app.models.clinical import Appointment, Encounter, Patient, StaffProfile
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

__all__ = [
    "Appointment",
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
    "Role",
    "StaffProfile",
    "User",
    "UserHospitalMembership",
    "UserRole",
]
