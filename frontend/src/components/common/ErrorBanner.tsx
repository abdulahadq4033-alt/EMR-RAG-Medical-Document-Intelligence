import { AlertCircle, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiClientError } from "@/services/api-client";

interface ErrorBannerProps {
  error: unknown;
  title?: string;
  onRetry?: () => void;
}

export function extractErrorMessage(error: unknown): {
  message: string;
  code?: string;
  requestId?: string | null;
} {
  if (error instanceof ApiClientError) {
    return {
      message: error.message,
      code: error.code,
      requestId: error.requestId,
    };
  }
  if (error instanceof Error) {
    return { message: error.message };
  }
  return { message: "An unexpected error occurred." };
}

export function ErrorBanner({
  error,
  title = "Unable to complete request",
  onRetry,
}: ErrorBannerProps) {
  if (!error) return null;
  const info = extractErrorMessage(error);

  return (
    <div
      role="alert"
      className="flex flex-col gap-2 rounded-card border border-status-error/30 bg-status-error-bg px-4 py-3 text-sm text-status-error sm:flex-row sm:items-center sm:justify-between"
    >
      <div className="flex items-start gap-2.5">
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
        <div className="space-y-0.5">
          <div className="font-medium">{title}</div>
          <div className="text-xs opacity-90">{info.message}</div>
          {(info.code || info.requestId) && (
            <div className="text-[11px] opacity-75">
              {info.code ? `Code: ${info.code}` : ""}
              {info.code && info.requestId ? " · " : ""}
              {info.requestId ? `Request ID: ${info.requestId}` : ""}
            </div>
          )}
        </div>
      </div>
      {onRetry && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onRetry}
          className="shrink-0 border-status-error/30 bg-white text-status-error hover:bg-status-error-bg"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </Button>
      )}
    </div>
  );
}
