"""Patient, appointment, and encounter REST endpoints (authorized & tenant-scoped)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import (
    AuthenticatedPrincipal,
    require_clinical_read,
    require_clinical_write,
)
from app.database.connection import get_db
from app.modules.appointments.schemas import (
    AppointmentCreate,
    AppointmentListResponse,
    AppointmentResponse,
)
from app.modules.encounters.schemas import (
    EncounterCreate,
    EncounterListResponse,
    EncounterResponse,
)
from app.modules.patients.schemas import (
    PatientCreate,
    PatientListResponse,
    PatientResponse,
    PatientTimelineResponse,
    PatientUpdate,
)
from app.services.clinical_service import ClinicalRecordService

router = APIRouter(prefix="/patients", tags=["patients"])


def get_clinical_service(db: Session = Depends(get_db)) -> ClinicalRecordService:
    """Provide the clinical record service bound to the request session."""
    return ClinicalRecordService(db)


@router.get("", response_model=PatientListResponse)
def list_patients(
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> PatientListResponse:
    items, total = service.list_patients(
        hospital_id=principal.hospital_id,
        search=search,
        limit=limit,
        offset=offset,
    )
    return PatientListResponse(
        items=[PatientResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "",
    response_model=PatientResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_patient(
    payload: PatientCreate,
    principal: AuthenticatedPrincipal = Depends(require_clinical_write),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> PatientResponse:
    patient = service.create_patient(
        hospital_id=principal.hospital_id,
        payload=payload,
    )
    return PatientResponse.model_validate(patient)


@router.get("/{patient_id}", response_model=PatientResponse)
def get_patient(
    patient_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> PatientResponse:
    patient = service.get_patient(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
    )
    return PatientResponse.model_validate(patient)


@router.patch("/{patient_id}", response_model=PatientResponse)
def update_patient(
    patient_id: UUID,
    payload: PatientUpdate,
    principal: AuthenticatedPrincipal = Depends(require_clinical_write),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> PatientResponse:
    patient = service.update_patient(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
        payload=payload,
    )
    return PatientResponse.model_validate(patient)


@router.get("/{patient_id}/timeline", response_model=PatientTimelineResponse)
def get_patient_timeline(
    patient_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> PatientTimelineResponse:
    return service.get_patient_timeline(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
    )


@router.get("/{patient_id}/appointments", response_model=AppointmentListResponse)
def list_patient_appointments(
    patient_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> AppointmentListResponse:
    items, total = service.list_appointments(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
        limit=limit,
        offset=offset,
    )
    return AppointmentListResponse(
        items=[AppointmentResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{patient_id}/appointments",
    response_model=AppointmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_patient_appointment(
    patient_id: UUID,
    payload: AppointmentCreate,
    principal: AuthenticatedPrincipal = Depends(require_clinical_write),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> AppointmentResponse:
    appointment = service.create_appointment(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
        payload=payload,
    )
    return AppointmentResponse.model_validate(appointment)


@router.get("/{patient_id}/encounters", response_model=EncounterListResponse)
def list_patient_encounters(
    patient_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(require_clinical_read),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> EncounterListResponse:
    items, total = service.list_encounters(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
        limit=limit,
        offset=offset,
    )
    return EncounterListResponse(
        items=[EncounterResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{patient_id}/encounters",
    response_model=EncounterResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_patient_encounter(
    patient_id: UUID,
    payload: EncounterCreate,
    principal: AuthenticatedPrincipal = Depends(require_clinical_write),
    service: ClinicalRecordService = Depends(get_clinical_service),
) -> EncounterResponse:
    encounter = service.create_encounter(
        hospital_id=principal.hospital_id,
        patient_id=patient_id,
        payload=payload,
    )
    return EncounterResponse.model_validate(encounter)
