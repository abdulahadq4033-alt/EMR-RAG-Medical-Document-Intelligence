import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  ArrowRight,
  FileText,
  Sparkles,
  Stethoscope,
  Users,
} from "lucide-react";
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
import { useAuth } from "@/context/AuthContext";
import {
  describeAiModelStatus,
  extractDoctorGreetingName,
  formatDateTime,
  formatShortDate,
  isAiModelReady,
} from "@/lib/utils";
import {
  listHospitalDocuments,
  listProcessingJobs,
} from "@/services/documents";
import {
  listAllClinicalNotes,
  listAllEncounters,
  listPatients,
} from "@/services/patients";
import { fetchAiHealth, listAiQueries } from "@/services/queries";
import type {
  AiHealthStatus,
  AiQueryHistoryItem,
  ClinicalNote,
  Patient,
  ProcessingJob,
} from "@/types/api";

export function OverviewPage() {
  const { session } = useAuth();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const [patientTotal, setPatientTotal] = useState(0);
  const [documentTotal, setDocumentTotal] = useState(0);
  const [noteTotal, setNoteTotal] = useState(0);
  const [encounterTotal, setEncounterTotal] = useState(0);

  const [recentPatients, setRecentPatients] = useState<Patient[]>([]);
  const [recentNotes, setRecentNotes] = useState<ClinicalNote[]>([]);
  const [recentJobs, setRecentJobs] = useState<ProcessingJob[]>([]);
  const [recentQueries, setRecentQueries] = useState<AiQueryHistoryItem[]>([]);
  const [aiHealth, setAiHealth] = useState<AiHealthStatus | null>(null);

  const loadOverview = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const [
        patientsRes,
        docsRes,
        notesRes,
        encountersRes,
        jobsRes,
        queriesRes,
        healthRes,
      ] = await Promise.all([
        listPatients({ limit: 5, offset: 0, signal }),
        listHospitalDocuments(5, 0),
        listAllClinicalNotes(5, 0),
        listAllEncounters(5, 0),
        listProcessingJobs(5, 0),
        listAiQueries({ limit: 5 }),
        fetchAiHealth().catch(() => null),
      ]);

      setPatientTotal(patientsRes.total);
      setRecentPatients(patientsRes.items);
      setDocumentTotal(docsRes.total);
      setNoteTotal(notesRes.total);
      setRecentNotes(notesRes.items);
      setEncounterTotal(encountersRes.total);
      setRecentJobs(jobsRes.items);
      setRecentQueries(queriesRes);
      setAiHealth(healthRes);
    } catch (err) {
      if ((err as Error)?.name === "AbortError") return;
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadOverview(controller.signal);
    return () => controller.abort();
  }, [loadOverview]);

  const greetingName = session?.user.email
    ? extractDoctorGreetingName(session.user.email)
    : "Clinician";

  return (
    <div className="space-y-6">
      {/* Greeting Header */}
      <div className="flex flex-col gap-3 rounded-card border border-sakura-border bg-gradient-to-r from-sakura-secondary/70 via-sakura-surface to-sakura-surface p-6 shadow-washi sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Badge variant="sakura">{session?.hospital.code}</Badge>
            <span className="text-xs text-sakura-muted">
              {session?.hospital.name}
            </span>
          </div>
          <h1 className="mt-2 font-editorial text-2xl font-semibold text-sakura-text">
            Welcome back, {greetingName}
          </h1>
          <p className="mt-1 text-xs text-sakura-muted">
            Tenant-isolated clinical overview sourced live from PostgreSQL.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <Button asChild variant="outline" size="sm">
            <Link to="/patients">
              <Users className="h-3.5 w-3.5" />
              Browse Patients
            </Link>
          </Button>
          <Button asChild size="sm">
            <Link to="/assistant">
              <Sparkles className="h-3.5 w-3.5" />
              MedGemma Assistant
            </Link>
          </Button>
        </div>
      </div>

      <ErrorBanner
        error={error}
        title="Unable to load clinical overview"
        onRetry={() => void loadOverview()}
      />

      {/* KPI Metrics */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardContent className="pt-5">
            <div className="flex items-center justify-between text-xs text-sakura-muted">
              <span>Synthetic Patients</span>
              <Users className="h-4 w-4 text-sakura-dark" />
            </div>
            {loading ? (
              <Skeleton className="mt-2 h-8 w-16" />
            ) : (
              <div className="mt-2 font-editorial text-3xl font-semibold text-sakura-text">
                {patientTotal}
              </div>
            )}
            <div className="mt-1 text-[11px] text-sakura-muted">
              Active tenant registry
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-5">
            <div className="flex items-center justify-between text-xs text-sakura-muted">
              <span>Clinical PDFs</span>
              <FileText className="h-4 w-4 text-sakura-dark" />
            </div>
            {loading ? (
              <Skeleton className="mt-2 h-8 w-16" />
            ) : (
              <div className="mt-2 font-editorial text-3xl font-semibold text-sakura-text">
                {documentTotal}
              </div>
            )}
            <div className="mt-1 text-[11px] text-sakura-muted">
              Private MinIO object store
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-5">
            <div className="flex items-center justify-between text-xs text-sakura-muted">
              <span>SOAP Notes</span>
              <Stethoscope className="h-4 w-4 text-sakura-dark" />
            </div>
            {loading ? (
              <Skeleton className="mt-2 h-8 w-16" />
            ) : (
              <div className="mt-2 font-editorial text-3xl font-semibold text-sakura-text">
                {noteTotal}
              </div>
            )}
            <div className="mt-1 text-[11px] text-sakura-muted">
              {encounterTotal} total encounters
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-5">
            <div className="flex items-center justify-between text-xs text-sakura-muted">
              <span>MedGemma Gateway</span>
              <Sparkles className="h-4 w-4 text-sakura-dark" />
            </div>
            <div className="mt-2 flex items-center gap-2">
              <StatusBadge
                status={isAiModelReady(aiHealth) ? "ready" : "draft"}
                label={describeAiModelStatus(aiHealth)}
              />
              <span className="truncate font-mono text-xs text-sakura-text">
                {aiHealth?.model_id ?? "Unavailable"}
              </span>
            </div>
            <div className="mt-2 text-[11px] text-sakura-muted">
              {recentQueries.length} recent grounded queries
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Recent Activity Grids */}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <div>
              <CardTitle>Recent Patients</CardTitle>
              <CardDescription>
                Quick access to tenant patient charts.
              </CardDescription>
            </div>
            <Button asChild variant="ghost" size="sm">
              <Link to="/patients">
                View all
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent>
            {loading ? (
              <Skeleton className="h-36 w-full" />
            ) : recentPatients.length === 0 ? (
              <p className="text-xs text-sakura-muted">
                No patients registered yet in this hospital.
              </p>
            ) : (
              <div className="space-y-2.5">
                {recentPatients.map((p) => (
                  <Link
                    key={p.id}
                    to={`/patients/${p.id}`}
                    className="flex items-center justify-between rounded-control border border-sakura-border bg-sakura-bg/60 p-3 transition-colors hover:bg-sakura-secondary/40"
                  >
                    <div>
                      <div className="text-sm font-medium text-sakura-text">
                        {p.last_name}, {p.first_name}
                      </div>
                      <div className="text-[11px] text-sakura-muted">
                        MRN {p.medical_record_number} · DOB{" "}
                        {formatShortDate(p.date_of_birth)}
                      </div>
                    </div>
                    <StatusBadge status={p.status} />
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <div>
              <CardTitle>Recent SOAP Documentation</CardTitle>
              <CardDescription>
                Latest clinician-authored drafts and finalized notes.
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            {loading ? (
              <Skeleton className="h-36 w-full" />
            ) : recentNotes.length === 0 ? (
              <p className="text-xs text-sakura-muted">
                No SOAP clinical notes recorded yet.
              </p>
            ) : (
              <div className="space-y-2.5">
                {recentNotes.map((note) => (
                  <Link
                    key={note.id}
                    to={`/patients/${note.patient_id}?tab=soap`}
                    className="block rounded-control border border-sakura-border bg-sakura-bg/60 p-3 transition-colors hover:bg-sakura-secondary/40"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold uppercase text-sakura-text">
                        {note.note_type} Note
                      </span>
                      <StatusBadge status={note.status} />
                    </div>
                    <p className="mt-1 line-clamp-1 text-xs text-sakura-muted">
                      {note.assessment || note.subjective || "Draft note"}
                    </p>
                    <div className="mt-1 text-[11px] text-sakura-muted">
                      {formatDateTime(note.updated_at)}
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-sakura-dark" />
                Document Processing Queue
              </CardTitle>
              <CardDescription>
                PDF extraction and vector indexing status.
              </CardDescription>
            </div>
            <Button asChild variant="ghost" size="sm">
              <Link to="/activity">
                Monitor
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent>
            {loading ? (
              <Skeleton className="h-32 w-full" />
            ) : recentJobs.length === 0 ? (
              <p className="text-xs text-sakura-muted">
                No PDF processing jobs recorded yet.
              </p>
            ) : (
              <div className="space-y-2">
                {recentJobs.map((job) => (
                  <div
                    key={job.id}
                    className="flex items-center justify-between rounded-control border border-sakura-border bg-sakura-bg/60 px-3 py-2 text-xs"
                  >
                    <div>
                      <span className="font-mono text-sakura-text">
                        {job.id.slice(0, 8)}
                      </span>
                      <span className="ml-2 text-sakura-muted">
                        {job.job_type}
                      </span>
                    </div>
                    <StatusBadge status={job.status} />
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <div>
              <CardTitle className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-sakura-dark" />
                Recent RAG Queries
              </CardTitle>
              <CardDescription>
                Audited patient-scoped AI questions.
              </CardDescription>
            </div>
            <Button asChild variant="ghost" size="sm">
              <Link to="/assistant">
                Open Assistant
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent>
            {loading ? (
              <Skeleton className="h-32 w-full" />
            ) : recentQueries.length === 0 ? (
              <p className="text-xs text-sakura-muted">
                No RAG queries executed yet.
              </p>
            ) : (
              <div className="space-y-2">
                {recentQueries.map((q) => (
                  <Link
                    key={q.query_id}
                    to={`/assistant?patientId=${q.patient_id}&queryId=${q.query_id}`}
                    className="block rounded-control border border-sakura-border bg-sakura-bg/60 px-3 py-2 text-xs transition-colors hover:bg-sakura-secondary/40"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="line-clamp-1 font-medium text-sakura-text">
                        {q.question_text}
                      </span>
                      {q.evidence_status && (
                        <StatusBadge status={q.evidence_status} />
                      )}
                    </div>
                    <div className="mt-1 text-[11px] text-sakura-muted">
                      {formatDateTime(q.created_at)}
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
