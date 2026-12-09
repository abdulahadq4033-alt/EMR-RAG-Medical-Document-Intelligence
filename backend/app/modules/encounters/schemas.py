"""Pydantic schemas for clinical encounters."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

EncounterType = Literal["outpatient", "inpatient", "emergency", "telehealth"]
EncounterStatus = Literal["planned", "in_progress", "finished", "cancelled"]


class EncounterCreate(BaseModel):
    """Input schema for recording a clinical encounter."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    appointment_id: UUID | None = None
    provider_staff_id: UUID | None = None
    encounter_type: EncounterType = "outpatient"
    started_at: datetime
    ended_at: datetime | None = None
    chief_complaint: str | None = Field(default=None, max_length=2000)
    status: EncounterStatus = "planned"

    @model_validator(mode="after")
    def validate_time_window(self) -> "EncounterCreate":
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at cannot be earlier than started_at")
        return self


class EncounterResponse(BaseModel):
    """Serialized encounter record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hospital_id: UUID
    patient_id: UUID
    appointment_id: UUID | None
    provider_staff_id: UUID | None
    encounter_type: str
    started_at: datetime
    ended_at: datetime | None
    chief_complaint: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class EncounterListResponse(BaseModel):
    """Paginated list of patient encounters."""

    items: list[EncounterResponse]
    total: int
    limit: int
    offset: int
