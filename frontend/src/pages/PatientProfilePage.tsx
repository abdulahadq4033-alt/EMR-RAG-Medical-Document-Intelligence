import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  CalendarClock,
  FileText,
  Plus,
  Sparkles,
  Stethoscope,
} from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { StatusBadge } from "@/components/common/StatusBadge";
import { CreateEncounterDialog } from "@/components/patients/CreateEncounterDialog";
import { SoapNotesPanel } from "@/components/patients/SoapNotesPanel";
import { PatientDocumentsPanel } from "@/components/documents/PatientDocumentsPanel";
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuth } from "@/context/AuthContext";
import {
  computeAgeYears,
  formatDateTime,
  formatShortDate,
} from "@/lib/utils";
import {
  getPatient,
  getPatientTimeline,
  listPatientClinicalNotes,
  listPatientEncounters,
} from "@/services/patients";
import { listPatientDocuments } from "@/services/documents";
import { listAiQueries } from "@/services/queries";
import type {
  AiQueryHistoryItem,
  ClinicalNote,
  DocumentItem,
  Encounter,
  Patient,
  PatientTimeline,
} from "@/types/api";

export function PatientProfilePage() {
  const { patientId } = useParams<{ patientId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const { canWriteClinical } = useAuth();

  const initialTab = searchParams.get("tab") || "timeline";
  const [activeTab, setActiveTab] = useState(initialTab);

  const [patient, setPatient] = useState<Patient | null>(null);
  const [timeline, setTimeline] = useState<PatientTimeline | null>(null);
  const [encounters, setEncounters] = useState<Encounter[]>([]);
  const [notes, setNotes] = useState<ClinicalNote[]>([]);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [queries, setQueries] = useState<AiQueryHistoryItem[]>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [encounterDialogOpen, setEncounterDialogOpen] = useState(false);

  const loadProfileData = useCallback(
    async (signal?: AbortSignal) => {
      if (!patientId) return;
      setLoading(true);
      setError(null);
      try {
        const [
          patientRes,
          timelineRes,
          encountersRes,
          notesRes,
          docsRes,
          queriesRes,
        ] = await Promise.all([
          getPatient(patientId, signal),
          getPatientTimeline(patientId, signal),
          listPatientEncounters(patientId, 20, 0),
          listPatientClinicalNotes(patientId, 25, 0),
          listPatientDocuments(patientId, 25, 0),
          listAiQueries({ patientId, limit: 15 }),
        ]);

        setPatient(patientRes);
        setTimeline(timelineRes);
        setEncounters(encountersRes.items);
        setNotes(notesRes.items);
        setDocuments(docsRes.items);
        setQueries(queriesRes);
      } catch (err) {
        if ((err as Error)?.name === "AbortError") return;
        setError(err);
      } finally {
        setLoading(false);
      }
    },
    [patientId]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadProfileData(controller.signal);
    return () => controller.abort();
  }, [loadProfileData]);

  const handleTabChange = (nextTab: string) => {
    setActiveTab(nextTab);
    setSearchParams({ tab: nextTab }, { replace: true });
  };

  if (loading && !patient) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-44" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-72 w-full" />
      </div>
    );
  }

  if (error && !patient) {
    return (
      <div className="space-y-4">
        <Button asChild variant="ghost" size="sm">
          <Link to="/patients">
            <ArrowLeft className="h-4 w-4" />
            Back to Patients
          </Link>
        </Button>
        <ErrorBanner
          error={error}
          title="Unable to load patient chart"
          onRetry={() => void loadProfileData()}
        />
      </div>
    );
  }

  if (!patient || !patientId) return null;

  const age = computeAgeYears(patient.date_of_birth);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Button asChild variant="ghost" size="sm">
          <Link to="/patients">
            <ArrowLeft className="h-4 w-4" />
            Patient Directory
          </Link>
        </Button>

        <div className="flex flex-wrap items-center gap-2">
          {canWriteClinical && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setEncounterDialogOpen(true)}
            >
              <Plus className="h-3.5 w-3.5" />
              Log Encounter
            </Button>
          )}
          <Button asChild size="sm">
            <Link to={`/assistant?patientId=${patient.id}`}>
              <Sparkles className="h-3.5 w-3.5" />
              Open RAG Assistant
            </Link>
          </Button>
        </div>
      </div>

      {/* Patient Demographics Header */}
      <Card>
        <CardContent className="flex flex-col gap-4 pt-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="font-editorial text-2xl font-semibold text-sakura-text">
                {patient.last_name}, {patient.first_name}
              </h1>
              <StatusBadge status={patient.status} />
              <Badge variant="sakura" className="font-mono">
                {patient.medical_record_number}
              </Badge>
            </div>
            <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-sakura-muted">
              <span>
                DOB: <strong className="text-sakura-text">{formatShortDate(patient.date_of_birth)}</strong>
                {age !== null ? ` (${age} yrs)` : ""}
              </span>
              <span className="capitalize">
                Sex: <strong className="text-sakura-text">{patient.sex}</strong>
              </span>
              <span>
                Created: <strong className="text-sakura-text">{formatShortDate(patient.created_at)}</strong>
              </span>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-3 text-center sm:min-w-[270px]">
            <div className="rounded-control border border-sakura-border bg-sakura-bg px-3 py-2">
              <div className="text-lg font-semibold text-sakura-dark">
                {encounters.length}
              </div>
              <div className="text-[11px] text-sakura-muted">Encounters</div>
            </div>
            <div className="rounded-control border border-sakura-border bg-sakura-bg px-3 py-2">
              <div className="text-lg font-semibold text-sakura-dark">
                {notes.length}
              </div>
              <div className="text-[11px] text-sakura-muted">SOAP Notes</div>
            </div>
            <div className="rounded-control border border-sakura-border bg-sakura-bg px-3 py-2">
              <div className="text-lg font-semibold text-sakura-dark">
                {documents.length}
              </div>
              <div className="text-[11px] text-sakura-muted">PDFs</div>
            </div>
          </div>
        </CardContent>
      </Card>

      <ErrorBanner
        error={error}
        title="Some chart sections could not refresh"
        onRetry={() => void loadProfileData()}
      />

      <Tabs value={activeTab} onValueChange={handleTabChange}>
        <TabsList className="flex-wrap">
          <TabsTrigger value="timeline">
            <CalendarClock className="mr-1.5 h-3.5 w-3.5" />
            Timeline & Encounters
          </TabsTrigger>
          <TabsTrigger value="soap">
            <Stethoscope className="mr-1.5 h-3.5 w-3.5" />
            SOAP Notes ({notes.length})
          </TabsTrigger>
          <TabsTrigger value="documents">
            <FileText className="mr-1.5 h-3.5 w-3.5" />
            PDF Documents ({documents.length})
          </TabsTrigger>
          <TabsTrigger value="rag">
            <Sparkles className="mr-1.5 h-3.5 w-3.5" />
            RAG History ({queries.length})
          </TabsTrigger>
        </TabsList>

        <TabsContent value="timeline" className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Chronological Timeline</CardTitle>
              <CardDescription>
                Appointments and encounters ordered most recent first.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {!timeline || timeline.items.length === 0 ? (
                <p className="text-xs text-sakura-muted">
                  No appointments or encounters recorded yet.
                </p>
              ) : (
                <ol className="space-y-3">
                  {timeline.items.map((item) => (
                    <li
                      key={`${item.item_type}-${item.id}`}
                      className="rounded-control border border-sakura-border bg-sakura-bg/60 p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <Badge variant="sakura" className="capitalize">
                          {item.item_type}
                        </Badge>
                        <StatusBadge status={item.status} />
                      </div>
                      <p className="mt-1.5 text-sm text-sakura-text">
                        {item.summary}
                      </p>
                      <div className="mt-1 text-[11px] text-sakura-muted">
                        {formatDateTime(item.occurred_at)}
                      </div>
                    </li>
                  ))}
                </ol>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0">
              <div>
                <CardTitle>Clinical Encounters</CardTitle>
                <CardDescription>
                  Structured encounter history linked to SOAP notes.
                </CardDescription>
              </div>
              {canWriteClinical && (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => setEncounterDialogOpen(true)}
                >
                  <Plus className="h-3.5 w-3.5" />
                  New
                </Button>
              )}
            </CardHeader>
            <CardContent>
              {encounters.length === 0 ? (
                <p className="text-xs text-sakura-muted">
                  No encounters recorded yet. Creating a SOAP note can also create
                  an outpatient encounter automatically.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {encounters.map((enc) => (
                    <div
                      key={enc.id}
                      className="rounded-control border border-sakura-border bg-sakura-surface p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold capitalize text-sakura-text">
                          {enc.encounter_type} Encounter
                        </span>
                        <StatusBadge status={enc.status} />
                      </div>
                      {enc.chief_complaint && (
                        <p className="mt-1 text-xs text-sakura-text">
                          {enc.chief_complaint}
                        </p>
                      )}
                      <div className="mt-1 text-[11px] text-sakura-muted">
                        Started {formatDateTime(enc.started_at)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="soap">
          <SoapNotesPanel
            patientId={patient.id}
            encounters={encounters}
            notes={notes}
            onSaved={() => loadProfileData()}
          />
        </TabsContent>

        <TabsContent value="documents">
          <PatientDocumentsPanel
            patientId={patient.id}
            documents={documents}
            onRefresh={() => loadProfileData()}
          />
        </TabsContent>

        <TabsContent value="rag">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0">
              <div>
                <CardTitle>Patient RAG Query History</CardTitle>
                <CardDescription>
                  Previous grounded MedGemma questions executed for this patient.
                </CardDescription>
              </div>
              <Button asChild size="sm" variant="secondary">
                <Link to={`/assistant?patientId=${patient.id}`}>
                  <Sparkles className="h-3.5 w-3.5" />
                  Ask Question
                </Link>
              </Button>
            </CardHeader>
            <CardContent>
              {queries.length === 0 ? (
                <p className="text-xs text-sakura-muted">
                  No RAG queries have been executed for this patient yet.
                </p>
              ) : (
                <div className="space-y-3">
                  {queries.map((q) => (
                    <div
                      key={q.query_id}
                      className="rounded-control border border-sakura-border bg-sakura-bg/60 p-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-medium text-sakura-text">
                          {q.question_text}
                        </span>
                        <div className="flex items-center gap-1.5">
                          {q.status && <StatusBadge status={q.status} />}
                          {q.evidence_status && (
                            <StatusBadge status={q.evidence_status} />
                          )}
                        </div>
                      </div>
                      {q.answer && (
                        <p className="mt-1.5 line-clamp-3 text-xs text-sakura-muted">
                          {q.answer}
                        </p>
                      )}
                      <div className="mt-2 flex items-center justify-between text-[11px] text-sakura-muted">
                        <span>{formatDateTime(q.created_at)}</span>
                        <Link
                          to={`/assistant?patientId=${patient.id}&queryId=${q.query_id}`}
                          className="font-medium text-sakura-dark hover:underline"
                        >
                          Inspect Citations →
                        </Link>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <CreateEncounterDialog
        patientId={patient.id}
        open={encounterDialogOpen}
        onOpenChange={setEncounterDialogOpen}
        onCreated={() => void loadProfileData()}
      />
    </div>
  );
}
