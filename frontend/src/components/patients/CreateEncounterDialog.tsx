import { useState } from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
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
import { createPatientEncounter } from "@/services/patients";
import type { Encounter } from "@/types/api";

const encounterSchema = z.object({
  encounter_type: z.enum(["outpatient", "inpatient", "emergency", "telehealth"]),
  status: z.enum(["planned", "in_progress", "finished", "cancelled"]),
  started_at: z.string().min(1, "Start date/time is required."),
  chief_complaint: z.string().trim().max(2000).optional(),
});

type EncounterValues = z.infer<typeof encounterSchema>;

interface CreateEncounterDialogProps {
  patientId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (encounter: Encounter) => void;
}

function defaultLocalDateTime(): string {
  const now = new Date();
  const offsetMs = now.getTimezoneOffset() * 60000;
  return new Date(now.getTime() - offsetMs).toISOString().slice(0, 16);
}

export function CreateEncounterDialog({
  patientId,
  open,
  onOpenChange,
  onCreated,
}: CreateEncounterDialogProps) {
  const [submitError, setSubmitError] = useState<unknown>(null);

  const {
    register,
    control,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<EncounterValues>({
    resolver: zodResolver(encounterSchema),
    defaultValues: {
      encounter_type: "outpatient",
      status: "in_progress",
      started_at: defaultLocalDateTime(),
      chief_complaint: "",
    },
  });

  const handleClose = (nextOpen: boolean) => {
    if (!nextOpen) {
      setSubmitError(null);
      reset({
        encounter_type: "outpatient",
        status: "in_progress",
        started_at: defaultLocalDateTime(),
        chief_complaint: "",
      });
    }
    onOpenChange(nextOpen);
  };

  const onSubmit = async (values: EncounterValues) => {
    setSubmitError(null);
    try {
      const created = await createPatientEncounter(patientId, {
        encounter_type: values.encounter_type,
        status: values.status,
        started_at: new Date(values.started_at).toISOString(),
        chief_complaint: values.chief_complaint || undefined,
      });
      toast.success("Recorded clinical encounter.");
      handleClose(false);
      onCreated(created);
    } catch (err) {
      setSubmitError(err);
    }
  };

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Record Clinical Encounter</DialogTitle>
          <DialogDescription>
            Log a new outpatient, inpatient, emergency, or telehealth visit.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4" noValidate>
          <ErrorBanner error={submitError} title="Unable to save encounter" />

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="encounter_type">Encounter Type</Label>
              <Controller
                name="encounter_type"
                control={control}
                render={({ field }) => (
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="encounter_type">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="outpatient">Outpatient</SelectItem>
                      <SelectItem value="inpatient">Inpatient</SelectItem>
                      <SelectItem value="emergency">Emergency</SelectItem>
                      <SelectItem value="telehealth">Telehealth</SelectItem>
                    </SelectContent>
                  </Select>
                )}
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="encounter_status">Status</Label>
              <Controller
                name="status"
                control={control}
                render={({ field }) => (
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="encounter_status">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="planned">Planned</SelectItem>
                      <SelectItem value="in_progress">In Progress</SelectItem>
                      <SelectItem value="finished">Finished</SelectItem>
                      <SelectItem value="cancelled">Cancelled</SelectItem>
                    </SelectContent>
                  </Select>
                )}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="started_at">Started At</Label>
            <Input
              id="started_at"
              type="datetime-local"
              {...register("started_at")}
            />
            {errors.started_at && (
              <p className="text-xs text-status-error">
                {errors.started_at.message}
              </p>
            )}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="chief_complaint">Chief Complaint</Label>
            <Textarea
              id="chief_complaint"
              placeholder="Reason for visit or presenting symptoms…"
              {...register("chief_complaint")}
            />
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => handleClose(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? "Saving…" : "Save Encounter"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
