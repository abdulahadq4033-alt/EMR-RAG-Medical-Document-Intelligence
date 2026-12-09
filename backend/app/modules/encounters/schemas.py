"""Pydantic schemas for clinical encounters."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

EncounterType = Literal["outpatient", "inpatient", "emergency", "telehealth"]
EncounterStatus = Literal["planned", "in_progress", "finished", "cancelled"]
ClinicalNoteType = Literal["soap", "progress", "discharge", "other"]
ClinicalNoteStatus = Literal["draft", "final", "amended"]


class StructuredVitals(BaseModel):
    """Structured objective vital signs with explicit clinical units."""

    model_config = ConfigDict(extra="forbid")

    systolic_bp_mmhg: int | None = Field(default=None, ge=40, le=300)
    diastolic_bp_mmhg: int | None = Field(default=None, ge=20, le=200)
    heart_rate_bpm: int | None = Field(default=None, ge=20, le=260)
    respiratory_rate_bpm: int | None = Field(default=None, ge=4, le=80)
    temperature_c: float | None = Field(default=None, ge=30.0, le=45.0)
    spo2_percent: int | None = Field(default=None, ge=40, le=100)
    height_cm: float | None = Field(default=None, ge=20.0, le=280.0)
    weight_kg: float | None = Field(default=None, ge=0.5, le=400.0)


class ClinicalNoteCreate(BaseModel):
    """Input schema for creating a structured SOAP clinical note."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    encounter_id: UUID | None = None
    encounter_type: EncounterType = "outpatient"
    started_at: datetime | None = None
    note_type: ClinicalNoteType = "soap"
    status: Literal["draft", "final"] = "draft"
    subjective: str = Field(default="", max_length=10000)
    objective: str = Field(default="", max_length=10000)
    vitals: StructuredVitals = Field(default_factory=StructuredVitals)
    assessment: str = Field(default="", max_length=10000)
    plan: str = Field(default="", max_length=10000)

    @model_validator(mode="after")
    def validate_note_content(self) -> "ClinicalNoteCreate":
        if self.status == "final" and not (
            self.subjective.strip()
            and self.assessment.strip()
            and self.plan.strip()
        ):
            raise ValueError(
                "Finalized SOAP notes require subjective, assessment, and plan sections."
            )
        return self


class ClinicalNoteUpdate(BaseModel):
    """Input schema for updating a draft SOAP note or finalizing it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["draft", "final"] | None = None
    subjective: str | None = Field(default=None, max_length=10000)
    objective: str | None = Field(default=None, max_length=10000)
    vitals: StructuredVitals | None = None
    assessment: str | None = Field(default=None, max_length=10000)
    plan: str | None = Field(default=None, max_length=10000)


class ClinicalNoteResponse(BaseModel):
    """Serialized SOAP clinical note."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hospital_id: UUID
    patient_id: UUID
    encounter_id: UUID
    author_user_id: UUID
    note_type: str
    status: str
    subjective: str
    objective: str
    vitals_json: dict[str, object]
    assessment: str
    plan: str
    finalized_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ClinicalNoteListResponse(BaseModel):
    """Paginated list of SOAP clinical notes."""

    items: list[ClinicalNoteResponse]
    total: int
    limit: int
    offset: int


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
