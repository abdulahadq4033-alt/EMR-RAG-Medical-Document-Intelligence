"""Pydantic schemas for hospital-scoped appointments."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

AppointmentStatus = Literal[
    "scheduled", "checked_in", "completed", "cancelled", "no_show"
]


class AppointmentCreate(BaseModel):
    """Input schema for scheduling a patient appointment."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    department_id: UUID
    provider_staff_id: UUID | None = None
    scheduled_start: datetime
    scheduled_end: datetime
    reason: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_time_window(self) -> "AppointmentCreate":
        if self.scheduled_end <= self.scheduled_start:
            raise ValueError("scheduled_end must be after scheduled_start")
        return self


class AppointmentResponse(BaseModel):
    """Serialized appointment record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hospital_id: UUID
    patient_id: UUID
    department_id: UUID
    provider_staff_id: UUID | None
    scheduled_start: datetime
    scheduled_end: datetime
    reason: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class AppointmentListResponse(BaseModel):
    """Paginated list of patient appointments."""

    items: list[AppointmentResponse]
    total: int
    limit: int
    offset: int
