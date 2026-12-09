import { apiRequest } from "@/services/api-client";
import type { AuthSession, LoginResponse } from "@/types/api";

export async function loginWithPassword(params: {
  email: string;
  password: string;
  hospital_code?: string;
}): Promise<LoginResponse> {
  return apiRequest<LoginResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

export async function fetchCurrentSession(): Promise<AuthSession> {
  return apiRequest<AuthSession>("/auth/me", { method: "GET" });
}

export async function logoutSession(): Promise<void> {
  await apiRequest<{ status: string }>("/auth/logout", { method: "POST" });
}
