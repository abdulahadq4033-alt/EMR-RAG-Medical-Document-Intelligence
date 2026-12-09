import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  FileSearch,
  History,
  Loader2,
  RefreshCw,
  Send,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { CitationViewerDialog } from "@/components/assistant/CitationViewerDialog";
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
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  cn,
  describeAiModelStatus,
  formatDateTime,
  isAiModelReady,
} from "@/lib/utils";
import { listPatients } from "@/services/patients";
import {
  fetchAiHealth,
  getAiQueryResult,
  listAiQueries,
  submitPatientQuery,
} from "@/services/queries";
import type {
  AiHealthStatus,
  AiQueryHistoryItem,
  CitationItem,
  Patient,
  PatientQueryResponse,
} from "@/types/api";

const SUGGESTED_QUESTIONS = [
  "Summarize key laboratory findings, abnormal values, and cited dates in the chart.",
  "What medications, dosages, or discharge instructions appear in recent documents?",
  "Is there documented evidence of allergies, adverse reactions, or follow-up plans?",
];

export function AssistantPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialPatientId = searchParams.get("patientId") || "";
  const initialQueryId = searchParams.get("queryId") || "";

  const [patients, setPatients] = useState<Patient[]>([]);
  const [selectedPatientId, setSelectedPatientId] =
    useState<string>(initialPatientId);
  const [aiHealth, setAiHealth] = useState<AiHealthStatus | null>(null);
  const [healthError, setHealthError] = useState<unknown>(null);

  const [question, setQuestion] = useState("");
  const [includeStructured, setIncludeStructured] = useState(true);
  const [topK, setTopK] = useState("8");

  const [submitting, setSubmitting] = useState(false);
  const [queryError, setQueryError] = useState<unknown>(null);
  const [activeResult, setActiveResult] = useState<PatientQueryResponse | null>(
    null
  );
  const [history, setHistory] = useState<AiQueryHistoryItem[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [activeCitation, setActiveCitation] = useState<CitationItem | null>(
    null
  );

  const loadHealth = useCallback(async () => {
    setHealthError(null);
    try {
      const status = await fetchAiHealth();
      setAiHealth(status);
    } catch (err) {
      setHealthError(err);
      setAiHealth(null);
    }
  }, []);

  const loadHistory = useCallback(async (patientId?: string) => {
    setLoadingHistory(true);
    try {
      const items = await listAiQueries({
        patientId: patientId || undefined,
        limit: 20,
      });
      setHistory(items);
    } catch {
      // Keep previous history on transient errors
    } finally {
      setLoadingHistory(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadHealth();
    listPatients({ limit: 100, offset: 0, signal: controller.signal })
      .then((res) => {
        setPatients(res.items);
        if (!initialPatientId && res.items.length > 0) {
          setSelectedPatientId((prev) => prev || res.items[0].id);
        }
      })
      .catch(() => {
        // Handled cleanly via empty list if unreachable
      });

    if (initialQueryId) {
      getAiQueryResult(initialQueryId)
        .then((res) => {
          setActiveResult(res);
          setSelectedPatientId(res.patient_id);
        })
        .catch((err) => setQueryError(err));
    }

    return () => controller.abort();
  }, [initialPatientId, initialQueryId, loadHealth]);

  useEffect(() => {
    void loadHistory(selectedPatientId || undefined);
  }, [selectedPatientId, loadHistory]);

  const handlePatientChange = (nextId: string) => {
    setSelectedPatientId(nextId);
    setActiveResult(null);
    setQueryError(null);
    setSearchParams(nextId ? { patientId: nextId } : {}, { replace: true });
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPatientId || !question.trim()) return;

    setSubmitting(true);
    setQueryError(null);
    try {
      const res = await submitPatientQuery({
        patientId: selectedPatientId,
        question: question.trim(),
        includeStructuredRecords: includeStructured,
        topK: Number(topK) || 8,
      });
      setActiveResult(res);
      await loadHistory(selectedPatientId);
    } catch (err) {
      setQueryError(err);
    } finally {
      setSubmitting(false);
    }
  };

  const handleSelectHistory = async (item: AiQueryHistoryItem) => {
    setQueryError(null);
    try {
      const full = await getAiQueryResult(item.query_id);
      setActiveResult(full);
      setSelectedPatientId(full.patient_id);
      setQuestion(item.question_text);
    } catch (err) {
      setQueryError(err);
    }
  };

  const selectedPatient =
    patients.find((p) => p.id === selectedPatientId) ?? null;

  return (
    <div className="space-y-6">
      {/* Header & Model Gateway Status */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <h1 className="font-editorial text-2xl font-semibold text-sakura-text">
            MedGemma RAG Assistant
          </h1>
          <p className="mt-1 text-xs text-sakura-muted">
            Patient-scoped clinical question answering grounded strictly in
            authorized chunks and structured records.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {aiHealth ? (
            <div className="flex items-center gap-2 rounded-control border border-sakura-border bg-sakura-surface px-3 py-1.5 text-xs shadow-washi">
              <span
                className={cn(
                  "h-2 w-2 rounded-full",
                  isAiModelReady(aiHealth) ? "bg-status-success" : "bg-status-warning"
                )}
              />
              <span className="font-medium text-sakura-text">
                {aiHealth.provider} / {aiHealth.model_id}
              </span>
              <StatusBadge
                status={isAiModelReady(aiHealth) ? "ready" : "draft"}
                label={describeAiModelStatus(aiHealth)}
              />
            </div>
          ) : (
            <Badge variant="warning">Gateway Health Unavailable</Badge>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void loadHealth()}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Check Gateway
          </Button>
        </div>
      </div>

      <ErrorBanner error={healthError} title="Model health check failed" />

      {aiHealth && !isAiModelReady(aiHealth) && (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-card border border-status-warning/30 bg-status-warning-bg px-4 py-3 text-xs text-status-warning"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <div className="font-semibold">
              {aiHealth.available && aiHealth.model_present === false
                ? `Configured model "${aiHealth.model_id}" is not pulled in ${aiHealth.provider}.`
                : "Local MedGemma inference gateway is currently unavailable."}
            </div>
            <div className="mt-0.5 opacity-90">
              {aiHealth.verification_note ||
                "Ensure Ollama is running and the configured MedGemma model is pulled to run live grounded queries. You can still inspect previously persisted queries and citations."}
            </div>
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left Query Composer & History */}
        <div className="space-y-6 lg:col-span-5">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Sparkles className="h-4 w-4 text-sakura-dark" />
                Patient-Scoped Query
              </CardTitle>
              <CardDescription>
                Queries execute strictly within the selected patient’s authorized
                records and indexed PDFs.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleSubmit} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="assistant_patient">Target Patient</Label>
                  <Select
                    value={selectedPatientId}
                    onValueChange={handlePatientChange}
                  >
                    <SelectTrigger id="assistant_patient">
                      <SelectValue placeholder="Select a synthetic patient…" />
                    </SelectTrigger>
                    <SelectContent>
                      {patients.map((p) => (
                        <SelectItem key={p.id} value={p.id}>
                          {p.last_name}, {p.first_name} ({p.medical_record_number})
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  {selectedPatient && (
                    <div className="flex justify-end">
                      <Link
                        to={`/patients/${selectedPatient.id}`}
                        className="text-[11px] font-medium text-sakura-dark hover:underline"
                      >
                        Open {selectedPatient.first_name}’s Chart →
                      </Link>
                    </div>
                  )}
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="assistant_question">Clinical Question</Label>
                  <Textarea
                    id="assistant_question"
                    rows={4}
                    placeholder="Ask a grounded question about labs, medications, encounters, or uploaded PDFs…"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                  />
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {SUGGESTED_QUESTIONS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => setQuestion(prompt)}
                      className="rounded-md border border-sakura-border bg-sakura-bg px-2 py-1 text-left text-[11px] text-sakura-muted transition-colors hover:bg-sakura-secondary hover:text-sakura-dark"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <Label htmlFor="top_k">Top-K Chunks</Label>
                    <Select value={topK} onValueChange={setTopK}>
                      <SelectTrigger id="top_k">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="4">4 chunks</SelectItem>
                        <SelectItem value="8">8 chunks</SelectItem>
                        <SelectItem value="12">12 chunks</SelectItem>
                        <SelectItem value="16">16 chunks</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <div className="flex items-end pb-1.5">
                    <label className="flex cursor-pointer items-center gap-2 text-xs text-sakura-text">
                      <input
                        type="checkbox"
                        checked={includeStructured}
                        onChange={(e) => setIncludeStructured(e.target.checked)}
                        className="h-4 w-4 rounded border-sakura-border accent-sakura-dark"
                      />
                      Include structured EMR
                    </label>
                  </div>
                </div>

                <Button
                  type="submit"
                  className="w-full"
                  disabled={
                    submitting || !selectedPatientId || !question.trim()
                  }
                >
                  {submitting ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Retrieving & Generating…
                    </>
                  ) : (
                    <>
                      <Send className="h-4 w-4" />
                      Run Grounded Query
                    </>
                  )}
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <History className="h-4 w-4 text-sakura-dark" />
                Recent Query History
              </CardTitle>
              <CardDescription>
                Persisted audit trail of patient-scoped RAG queries.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2.5">
              {loadingHistory ? (
                <p className="text-xs text-sakura-muted">Loading history…</p>
              ) : history.length === 0 ? (
                <p className="text-xs text-sakura-muted">
                  No persisted queries for this selection yet.
                </p>
              ) : (
                history.map((item) => {
                  const isActive = activeResult?.query_id === item.query_id;
                  return (
                    <button
                      key={item.query_id}
                      type="button"
                      onClick={() => void handleSelectHistory(item)}
                      className={cn(
                        "w-full rounded-control border p-3 text-left transition-colors",
                        isActive
                          ? "border-sakura-dark bg-sakura-secondary/60"
                          : "border-sakura-border bg-sakura-bg/50 hover:bg-sakura-secondary/30"
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="line-clamp-1 text-xs font-medium text-sakura-text">
                          {item.question_text}
                        </span>
                        {item.evidence_status && (
                          <StatusBadge status={item.evidence_status} />
                        )}
                      </div>
                      <div className="mt-1 text-[11px] text-sakura-muted">
                        {formatDateTime(item.created_at)}
                      </div>
                    </button>
                  );
                })
              )}
            </CardContent>
          </Card>
        </div>

        {/* Right Grounded Response & Verified Citations */}
        <div className="space-y-6 lg:col-span-7">
          <ErrorBanner error={queryError} title="RAG query could not complete" />

          {!activeResult ? (
            <Card>
              <CardContent className="flex flex-col items-center justify-center py-16 text-center">
                <FileSearch className="h-9 w-9 text-sakura-accent" />
                <h3 className="mt-3 text-sm font-semibold text-sakura-text">
                  Evidence-Grounded Clinical Output
                </h3>
                <p className="mt-1 max-w-md text-xs text-sakura-muted">
                  Select a patient and submit a clinical question to inspect
                  MedGemma’s grounded answer, explicit limitations, verified
                  page-level citations, and structured record references.
                </p>
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={activeResult.status} />
                    <StatusBadge status={activeResult.evidence_status} />
                    {activeResult.guardrail_flags.map((flag) => (
                      <Badge key={flag} variant="warning">
                        {flag}
                      </Badge>
                    ))}
                  </div>
                  <span className="font-mono text-[11px] text-sakura-muted">
                    {activeResult.model_metadata.model_id} ·{" "}
                    {activeResult.model_metadata.prompt_version}
                  </span>
                </div>
              </CardHeader>

              <CardContent className="space-y-5">
                <div className="rounded-card border border-sakura-border bg-sakura-bg p-4">
                  <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-sakura-muted">
                    <ShieldAlert className="h-3.5 w-3.5 text-sakura-dark" />
                    Decision Support Only — Verify Against Source Records
                  </div>
                  <div className="whitespace-pre-wrap text-sm leading-relaxed text-sakura-text">
                    {activeResult.answer}
                  </div>
                </div>

                {activeResult.limitations.length > 0 && (
                  <div className="rounded-control border border-status-warning/25 bg-status-warning-bg p-3.5 text-xs text-status-warning">
                    <div className="font-semibold">Evidence Limitations</div>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4">
                      {activeResult.limitations.map((lim, idx) => (
                        <li key={idx}>{lim}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Document Citations */}
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-sakura-muted">
                      Document Citations ({activeResult.citations.length})
                    </h4>
                  </div>

                  {activeResult.citations.length === 0 ? (
                    <p className="rounded-control border border-dashed border-sakura-border p-3 text-xs text-sakura-muted">
                      No document chunk citations returned for this response.
                    </p>
                  ) : (
                    <div className="space-y-2.5">
                      {activeResult.citations.map((cit, idx) => (
                        <div
                          key={`${cit.chunk_id}-${idx}`}
                          className="rounded-control border border-sakura-border bg-sakura-surface p-3.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Badge variant="sakura">
                                Page {cit.page_number}
                              </Badge>
                              <Badge
                                variant={cit.verified ? "success" : "warning"}
                              >
                                {cit.verified ? (
                                  <>
                                    <CheckCircle2 className="h-3 w-3" />
                                    Verified Quote
                                  </>
                                ) : (
                                  "Unverified"
                                )}
                              </Badge>
                              <span className="font-mono text-[10px] text-sakura-muted">
                                Chunk {cit.chunk_id.slice(0, 8)}
                              </span>
                            </div>

                            <Button
                              type="button"
                              variant="secondary"
                              size="sm"
                              onClick={() => setActiveCitation(cit)}
                            >
                              Inspect Source PDF
                            </Button>
                          </div>

                          {cit.quote && (
                            <blockquote className="mt-2 border-l-2 border-sakura-accent pl-3 text-xs italic text-sakura-text">
                              “{cit.quote}”
                            </blockquote>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Structured References */}
                {activeResult.structured_references.length > 0 && (
                  <div className="space-y-2">
                    <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-sakura-muted">
                      <Database className="h-3.5 w-3.5 text-sakura-dark" />
                      Structured EMR References (
                      {activeResult.structured_references.length})
                    </h4>
                    <div className="flex flex-wrap gap-2">
                      {activeResult.structured_references.map((ref, idx) => (
                        <Badge
                          key={`${ref.record_id}-${idx}`}
                          variant="neutral"
                          className="font-mono text-[11px]"
                        >
                          {ref.record_type}: {ref.record_id.slice(0, 8)}
                        </Badge>
                      ))}
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      <CitationViewerDialog
        citation={activeCitation}
        onOpenChange={(open) => {
          if (!open) setActiveCitation(null);
        }}
      />
    </div>
  );
}
