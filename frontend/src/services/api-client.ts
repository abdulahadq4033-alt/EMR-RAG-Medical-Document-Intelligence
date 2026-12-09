import type { ApiErrorEnvelope } from "@/types/api";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "/api/v1"
).replace(/\/$/, "");

export class ApiClientError extends Error {
  status: number;
  code: string;
  requestId: string | null;
  details: Array<Record<string, unknown>>;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    requestId?: string | null;
    details?: Array<Record<string, unknown>>;
  }) {
    super(params.message);
    this.name = "ApiClientError";
    this.status = params.status;
    this.code = params.code;
    this.requestId = params.requestId ?? null;
    this.details = params.details ?? [];
  }
}

let activeToken: string | null = null;
let onUnauthorizedHandler: (() => void) | null = null;

export function setAuthToken(token: string | null): void {
  activeToken = token;
}

export function getAuthToken(): string | null {
  return activeToken;
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorizedHandler = handler;
}

function buildHeaders(extra?: HeadersInit, isJson = true): Headers {
  const headers = new Headers(extra);
  if (isJson && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (activeToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${activeToken}`);
  }
  return headers;
}

async function parseErrorResponse(response: Response): Promise<ApiClientError> {
  let code = "HTTP_ERROR";
  let message = response.statusText || "Request failed.";
  let requestId: string | null = response.headers.get("X-Request-ID");
  let details: Array<Record<string, unknown>> = [];

  try {
    const body = (await response.json()) as Partial<ApiErrorEnvelope>;
    if (body && body.error) {
      code = body.error.code || code;
      message = body.error.message || message;
      requestId = body.error.request_id ?? requestId;
      details = body.error.details ?? [];
    }
  } catch {
    // Keep HTTP fallback message
  }

  if (response.status === 401 && onUnauthorizedHandler) {
    onUnauthorizedHandler();
  }

  return new ApiClientError({
    status: response.status,
    code,
    message,
    requestId,
    details,
  });
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit & { skipJsonContentType?: boolean } = {}
): Promise<T> {
  const { skipJsonContentType, headers, ...rest } = options;
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...rest,
    headers: buildHeaders(headers, !skipJsonContentType && !(rest.body instanceof FormData)),
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export async function apiFetchBlob(
  path: string,
  signal?: AbortSignal
): Promise<Blob> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: "GET",
    headers: buildHeaders(undefined, false),
    signal,
  });

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return await response.blob();
}

export function apiUploadWithProgress<T>(
  path: string,
  formData: FormData,
  opts: {
    onProgress?: (percent: number) => void;
    signal?: AbortSignal;
  } = {}
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE_URL}${path}`);

    if (activeToken) {
      xhr.setRequestHeader("Authorization", `Bearer ${activeToken}`);
    }

    if (opts.signal) {
      if (opts.signal.aborted) {
        xhr.abort();
        reject(
          new ApiClientError({
            status: 0,
            code: "ABORTED",
            message: "Upload was cancelled.",
          })
        );
        return;
      }
      opts.signal.addEventListener("abort", () => xhr.abort(), { once: true });
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && opts.onProgress) {
        const pct = Math.min(100, Math.round((event.loaded / event.total) * 100));
        opts.onProgress(pct);
      }
    };

    xhr.onabort = () => {
      reject(
        new ApiClientError({
          status: 0,
          code: "ABORTED",
          message: "Upload was cancelled.",
        })
      );
    };

    xhr.onerror = () => {
      reject(
        new ApiClientError({
          status: 0,
          code: "NETWORK_ERROR",
          message: "Unable to reach the EMR backend server.",
        })
      );
    };

    xhr.onload = () => {
      let parsed: unknown = null;
      try {
        parsed = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        parsed = null;
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(parsed as T);
        return;
      }

      if (xhr.status === 401 && onUnauthorizedHandler) {
        onUnauthorizedHandler();
      }

      const envelope = parsed as Partial<ApiErrorEnvelope> | null;
      reject(
        new ApiClientError({
          status: xhr.status,
          code: envelope?.error?.code || "UPLOAD_FAILED",
          message: envelope?.error?.message || "Document upload failed.",
          requestId: envelope?.error?.request_id ?? null,
          details: envelope?.error?.details ?? [],
        })
      );
    };

    xhr.send(formData);
  });
}
