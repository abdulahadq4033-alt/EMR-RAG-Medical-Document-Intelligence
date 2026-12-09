import {
  apiFetchBlob,
  apiRequest,
  apiUploadWithProgress,
} from "@/services/api-client";
import type {
  DocumentChunkItem,
  DocumentItem,
  DocumentPageItem,
  DocumentType,
  DocumentUploadResponse,
  DocumentVersion,
  PaginatedResponse,
  ProcessingJob,
} from "@/types/api";

export async function listHospitalDocuments(
  limit = 25,
  offset = 0
): Promise<PaginatedResponse<DocumentItem>> {
  return apiRequest<PaginatedResponse<DocumentItem>>(
    `/documents?limit=${limit}&offset=${offset}`,
    { method: "GET" }
  );
}

export async function listPatientDocuments(
  patientId: string,
  limit = 25,
  offset = 0
): Promise<PaginatedResponse<DocumentItem>> {
  return apiRequest<PaginatedResponse<DocumentItem>>(
    `/patients/${patientId}/documents?limit=${limit}&offset=${offset}`,
    { method: "GET" }
  );
}

export async function getDocument(documentId: string): Promise<DocumentItem> {
  return apiRequest<DocumentItem>(`/documents/${documentId}`, {
    method: "GET",
  });
}

export async function listDocumentVersions(
  documentId: string
): Promise<DocumentVersion[]> {
  return apiRequest<DocumentVersion[]>(`/documents/${documentId}/versions`, {
    method: "GET",
  });
}

export async function listDocumentVersionPages(
  versionId: string
): Promise<DocumentPageItem[]> {
  return apiRequest<DocumentPageItem[]>(
    `/document-versions/${versionId}/pages`,
    { method: "GET" }
  );
}

export async function listDocumentVersionChunks(
  versionId: string
): Promise<DocumentChunkItem[]> {
  return apiRequest<DocumentChunkItem[]>(
    `/document-versions/${versionId}/chunks`,
    { method: "GET" }
  );
}

export async function fetchDocumentVersionPdfBlob(
  versionId: string,
  signal?: AbortSignal
): Promise<Blob> {
  return apiFetchBlob(`/document-versions/${versionId}/content`, signal);
}

export async function listProcessingJobs(
  limit = 30,
  offset = 0
): Promise<PaginatedResponse<ProcessingJob>> {
  return apiRequest<PaginatedResponse<ProcessingJob>>(
    `/processing-jobs?limit=${limit}&offset=${offset}`,
    { method: "GET" }
  );
}

export async function getProcessingJob(jobId: string): Promise<ProcessingJob> {
  return apiRequest<ProcessingJob>(`/processing-jobs/${jobId}`, {
    method: "GET",
  });
}

export async function uploadPatientPdf(params: {
  patientId: string;
  file: File;
  documentType: DocumentType;
  displayName?: string;
  onProgress?: (percent: number) => void;
  signal?: AbortSignal;
}): Promise<DocumentUploadResponse> {
  const formData = new FormData();
  formData.append("file", params.file);
  formData.append("document_type", params.documentType);
  if (params.displayName?.trim()) {
    formData.append("display_name", params.displayName.trim());
  }

  return apiUploadWithProgress<DocumentUploadResponse>(
    `/patients/${params.patientId}/documents`,
    formData,
    {
      onProgress: params.onProgress,
      signal: params.signal,
    }
  );
}
