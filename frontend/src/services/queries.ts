import { apiRequest } from "@/services/api-client";
import type {
  AiHealthStatus,
  AiQueryHistoryItem,
  PatientQueryResponse,
} from "@/types/api";

export async function fetchAiHealth(): Promise<AiHealthStatus> {
  return apiRequest<AiHealthStatus>("/ai/health", { method: "GET" });
}

export async function submitPatientQuery(params: {
  patientId: string;
  question: string;
  includeStructuredRecords?: boolean;
  topK?: number;
  signal?: AbortSignal;
}): Promise<PatientQueryResponse> {
  return apiRequest<PatientQueryResponse>(
    `/patients/${params.patientId}/queries`,
    {
      method: "POST",
      signal: params.signal,
      body: JSON.stringify({
        question: params.question,
        include_structured_records: params.includeStructuredRecords ?? true,
        top_k: params.topK ?? 8,
      }),
    }
  );
}

export async function getAiQueryResult(
  queryId: string
): Promise<PatientQueryResponse> {
  return apiRequest<PatientQueryResponse>(`/ai-queries/${queryId}`, {
    method: "GET",
  });
}

export async function listAiQueries(params: {
  patientId?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<AiQueryHistoryItem[]> {
  const qs = new URLSearchParams();
  if (params.patientId) qs.set("patient_id", params.patientId);
  qs.set("limit", String(params.limit ?? 30));
  qs.set("offset", String(params.offset ?? 0));
  return apiRequest<AiQueryHistoryItem[]>(`/ai-queries?${qs.toString()}`, {
    method: "GET",
  });
}
