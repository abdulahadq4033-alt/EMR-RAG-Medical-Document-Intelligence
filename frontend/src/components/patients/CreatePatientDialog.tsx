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
import { createPatient } from "@/services/patients";
import type { Patient } from "@/types/api";

const createPatientSchema = z.object({
  medical_record_number: z
    .string()
    .trim()
    .min(2, "MRN must be at least 2 characters.")
    .max(64, "MRN must be 64 characters or fewer."),
  first_name: z
    .string()
    .trim()
    .min(1, "First name is required.")
    .max(120, "First name is too long."),
  last_name: z
    .string()
    .trim()
    .min(1, "Last name is required.")
    .max(120, "Last name is too long."),
  date_of_birth: z
    .string()
    .min(1, "Date of birth is required.")
    .regex(/^\d{4}-\d{2}-\d{2}$/, "Use YYYY-MM-DD date format."),
  sex: z.enum(["female", "male", "other", "unknown"]),
});

type CreatePatientValues = z.infer<typeof createPatientSchema>;

interface CreatePatientDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (patient: Patient) => void;
}

export function CreatePatientDialog({
  open,
  onOpenChange,
  onCreated,
}: CreatePatientDialogProps) {
  const [submitError, setSubmitError] = useState<unknown>(null);

  const {
    register,
    control,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<CreatePatientValues>({
    resolver: zodResolver(createPatientSchema),
    defaultValues: {
      medical_record_number: "",
      first_name: "",
      last_name: "",
      date_of_birth: "",
      sex: "unknown",
    },
  });

  const handleClose = (nextOpen: boolean) => {
    if (!nextOpen) {
      setSubmitError(null);
      reset();
    }
    onOpenChange(nextOpen);
  };

  const onSubmit = async (values: CreatePatientValues) => {
    setSubmitError(null);
    try {
      const created = await createPatient(values);
      toast.success(
        `Registered synthetic patient ${created.first_name} ${created.last_name} (${created.medical_record_number}).`
      );
      reset();
      onOpenChange(false);
      onCreated(created);
    } catch (err) {
      setSubmitError(err);
    }
  };

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Register Synthetic Patient</DialogTitle>
          <DialogDescription>
            Creates a tenant-scoped synthetic patient record in PostgreSQL. Do not
            enter real patient-identifying PHI.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4" noValidate>
          <ErrorBanner error={submitError} title="Could not create patient" />

          <div className="space-y-1.5">
            <Label htmlFor="mrn">Medical Record Number (MRN)</Label>
            <Input
              id="mrn"
              placeholder="SYNTH-MRN-1004"
              {...register("medical_record_number")}
            />
            {errors.medical_record_number && (
              <p className="text-xs text-status-error">
                {errors.medical_record_number.message}
              </p>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="first_name">First Name</Label>
              <Input
                id="first_name"
                placeholder="Aoi"
                {...register("first_name")}
              />
              {errors.first_name && (
                <p className="text-xs text-status-error">
                  {errors.first_name.message}
                </p>
              )}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="last_name">Last Name</Label>
              <Input
                id="last_name"
                placeholder="Takahashi"
                {...register("last_name")}
              />
              {errors.last_name && (
                <p className="text-xs text-status-error">
                  {errors.last_name.message}
                </p>
              )}
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="dob">Date of Birth</Label>
              <Input id="dob" type="date" {...register("date_of_birth")} />
              {errors.date_of_birth && (
                <p className="text-xs text-status-error">
                  {errors.date_of_birth.message}
                </p>
              )}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="sex">Sex</Label>
              <Controller
                name="sex"
                control={control}
                render={({ field }) => (
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="sex">
                      <SelectValue placeholder="Select sex" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="female">Female</SelectItem>
                      <SelectItem value="male">Male</SelectItem>
                      <SelectItem value="other">Other</SelectItem>
                      <SelectItem value="unknown">Unknown</SelectItem>
                    </SelectContent>
                  </Select>
                )}
              />
              {errors.sex && (
                <p className="text-xs text-status-error">{errors.sex.message}</p>
              )}
            </div>
          </div>

          <DialogFooter className="pt-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => handleClose(false)}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? "Saving…" : "Create Patient"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
