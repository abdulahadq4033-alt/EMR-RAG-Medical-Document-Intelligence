import { useCallback, useEffect, useState } from "react";
import { Building2, RefreshCw, ShieldCheck, Sparkles, UserCheck } from "lucide-react";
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
import { useAuth } from "@/context/AuthContext";
import { describeAiModelStatus, isAiModelReady } from "@/lib/utils";
import { API_BASE_URL } from "@/services/api-client";
import { fetchAiHealth } from "@/services/queries";
import type { AiHealthStatus } from "@/types/api";

interface ReadinessStatus {
  status: string;
  checks: Record<string, string>;
}

export function SettingsPage() {
  const { session, canWriteClinical, canUploadDocuments } = useAuth();
  const [readiness, setReadiness] = useState<ReadinessStatus | null>(null);
  const [aiHealth, setAiHealth] = useState<AiHealthStatus | null>(null);
  const [checking, setChecking] = useState(false);

  const checkHealth = useCallback(async () => {
    setChecking(true);
    try {
      const [dbRes, aiRes] = await Promise.all([
        fetch(`${API_BASE_URL}/health/ready`, { method: "GET" })
          .then(async (resp) => (await resp.json()) as ReadinessStatus)
          .catch(() => null),
        fetchAiHealth().catch(() => null),
      ]);
      setReadiness(dbRes);
      setAiHealth(aiRes);
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-editorial text-2xl font-semibold text-sakura-text">
            Session & System Settings
          </h1>
          <p className="mt-1 text-xs text-sakura-muted">
            Verified tenant identity, role permissions, and local runtime status.
          </p>
        </div>

        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={checking}
          onClick={() => void checkHealth()}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Re-check Services
        </Button>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <UserCheck className="h-4 w-4 text-sakura-dark" />
              Authenticated Clinician Session
            </CardTitle>
            <CardDescription>
              Verified from PostgreSQL via <code>/api/v1/auth/me</code>.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-sakura-border pb-2">
              <span className="text-sakura-muted">Email</span>
              <span className="font-medium text-sakura-text">
                {session?.user.email}
              </span>
            </div>
            <div className="flex items-center justify-between border-b border-sakura-border pb-2">
              <span className="text-sakura-muted">Account Status</span>
              <StatusBadge status={session?.user.status ?? "active"} />
            </div>
            <div className="flex items-center justify-between border-b border-sakura-border pb-2">
              <span className="text-sakura-muted">Roles</span>
              <div className="flex flex-wrap justify-end gap-1">
                {(session?.roles ?? []).map((role) => (
                  <Badge key={role} variant="sakura" className="capitalize">
                    {role.replace(/_/g, " ")}
                  </Badge>
                ))}
              </div>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-sakura-muted">Permissions</span>
              <div className="flex gap-1.5">
                <Badge variant={canWriteClinical ? "success" : "neutral"}>
                  {canWriteClinical ? "Clinical Write" : "Read Only"}
                </Badge>
                <Badge variant={canUploadDocuments ? "success" : "neutral"}>
                  {canUploadDocuments ? "PDF Upload" : "No Upload"}
                </Badge>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Building2 className="h-4 w-4 text-sakura-dark" />
              Active Hospital Tenant
            </CardTitle>
            <CardDescription>
              All PostgreSQL queries and ChromaDB filters are bound to this tenant.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-sakura-border pb-2">
              <span className="text-sakura-muted">Hospital Name</span>
              <span className="font-medium text-sakura-text">
                {session?.hospital.name}
              </span>
            </div>
            <div className="flex items-center justify-between border-b border-sakura-border pb-2">
              <span className="text-sakura-muted">Hospital Code</span>
              <Badge variant="sakura">{session?.hospital.code}</Badge>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-sakura-muted">Tenant UUID</span>
              <span className="font-mono text-[11px] text-sakura-muted">
                {session?.hospital.id}
              </span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-sakura-dark" />
              Backend & MedGemma Runtime Health
            </CardTitle>
            <CardDescription>
              Live dependency status without exposing host secrets.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-sakura-border pb-2">
              <span className="text-sakura-muted">PostgreSQL Readiness</span>
              <StatusBadge
                status={readiness?.status === "ready" ? "ready" : "failed"}
                label={readiness?.checks?.database ?? "unknown"}
              />
            </div>
            <div className="flex items-center justify-between border-b border-sakura-border pb-2">
              <span className="text-sakura-muted">MedGemma Gateway</span>
              <StatusBadge
                status={isAiModelReady(aiHealth) ? "ready" : "draft"}
                label={describeAiModelStatus(aiHealth)}
              />
            </div>
            <div className="flex items-center justify-between border-b border-sakura-border pb-2">
              <span className="text-sakura-muted">Configured Model</span>
              <span className="font-mono text-sakura-text">
                {aiHealth ? `${aiHealth.provider} / ${aiHealth.model_id}` : "—"}
              </span>
            </div>
            {aiHealth?.verification_note && (
              <p className="rounded-control border border-sakura-border bg-sakura-bg p-2.5 text-[11px] text-sakura-muted">
                {aiHealth.verification_note}
              </p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-sakura-dark" />
              Clinical Safety & Architecture Boundaries
            </CardTitle>
            <CardDescription>
              Core invariants enforced across frontend and backend.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-2 text-xs text-sakura-muted">
              <li>
                • <strong className="text-sakura-text">Source of Truth:</strong>{" "}
                PostgreSQL holds all structured patients, encounters, SOAP notes,
                and document provenance with Row-Level Security.
              </li>
              <li>
                • <strong className="text-sakura-text">Vector Index:</strong>{" "}
                ChromaDB stores rebuildable chunk embeddings scoped by hospital
                and patient IDs.
              </li>
              <li>
                • <strong className="text-sakura-text">AI Separation:</strong>{" "}
                MedGemma RAG responses require verified citations and are never
                silently saved as clinician-approved SOAP notes.
              </li>
              <li>
                • <strong className="text-sakura-text">Synthetic Data Only:</strong>{" "}
                Local development workspace must never contain real PHI.
              </li>
            </ul>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
