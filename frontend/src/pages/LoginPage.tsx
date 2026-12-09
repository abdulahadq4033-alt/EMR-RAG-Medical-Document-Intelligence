import { useState } from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { Building2, Lock, Mail, ShieldCheck } from "lucide-react";
import { useForm } from "react-hook-form";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { z } from "zod";
import { SakuraLogo } from "@/components/brand/SakuraLogo";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/context/AuthContext";

const loginSchema = z.object({
  email: z.string().trim().email("Enter a valid clinician email address."),
  password: z.string().min(1, "Password is required."),
  hospital_code: z.string().trim().max(64).optional(),
});

type LoginFormValues = z.infer<typeof loginSchema>;

const SYNTHETIC_PROFILES = [
  {
    label: "Dr. North (SYNTH-HOSP-A)",
    email: "synthetic.doctor.north@emr-seed.invalid",
    hospitalCode: "SYNTH-HOSP-A",
  },
  {
    label: "Nurse North (SYNTH-HOSP-A)",
    email: "synthetic.nurse.north@emr-seed.invalid",
    hospitalCode: "SYNTH-HOSP-A",
  },
  {
    label: "Dr. South (SYNTH-HOSP-B)",
    email: "synthetic.doctor.south@emr-seed.invalid",
    hospitalCode: "SYNTH-HOSP-B",
  },
];

export function LoginPage() {
  const { isAuthenticated, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [submitError, setSubmitError] = useState<unknown>(null);

  const from =
    (location.state as { from?: string } | null)?.from || "/";

  const {
    register,
    handleSubmit,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: {
      email: "",
      password: "",
      hospital_code: "",
    },
  });

  if (isAuthenticated) {
    return <Navigate to={from} replace />;
  }

  const onSubmit = async (values: LoginFormValues) => {
    setSubmitError(null);
    try {
      await login({
        email: values.email,
        password: values.password,
        hospital_code: values.hospital_code || undefined,
      });
      navigate(from, { replace: true });
    } catch (err) {
      setSubmitError(err);
    }
  };

  return (
    <div className="grid min-h-screen bg-sakura-bg lg:grid-cols-2">
      {/* Left Editorial Panel — Japanese Sakura Minimalism */}
      <div className="relative hidden flex-col justify-between overflow-hidden border-r border-sakura-border bg-gradient-to-br from-sakura-secondary via-sakura-bg to-[#fdf2f5] p-12 lg:flex">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-sakura-accent/15 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-24 left-12 h-72 w-72 rounded-full bg-sakura-accent/10 blur-3xl"
        />

        <div className="relative z-10">
          <SakuraLogo />
        </div>

        <div className="relative z-10 max-w-md space-y-6">
          <Badge variant="sakura">Tenant-Isolated Clinical Workspace</Badge>
          <h1 className="font-editorial text-4xl font-semibold leading-tight tracking-tight text-sakura-text">
            Calm, verifiable intelligence for clinical records.
          </h1>
          <p className="text-sm leading-relaxed text-sakura-muted">
            Structured PostgreSQL patient charts, private MinIO PDF ingestion,
            and MedGemma retrieval grounded strictly in page-level provenance.
          </p>

          <div className="washi-divider" />

          <div className="grid gap-3 text-xs text-sakura-muted">
            <div className="flex items-center gap-2.5">
              <ShieldCheck className="h-4 w-4 text-sakura-dark" />
              <span>
                PostgreSQL Row-Level Security enforced per authenticated hospital
              </span>
            </div>
            <div className="flex items-center gap-2.5">
              <Building2 className="h-4 w-4 text-sakura-dark" />
              <span>
                Synthetic non-PHI development environment — no real patient records
              </span>
            </div>
          </div>
        </div>

        <div className="relative z-10 text-xs text-sakura-muted">
          EMR-RAG Medical Document Intelligence · Local Workstation Vertical Slice
        </div>
      </div>

      {/* Right Sign-In Form */}
      <div className="flex items-center justify-center p-6 sm:p-10">
        <div className="w-full max-w-md space-y-6">
          <div className="flex justify-center lg:hidden">
            <SakuraLogo />
          </div>

          <div className="space-y-1.5 text-center lg:text-left">
            <h2 className="font-editorial text-2xl font-semibold text-sakura-text">
              Clinician Sign In
            </h2>
            <p className="text-xs text-sakura-muted">
              Authenticate with your hospital credentials to open your tenant workspace.
            </p>
          </div>

          <Card>
            <CardContent className="pt-6">
              <form onSubmit={handleSubmit(onSubmit)} className="space-y-4" noValidate>
                <ErrorBanner error={submitError} title="Sign-in failed" />

                <div className="space-y-1.5">
                  <Label htmlFor="email">Clinician Email</Label>
                  <div className="relative">
                    <Mail className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-sakura-muted" />
                    <Input
                      id="email"
                      type="email"
                      autoComplete="email"
                      placeholder="synthetic.doctor.north@emr-seed.invalid"
                      className="pl-9"
                      {...register("email")}
                    />
                  </div>
                  {errors.email && (
                    <p className="text-xs text-status-error">{errors.email.message}</p>
                  )}
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="password">Password</Label>
                  <div className="relative">
                    <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-sakura-muted" />
                    <Input
                      id="password"
                      type="password"
                      autoComplete="current-password"
                      placeholder="Enter your configured password"
                      className="pl-9"
                      {...register("password")}
                    />
                  </div>
                  {errors.password && (
                    <p className="text-xs text-status-error">{errors.password.message}</p>
                  )}
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="hospital_code">
                    Hospital Code <span className="text-sakura-muted">(optional)</span>
                  </Label>
                  <Input
                    id="hospital_code"
                    type="text"
                    placeholder="SYNTH-HOSP-A"
                    {...register("hospital_code")}
                  />
                  {errors.hospital_code && (
                    <p className="text-xs text-status-error">
                      {errors.hospital_code.message}
                    </p>
                  )}
                </div>

                <Button
                  type="submit"
                  className="w-full"
                  disabled={isSubmitting}
                >
                  {isSubmitting ? "Signing in…" : "Sign in to Workspace"}
                </Button>
              </form>

              <div className="mt-5 space-y-2 border-t border-sakura-border pt-4">
                <div className="text-[11px] font-medium text-sakura-muted">
                  Synthetic Seed Accounts (enter your local DEV_SEED_PASSWORD):
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {SYNTHETIC_PROFILES.map((profile) => (
                    <button
                      key={profile.email}
                      type="button"
                      onClick={() => {
                        setValue("email", profile.email, { shouldValidate: true });
                        setValue("hospital_code", profile.hospitalCode);
                      }}
                      className="rounded-md border border-sakura-border bg-sakura-bg px-2 py-1 text-[11px] text-sakura-text transition-colors hover:bg-sakura-secondary hover:text-sakura-dark"
                    >
                      {profile.label}
                    </button>
                  ))}
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
