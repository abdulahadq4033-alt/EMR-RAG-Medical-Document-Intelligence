import { apiRequest } from "@/services/api-client";
import type {
  ClinicalNote,
  ClinicalNoteCreatePayload,
  ClinicalNoteUpdatePayload,
  Encounter,
  EncounterCreatePayload,
  PaginatedResponse,
  Patient,
  PatientCreatePayload,
  PatientTimeline,
  PatientUpdatePayload,
} from "@/types/api";

export async function listPatients(params: {
  search?: string;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
} = {}): Promise<PaginatedResponse<Patient>> {
  const qs = new URLSearchParams();
  if (params.search) qs.set("search", params.search);
  qs.set("limit", String(params.limit ?? 20));
  qs.set("offset", String(params.offset ?? 0));
  return apiRequest<PaginatedResponse<Patient>>(`/patients?${qs.toString()}`, {
    method: "GET",
    signal: params.signal,
  });
}

export async function createPatient(
  payload: PatientCreatePayload
): Promise<Patient> {
  return apiRequest<Patient>("/patients", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getPatient(
  patientId: string,
  signal?: AbortSignal
): Promise<Patient> {
  return apiRequest<Patient>(`/patients/${patientId}`, {
    method: "GET",
    signal,
  });
}

export async function updatePatient(
  patientId: string,
  payload: PatientUpdatePayload
): Promise<Patient> {
  return apiRequest<Patient>(`/patients/${patientId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function createPatientEncounter(
  patientId: string,
  payload: EncounterCreatePayload
): Promise<Encounter> {
  return apiRequest<Encounter>(`/patients/${patientId}/encounters`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getPatientTimeline(
  patientId: string,
  signal?: AbortSignal
): Promise<PatientTimeline> {
  return apiRequest<PatientTimeline>(`/patients/${patientId}/timeline`, {
    method: "GET",
    signal,
  });
}

export async function listPatientEncounters(
  patientId: string,
  limit = 20,
  offset = 0
): Promise<PaginatedResponse<Encounter>> {
  return apiRequest<PaginatedResponse<Encounter>>(
    `/patients/${patientId}/encounters?limit=${limit}&offset=${offset}`,
    { method: "GET" }
  );
}

export async function listAllEncounters(
  limit = 20,
  offset = 0
): Promise<PaginatedResponse<Encounter>> {
  return apiRequest<PaginatedResponse<Encounter>>(
    `/encounters?limit=${limit}&offset=${offset}`,
    { method: "GET" }
  );
}

export async function listPatientClinicalNotes(
  patientId: string,
  limit = 20,
  offset = 0
): Promise<PaginatedResponse<ClinicalNote>> {
  return apiRequest<PaginatedResponse<ClinicalNote>>(
    `/patients/${patientId}/clinical-notes?limit=${limit}&offset=${offset}`,
    { method: "GET" }
  );
}

export async function listAllClinicalNotes(
  limit = 20,
  offset = 0
): Promise<PaginatedResponse<ClinicalNote>> {
  return apiRequest<PaginatedResponse<ClinicalNote>>(
    `/clinical-notes?limit=${limit}&offset=${offset}`,
    { method: "GET" }
  );
}

export async function createPatientClinicalNote(
  patientId: string,
  payload: ClinicalNoteCreatePayload
): Promise<ClinicalNote> {
  return apiRequest<ClinicalNote>(`/patients/${patientId}/clinical-notes`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateClinicalNote(
  noteId: string,
  payload: ClinicalNoteUpdatePayload
): Promise<ClinicalNote> {
  return apiRequest<ClinicalNote>(`/clinical-notes/${noteId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}
