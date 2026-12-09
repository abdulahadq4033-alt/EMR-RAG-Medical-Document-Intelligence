import { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  ClipboardPlus,
  HeartPulse,
  Lock,
  Save,
} from "lucide-react";
import { toast } from "sonner";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useAuth } from "@/context/AuthContext";
import { cn, formatDateTime } from "@/lib/utils";
import {
  createPatientClinicalNote,
  updateClinicalNote,
} from "@/services/patients";
import type {
  ClinicalNote,
  Encounter,
  StructuredVitals,
} from "@/types/api";

interface SoapNotesPanelProps {
  patientId: string;
  encounters: Encounter[];
  notes: ClinicalNote[];
  onSaved: () => Promise<void> | void;
}

interface VitalsFormState {
  systolic_bp_mmhg: string;
  diastolic_bp_mmhg: string;
  heart_rate_bpm: string;
  respiratory_rate_bpm: string;
  temperature_c: string;
  spo2_percent: string;
  height_cm: string;
  weight_kg: string;
}

const EMPTY_VITALS: VitalsFormState = {
  systolic_bp_mmhg: "",
  diastolic_bp_mmhg: "",
  heart_rate_bpm: "",
  respiratory_rate_bpm: "",
  temperature_c: "",
  spo2_percent: "",
  height_cm: "",
  weight_kg: "",
};

function vitalsToFormState(vitals?: StructuredVitals | null): VitalsFormState {
  if (!vitals) return { ...EMPTY_VITALS };
  return {
    systolic_bp_mmhg:
      vitals.systolic_bp_mmhg != null ? String(vitals.systolic_bp_mmhg) : "",
    diastolic_bp_mmhg:
      vitals.diastolic_bp_mmhg != null ? String(vitals.diastolic_bp_mmhg) : "",
    heart_rate_bpm:
      vitals.heart_rate_bpm != null ? String(vitals.heart_rate_bpm) : "",
    respiratory_rate_bpm:
      vitals.respiratory_rate_bpm != null
        ? String(vitals.respiratory_rate_bpm)
        : "",
    temperature_c:
      vitals.temperature_c != null ? String(vitals.temperature_c) : "",
    spo2_percent:
      vitals.spo2_percent != null ? String(vitals.spo2_percent) : "",
    height_cm: vitals.height_cm != null ? String(vitals.height_cm) : "",
    weight_kg: vitals.weight_kg != null ? String(vitals.weight_kg) : "",
  };
}

function parseIntField(raw: string): number | undefined {
  const trimmed = raw.trim();
  if (!trimmed) return undefined;
  const num = Number(trimmed);
  return Number.isInteger(num) ? num : Number.NaN;
}

function parseFloatField(raw: string): number | undefined {
  const trimmed = raw.trim();
  if (!trimmed) return undefined;
  const num = Number(trimmed);
  return Number.isFinite(num) ? num : Number.NaN;
}

function buildStructuredVitals(form: VitalsFormState): {
  vitals?: StructuredVitals;
  error?: string;
} {
  const vitals: StructuredVitals = {};
  const intSpecs: Array<{
    key: keyof StructuredVitals;
    label: string;
    min: number;
    max: number;
  }> = [
    { key: "systolic_bp_mmhg", label: "Systolic BP", min: 40, max: 300 },
    { key: "diastolic_bp_mmhg", label: "Diastolic BP", min: 20, max: 200 },
    { key: "heart_rate_bpm", label: "Heart rate", min: 20, max: 260 },
    { key: "respiratory_rate_bpm", label: "Respiratory rate", min: 4, max: 80 },
    { key: "spo2_percent", label: "SpO₂", min: 40, max: 100 },
  ];

  for (const spec of intSpecs) {
    const val = parseIntField(form[spec.key]);
    if (val === undefined) continue;
    if (Number.isNaN(val) || val < spec.min || val > spec.max) {
      return {
        error: `${spec.label} must be a whole number between ${spec.min} and ${spec.max}.`,
      };
    }
    vitals[spec.key] = val;
  }

  const floatSpecs: Array<{
    key: keyof StructuredVitals;
    label: string;
    min: number;
    max: number;
  }> = [
    { key: "temperature_c", label: "Temperature (°C)", min: 30, max: 45 },
    { key: "height_cm", label: "Height (cm)", min: 20, max: 280 },
    { key: "weight_kg", label: "Weight (kg)", min: 0.5, max: 400 },
  ];

  for (const spec of floatSpecs) {
    const val = parseFloatField(form[spec.key]);
    if (val === undefined) continue;
    if (Number.isNaN(val) || val < spec.min || val > spec.max) {
      return {
        error: `${spec.label} must be between ${spec.min} and ${spec.max}.`,
      };
    }
    vitals[spec.key] = val;
  }

  return { vitals };
}

function summarizeVitals(v?: StructuredVitals): string[] {
  if (!v) return [];
  const pills: string[] = [];
  if (v.systolic_bp_mmhg != null || v.diastolic_bp_mmhg != null) {
    pills.push(`BP ${v.systolic_bp_mmhg ?? "?"}/${v.diastolic_bp_mmhg ?? "?"} mmHg`);
  }
  if (v.heart_rate_bpm != null) pills.push(`HR ${v.heart_rate_bpm} bpm`);
  if (v.temperature_c != null) pills.push(`Temp ${v.temperature_c} °C`);
  if (v.spo2_percent != null) pills.push(`SpO₂ ${v.spo2_percent}%`);
  return pills;
}

export function SoapNotesPanel({
  patientId,
  encounters,
  notes,
  onSaved,
}: SoapNotesPanelProps) {
  const { canWriteClinical } = useAuth();
  const [selectedNoteId, setSelectedNoteId] = useState<string | "new">(
    () => notes[0]?.id ?? "new"
  );

  const selectedNote =
    selectedNoteId === "new"
      ? null
      : notes.find((n) => n.id === selectedNoteId) ?? null;

  const [encounterId, setEncounterId] = useState<string>("auto");
  const [encounterType, setEncounterType] = useState<
    "outpatient" | "inpatient" | "emergency" | "telehealth"
  >("outpatient");
  const [noteType, setNoteType] = useState<
    "soap" | "progress" | "discharge" | "other"
  >("soap");
  const [subjective, setSubjective] = useState("");
  const [objective, setObjective] = useState("");
  const [assessment, setAssessment] = useState("");
  const [plan, setPlan] = useState("");
  const [vitals, setVitals] = useState<VitalsFormState>({ ...EMPTY_VITALS });

  const [validationMessage, setValidationMessage] = useState<string | null>(
    null
  );
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [savingStatus, setSavingStatus] = useState<"draft" | "final" | null>(
    null
  );
  const pendingSelectIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (selectedNoteId !== "new") {
      if (notes.some((n) => n.id === selectedNoteId)) {
        if (pendingSelectIdRef.current === selectedNoteId) {
          pendingSelectIdRef.current = null;
        }
        return;
      }
      if (pendingSelectIdRef.current === selectedNoteId) {
        return;
      }
      setSelectedNoteId(notes[0]?.id ?? "new");
    }
  }, [notes, selectedNoteId]);

  useEffect(() => {
    setValidationMessage(null);
    setSubmitError(null);
    if (selectedNote) {
      setEncounterId(selectedNote.encounter_id);
      setNoteType(
        (selectedNote.note_type as "soap" | "progress" | "discharge" | "other") ||
          "soap"
      );
      setSubjective(selectedNote.subjective);
      setObjective(selectedNote.objective);
      setAssessment(selectedNote.assessment);
      setPlan(selectedNote.plan);
      setVitals(vitalsToFormState(selectedNote.vitals_json));
    } else {
      setEncounterId("auto");
      setEncounterType("outpatient");
      setNoteType("soap");
      setSubjective("");
      setObjective("");
      setAssessment("");
      setPlan("");
      setVitals({ ...EMPTY_VITALS });
    }
  }, [selectedNote]);

  const isLocked = selectedNote?.status === "final";
  const isReadOnly = isLocked || !canWriteClinical;

  const handleSave = async (targetStatus: "draft" | "final") => {
    setValidationMessage(null);
    setSubmitError(null);

    const parsedVitals = buildStructuredVitals(vitals);
    if (parsedVitals.error) {
      setValidationMessage(parsedVitals.error);
      return;
    }

    if (
      targetStatus === "final" &&
      (!subjective.trim() || !assessment.trim() || !plan.trim())
    ) {
      setValidationMessage(
        "Finalizing a SOAP note requires Subjective, Assessment, and Plan sections."
      );
      return;
    }

    setSavingStatus(targetStatus);
    try {
      let saved: ClinicalNote;
      if (selectedNote) {
        saved = await updateClinicalNote(selectedNote.id, {
          status: targetStatus,
          subjective,
          objective,
          vitals: parsedVitals.vitals ?? {},
          assessment,
          plan,
        });
      } else {
        saved = await createPatientClinicalNote(patientId, {
          encounter_id: encounterId === "auto" ? null : encounterId,
          encounter_type: encounterType,
          note_type: noteType,
          status: targetStatus,
          subjective,
          objective,
          vitals: parsedVitals.vitals ?? {},
          assessment,
          plan,
        });
      }

      toast.success(
        targetStatus === "final"
          ? "SOAP clinical note finalized and persisted."
          : "SOAP clinical note saved as draft."
      );
      pendingSelectIdRef.current = saved.id;
      setSelectedNoteId(saved.id);
      await onSaved();
    } catch (err) {
      setSubmitError(err);
    } finally {
      setSavingStatus(null);
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Notes List Sidebar */}
      <Card className="lg:col-span-4">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <div>
            <CardTitle className="text-sm">Clinical Notes</CardTitle>
            <CardDescription>{notes.length} persisted in chart</CardDescription>
          </div>
          {canWriteClinical && (
            <Button
              type="button"
              size="sm"
              variant={selectedNoteId === "new" ? "default" : "secondary"}
              onClick={() => setSelectedNoteId("new")}
            >
              <ClipboardPlus className="h-3.5 w-3.5" />
              New Note
            </Button>
          )}
        </CardHeader>
        <CardContent className="space-y-2.5">
          {notes.length === 0 ? (
            <p className="rounded-control border border-dashed border-sakura-border bg-sakura-bg/60 p-4 text-xs text-sakura-muted">
              No SOAP notes authored yet. Use the structured form to record
              vitals and clinician notes.
            </p>
          ) : (
            notes.map((note) => {
              const active = selectedNoteId === note.id;
              const vitalPills = summarizeVitals(note.vitals_json);
              return (
                <button
                  key={note.id}
                  type="button"
                  onClick={() => setSelectedNoteId(note.id)}
                  className={cn(
                    "w-full rounded-control border p-3 text-left transition-colors",
                    active
                      ? "border-sakura-dark bg-sakura-secondary/60"
                      : "border-sakura-border bg-sakura-bg/50 hover:bg-sakura-secondary/30"
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wide text-sakura-text">
                      {note.note_type}
                    </span>
                    <StatusBadge status={note.status} />
                  </div>
                  <p className="mt-1.5 line-clamp-2 text-xs text-sakura-muted">
                    {note.assessment || note.subjective || "Draft clinical note"}
                  </p>
                  {vitalPills.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {vitalPills.map((pill) => (
                        <Badge key={pill} variant="neutral" className="text-[10px]">
                          {pill}
                        </Badge>
                      ))}
                    </div>
                  )}
                  <div className="mt-2 text-[11px] text-sakura-muted">
                    {formatDateTime(note.updated_at)}
                  </div>
                </button>
              );
            })
          )}
        </CardContent>
      </Card>

      {/* Structured SOAP & Vitals Editor */}
      <Card className="lg:col-span-8">
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>
                {selectedNote
                  ? isLocked
                    ? "Finalized SOAP Note"
                    : "Edit Draft SOAP Note"
                  : "New Structured SOAP Note"}
              </CardTitle>
              <CardDescription>
                Clinician-authored documentation persisted directly to PostgreSQL.
                AI summaries are never auto-saved as clinical notes.
              </CardDescription>
            </div>
            {selectedNote && <StatusBadge status={selectedNote.status} />}
          </div>
        </CardHeader>

        <CardContent className="space-y-5">
          {isLocked && selectedNote && (
            <div className="flex items-center gap-2 rounded-control border border-status-success/25 bg-status-success-bg px-3.5 py-2.5 text-xs text-status-success">
              <Lock className="h-4 w-4 shrink-0" />
              <span>
                Finalized on {formatDateTime(selectedNote.finalized_at)}.
                Finalized notes are immutable in PostgreSQL.
              </span>
            </div>
          )}

          {validationMessage && (
            <div
              role="alert"
              className="rounded-control border border-status-warning/30 bg-status-warning-bg px-3.5 py-2.5 text-xs text-status-warning"
            >
              {validationMessage}
            </div>
          )}

          <ErrorBanner error={submitError} title="Could not save SOAP note" />

          {/* Encounter & Note Metadata */}
          {!selectedNote && (
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="space-y-1.5 sm:col-span-1">
                <Label htmlFor="soap_note_type">Note Type</Label>
                <Select
                  value={noteType}
                  onValueChange={(v) =>
                    setNoteType(v as "soap" | "progress" | "discharge" | "other")
                  }
                  disabled={isReadOnly}
                >
                  <SelectTrigger id="soap_note_type">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="soap">SOAP Note</SelectItem>
                    <SelectItem value="progress">Progress Note</SelectItem>
                    <SelectItem value="discharge">Discharge Note</SelectItem>
                    <SelectItem value="other">Other</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-1.5 sm:col-span-1">
                <Label htmlFor="soap_encounter">Linked Encounter</Label>
                <Select
                  value={encounterId}
                  onValueChange={setEncounterId}
                  disabled={isReadOnly}
                >
                  <SelectTrigger id="soap_encounter">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="auto">
                      Create new encounter automatically
                    </SelectItem>
                    {encounters.map((enc) => (
                      <SelectItem key={enc.id} value={enc.id}>
                        {enc.encounter_type} · {formatDateTime(enc.started_at)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              {encounterId === "auto" && (
                <div className="space-y-1.5 sm:col-span-1">
                  <Label htmlFor="soap_enc_type">New Encounter Type</Label>
                  <Select
                    value={encounterType}
                    onValueChange={(v) =>
                      setEncounterType(
                        v as
                          | "outpatient"
                          | "inpatient"
                          | "emergency"
                          | "telehealth"
                      )
                    }
                    disabled={isReadOnly}
                  >
                    <SelectTrigger id="soap_enc_type">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="outpatient">Outpatient</SelectItem>
                      <SelectItem value="inpatient">Inpatient</SelectItem>
                      <SelectItem value="emergency">Emergency</SelectItem>
                      <SelectItem value="telehealth">Telehealth</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              )}
            </div>
          )}

          {/* Structured Vitals */}
          <div className="rounded-card border border-sakura-border bg-sakura-bg/70 p-4">
            <div className="mb-3 flex items-center gap-2 text-xs font-semibold text-sakura-text">
              <HeartPulse className="h-4 w-4 text-sakura-dark" />
              <span>Structured Vital Signs</span>
            </div>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="space-y-1">
                <Label htmlFor="vital_sbp">Systolic BP (mmHg)</Label>
                <Input
                  id="vital_sbp"
                  type="number"
                  inputMode="numeric"
                  placeholder="120"
                  disabled={isReadOnly}
                  value={vitals.systolic_bp_mmhg}
                  onChange={(e) =>
                    setVitals((v) => ({
                      ...v,
                      systolic_bp_mmhg: e.target.value,
                    }))
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="vital_dbp">Diastolic BP (mmHg)</Label>
                <Input
                  id="vital_dbp"
                  type="number"
                  inputMode="numeric"
                  placeholder="80"
                  disabled={isReadOnly}
                  value={vitals.diastolic_bp_mmhg}
                  onChange={(e) =>
                    setVitals((v) => ({
                      ...v,
                      diastolic_bp_mmhg: e.target.value,
                    }))
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="vital_hr">Heart Rate (bpm)</Label>
                <Input
                  id="vital_hr"
                  type="number"
                  inputMode="numeric"
                  placeholder="72"
                  disabled={isReadOnly}
                  value={vitals.heart_rate_bpm}
                  onChange={(e) =>
                    setVitals((v) => ({ ...v, heart_rate_bpm: e.target.value }))
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="vital_rr">Resp. Rate (/min)</Label>
                <Input
                  id="vital_rr"
                  type="number"
                  inputMode="numeric"
                  placeholder="16"
                  disabled={isReadOnly}
                  value={vitals.respiratory_rate_bpm}
                  onChange={(e) =>
                    setVitals((v) => ({
                      ...v,
                      respiratory_rate_bpm: e.target.value,
                    }))
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="vital_temp">Temperature (°C)</Label>
                <Input
                  id="vital_temp"
                  type="number"
                  step="0.1"
                  inputMode="decimal"
                  placeholder="36.8"
                  disabled={isReadOnly}
                  value={vitals.temperature_c}
                  onChange={(e) =>
                    setVitals((v) => ({ ...v, temperature_c: e.target.value }))
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="vital_spo2">SpO₂ (%)</Label>
                <Input
                  id="vital_spo2"
                  type="number"
                  inputMode="numeric"
                  placeholder="98"
                  disabled={isReadOnly}
                  value={vitals.spo2_percent}
                  onChange={(e) =>
                    setVitals((v) => ({ ...v, spo2_percent: e.target.value }))
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="vital_height">Height (cm)</Label>
                <Input
                  id="vital_height"
                  type="number"
                  step="0.1"
                  inputMode="decimal"
                  placeholder="170"
                  disabled={isReadOnly}
                  value={vitals.height_cm}
                  onChange={(e) =>
                    setVitals((v) => ({ ...v, height_cm: e.target.value }))
                  }
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="vital_weight">Weight (kg)</Label>
                <Input
                  id="vital_weight"
                  type="number"
                  step="0.1"
                  inputMode="decimal"
                  placeholder="65"
                  disabled={isReadOnly}
                  value={vitals.weight_kg}
                  onChange={(e) =>
                    setVitals((v) => ({ ...v, weight_kg: e.target.value }))
                  }
                />
              </div>
            </div>
          </div>

          {/* SOAP Sections */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="soap_subjective">S — Subjective</Label>
              <Textarea
                id="soap_subjective"
                rows={4}
                placeholder="Chief complaint, history of present illness, symptom timeline…"
                disabled={isReadOnly}
                value={subjective}
                onChange={(e) => setSubjective(e.target.value)}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="soap_objective">O — Objective</Label>
              <Textarea
                id="soap_objective"
                rows={4}
                placeholder="Physical exam findings, lab highlights, imaging summary…"
                disabled={isReadOnly}
                value={objective}
                onChange={(e) => setObjective(e.target.value)}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="soap_assessment">A — Assessment</Label>
              <Textarea
                id="soap_assessment"
                rows={4}
                placeholder="Clinical impression, differential diagnoses, problem list…"
                disabled={isReadOnly}
                value={assessment}
                onChange={(e) => setAssessment(e.target.value)}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="soap_plan">P — Plan</Label>
              <Textarea
                id="soap_plan"
                rows={4}
                placeholder="Medications, diagnostics, patient counseling, follow-up…"
                disabled={isReadOnly}
                value={plan}
                onChange={(e) => setPlan(e.target.value)}
              />
            </div>
          </div>

          {!isReadOnly && (
            <div className="flex flex-wrap items-center justify-end gap-2.5 border-t border-sakura-border pt-4">
              <Button
                type="button"
                variant="outline"
                disabled={savingStatus !== null}
                onClick={() => void handleSave("draft")}
              >
                <Save className="h-3.5 w-3.5" />
                {savingStatus === "draft" ? "Saving Draft…" : "Save Draft"}
              </Button>
              <Button
                type="button"
                disabled={savingStatus !== null}
                onClick={() => void handleSave("final")}
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                {savingStatus === "final" ? "Finalizing…" : "Finalize Note"}
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
