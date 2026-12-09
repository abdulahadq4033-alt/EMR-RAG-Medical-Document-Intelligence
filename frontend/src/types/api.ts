export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    request_id: string | null;
    details: Array<Record<string, unknown>>;
  };
}

export interface AuthenticatedUserInfo {
  id: string;
  email: string;
  status: string;
}

export interface AuthenticatedHospitalInfo {
  id: string;
  code: string;
  name: string;
}

export interface AuthSession {
  user: AuthenticatedUserInfo;
  hospital: AuthenticatedHospitalInfo;
  roles: string[];
}

export interface LoginResponse extends AuthSession {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export type PatientSex = "female" | "male" | "other" | "unknown";
export type PatientStatus = "active" | "inactive" | "deceased";

export interface Patient {
  id: string;
  hospital_id: string;
  medical_record_number: string;
  first_name: string;
  last_name: string;
  date_of_birth: string;
  sex: PatientSex | string;
  status: PatientStatus | string;
  created_at: string;
  updated_at: string;
}

export interface PatientCreatePayload {
  medical_record_number: string;
  first_name: string;
  last_name: string;
  date_of_birth: string;
  sex: PatientSex;
}

export interface PatientUpdatePayload {
  first_name?: string;
  last_name?: string;
  date_of_birth?: string;
  sex?: PatientSex;
  status?: PatientStatus;
}

export interface EncounterCreatePayload {
  encounter_type: "outpatient" | "inpatient" | "emergency" | "telehealth";
  started_at: string;
  ended_at?: string | null;
  chief_complaint?: string | null;
  status: "planned" | "in_progress" | "finished" | "cancelled";
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface TimelineItem {
  item_type: "appointment" | "encounter";
  id: string;
  occurred_at: string;
  status: string;
  summary: string;
}

export interface PatientTimeline {
  patient_id: string;
  items: TimelineItem[];
}

export interface Encounter {
  id: string;
  hospital_id: string;
  patient_id: string;
  appointment_id: string | null;
  provider_staff_id: string | null;
  encounter_type: string;
  started_at: string;
  ended_at: string | null;
  chief_complaint: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface StructuredVitals {
  systolic_bp_mmhg?: number;
  diastolic_bp_mmhg?: number;
  heart_rate_bpm?: number;
  respiratory_rate_bpm?: number;
  temperature_c?: number;
  spo2_percent?: number;
  height_cm?: number;
  weight_kg?: number;
}

export interface ClinicalNote {
  id: string;
  hospital_id: string;
  patient_id: string;
  encounter_id: string;
  author_user_id: string;
  note_type: string;
  status: "draft" | "final" | "amended" | string;
  subjective: string;
  objective: string;
  vitals_json: StructuredVitals;
  assessment: string;
  plan: string;
  finalized_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ClinicalNoteCreatePayload {
  encounter_id?: string | null;
  encounter_type: "outpatient" | "inpatient" | "emergency" | "telehealth";
  started_at?: string;
  note_type: "soap" | "progress" | "discharge" | "other";
  status: "draft" | "final";
  subjective: string;
  objective: string;
  vitals: StructuredVitals;
  assessment: string;
  plan: string;
}

export interface ClinicalNoteUpdatePayload {
  status?: "draft" | "final";
  subjective?: string;
  objective?: string;
  vitals?: StructuredVitals;
  assessment?: string;
  plan?: string;
}

export type DocumentType =
  | "lab_report"
  | "prescription"
  | "discharge_summary"
  | "progress_note"
  | "imaging_report"
  | "other";

export interface DocumentItem {
  id: string;
  hospital_id: string;
  patient_id: string;
  document_type: DocumentType | string;
  display_name: string;
  status: string;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface DocumentVersion {
  id: string;
  document_id: string;
  version_number: number;
  sha256: string;
  mime_type: string;
  size_bytes: number;
  page_count: number;
  processing_status:
    | "uploading"
    | "stored"
    | "queued"
    | "processing"
    | "extracted"
    | "indexed"
    | "failed"
    | "cancelled"
    | string;
  uploaded_by: string;
  uploaded_at: string;
}

export interface DocumentUploadResponse {
  document_id: string;
  document_version_id: string;
  processing_job_id: string;
  status: string;
}

export interface ProcessingJob {
  id: string;
  document_version_id: string;
  job_type: string;
  status: "pending" | "queued" | "running" | "completed" | "failed" | "cancelled" | string;
  attempt_count: number;
  error_code: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface DocumentPageItem {
  id: string;
  document_version_id: string;
  page_number: number;
  extracted_text: string;
  extraction_method: "native_text" | "ocr" | string;
  pipeline_version: string;
  char_count: number;
  replacement_char_count: number;
  ocr_confidence: string | null;
  quality_score: string;
  quality_warnings: string[];
  extracted_at: string;
}

export interface DocumentChunkPageLink {
  document_page_id: string;
  page_number: number;
  char_offset_start: number;
  char_offset_end: number;
}

export interface DocumentChunkItem {
  id: string;
  document_version_id: string;
  chunk_index: number;
  text: string;
  text_sha256: string;
  page_start: number;
  page_end: number;
  section_heading: string | null;
  chunker_version: string;
  embedding_model_id: string | null;
  page_links: DocumentChunkPageLink[];
}

export interface AiHealthStatus {
  available: boolean;
  model_present?: boolean;
  provider: string;
  model_id: string;
  verified: boolean;
  verification_note?: string | null;
}

export interface CitationItem {
  chunk_id: string;
  document_id: string | null;
  document_version_id: string;
  page_number: number;
  quote: string;
  verified: boolean;
}

export interface StructuredReferenceItem {
  record_type: string;
  record_id: string;
}

export interface ModelMetadata {
  provider: string;
  model_id: string;
  model_revision: string;
  runtime: string;
  prompt_version: string;
  verified: boolean;
  verification_note: string | null;
}

export interface PatientQueryResponse {
  query_id: string;
  response_id: string;
  patient_id: string;
  status: "completed" | "abstained" | "failed" | string;
  evidence_status:
    | "answered"
    | "partial_evidence"
    | "conflicting_evidence"
    | "insufficient_evidence"
    | string;
  answer: string;
  limitations: string[];
  citations: CitationItem[];
  structured_references: StructuredReferenceItem[];
  model_metadata: ModelMetadata;
  guardrail_flags: string[];
}

export interface AiQueryHistoryItem {
  query_id: string;
  patient_id: string;
  task_type: string;
  question_text: string;
  created_at: string;
  status: string | null;
  evidence_status: string | null;
  answer: string | null;
}
