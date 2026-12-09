import { useCallback, useEffect, useState } from "react";
import { Activity, FileText, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { StatusBadge } from "@/components/common/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDateTime } from "@/lib/utils";
import {
  listHospitalDocuments,
  listProcessingJobs,
} from "@/services/documents";
import type { DocumentItem, ProcessingJob } from "@/types/api";

const ACTIVE_STATUSES = new Set(["pending", "queued", "running"]);

export function ActivityPage() {
  const [jobs, setJobs] = useState<ProcessingJob[]>([]);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const loadActivity = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [jobsRes, docsRes] = await Promise.all([
        listProcessingJobs(30, 0),
        listHospitalDocuments(25, 0),
      ]);
      setJobs(jobsRes.items);
      setDocuments(docsRes.items);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadActivity();
  }, [loadActivity]);

  const hasActiveJobs = jobs.some((j) => ACTIVE_STATUSES.has(j.status));

  useEffect(() => {
    if (!hasActiveJobs) return;
    const timer = window.setTimeout(() => {
      void loadActivity();
    }, 3000);
    return () => window.clearTimeout(timer);
  }, [hasActiveJobs, loadActivity]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-editorial text-2xl font-semibold text-sakura-text">
            Processing Activity
          </h1>
          <p className="mt-1 text-xs text-sakura-muted">
            Monitor PDF extraction, OCR, chunking, and ChromaDB indexing jobs.
          </p>
        </div>

        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => void loadActivity()}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </Button>
      </div>

      <ErrorBanner
        error={error}
        title="Unable to load processing activity"
        onRetry={() => void loadActivity()}
      />

      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-sakura-dark" />
              Processing Jobs ({jobs.length})
            </CardTitle>
            <CardDescription>
              {hasActiveJobs
                ? "Auto-refreshing while active jobs are running…"
                : "Most recent ingestion pipeline jobs within this hospital."}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {loading && jobs.length === 0 ? (
              <Skeleton className="h-44 w-full" />
            ) : jobs.length === 0 ? (
              <p className="text-xs text-sakura-muted">
                No processing jobs recorded yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-sakura-border text-[11px] uppercase tracking-wider text-sakura-muted">
                      <th className="py-2 pr-3">Job</th>
                      <th className="py-2 pr-3">Type</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 pr-3">Attempts</th>
                      <th className="py-2">Created</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-sakura-border/70">
                    {jobs.map((job) => (
                      <tr key={job.id}>
                        <td className="py-2.5 pr-3 font-mono text-sakura-dark">
                          {job.id.slice(0, 8)}
                        </td>
                        <td className="py-2.5 pr-3">{job.job_type}</td>
                        <td className="py-2.5 pr-3">
                          <StatusBadge status={job.status} />
                          {job.error_code && (
                            <span className="ml-1.5 text-[11px] text-status-error">
                              {job.error_code}
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 pr-3">{job.attempt_count}</td>
                        <td className="py-2.5 text-sakura-muted">
                          {formatDateTime(job.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-5">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-sakura-dark" />
              Hospital Documents ({documents.length})
            </CardTitle>
            <CardDescription>
              Open any document inside its patient chart to preview PDFs and
              chunks.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2.5">
            {loading && documents.length === 0 ? (
              <Skeleton className="h-44 w-full" />
            ) : documents.length === 0 ? (
              <p className="text-xs text-sakura-muted">
                No documents uploaded yet.
              </p>
            ) : (
              documents.map((doc) => (
                <Link
                  key={doc.id}
                  to={`/patients/${doc.patient_id}?tab=documents`}
                  className="block rounded-control border border-sakura-border bg-sakura-bg/60 p-3 transition-colors hover:bg-sakura-secondary/40"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="line-clamp-1 text-xs font-semibold text-sakura-text">
                      {doc.display_name}
                    </span>
                    <StatusBadge status={doc.status} />
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-sakura-muted">
                    <Badge variant="neutral" className="capitalize">
                      {doc.document_type.replace(/_/g, " ")}
                    </Badge>
                    <span>{formatDateTime(doc.created_at)}</span>
                  </div>
                </Link>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
