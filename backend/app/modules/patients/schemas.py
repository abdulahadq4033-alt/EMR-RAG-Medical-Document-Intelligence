"""Pydantic schemas for synthetic patients and patient timelines."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

PatientSex = Literal["female", "male", "other", "unknown"]
PatientStatus = Literal["active", "inactive", "deceased"]


class PatientCreate(BaseModel):
    """Input schema for creating a synthetic patient in the authorized hospital."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    medical_record_number: str = Field(min_length=2, max_length=64)
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    date_of_birth: date
    sex: PatientSex = "unknown"


class PatientUpdate(BaseModel):
    """Input schema for updating permitted synthetic patient fields."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = Field(default=None, min_length=1, max_length=120)
    last_name: str | None = Field(default=None, min_length=1, max_length=120)
    date_of_birth: date | None = None
    sex: PatientSex | None = None
    status: PatientStatus | None = None


class PatientResponse(BaseModel):
    """Serialized patient record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hospital_id: UUID
    medical_record_number: str
    first_name: str
    last_name: str
    date_of_birth: date
    sex: str
    status: str
    created_at: datetime
    updated_at: datetime


class PatientListResponse(BaseModel):
    """Paginated list of authorized patients."""

    items: list[PatientResponse]
    total: int
    limit: int
    offset: int


class TimelineItem(BaseModel):
    """Chronological clinical event entry."""

    item_type: Literal["appointment", "encounter"]
    id: UUID
    occurred_at: datetime
    status: str
    summary: str


class PatientTimelineResponse(BaseModel):
    """Authorized chronological timeline for a patient."""

    patient_id: UUID
    items: list[TimelineItem]
