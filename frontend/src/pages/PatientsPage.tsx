import { useCallback, useEffect, useState } from "react";
import { ArrowRight, Plus, Search, UserPlus, Users } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { StatusBadge } from "@/components/common/StatusBadge";
import { CreatePatientDialog } from "@/components/patients/CreatePatientDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/context/AuthContext";
import { computeAgeYears, formatShortDate } from "@/lib/utils";
import { listPatients } from "@/services/patients";
import type { Patient } from "@/types/api";

const PAGE_SIZE = 15;

export function PatientsPage() {
  const { canWriteClinical } = useAuth();
  const navigate = useNavigate();

  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [patients, setPatients] = useState<Patient[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [createOpen, setCreateOpen] = useState(false);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setOffset(0);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const loadPatients = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setError(null);
      try {
        const res = await listPatients({
          search: debouncedSearch || undefined,
          limit: PAGE_SIZE,
          offset,
          signal,
        });
        setPatients(res.items);
        setTotal(res.total);
      } catch (err) {
        if ((err as Error)?.name === "AbortError") return;
        setError(err);
      } finally {
        setLoading(false);
      }
    },
    [debouncedSearch, offset]
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadPatients(controller.signal);
    return () => controller.abort();
  }, [loadPatients]);

  const handleCreated = (created: Patient) => {
    navigate(`/patients/${created.id}`);
  };

  const canPrev = offset > 0;
  const canNext = offset + PAGE_SIZE < total;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-editorial text-2xl font-semibold text-sakura-text">
            Patient Directory
          </h1>
          <p className="mt-1 text-xs text-sakura-muted">
            Tenant-scoped synthetic patient charts stored in PostgreSQL with RLS.
          </p>
        </div>

        {canWriteClinical && (
          <Button type="button" onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" />
            New Synthetic Patient
          </Button>
        )}
      </div>

      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <CardTitle className="flex items-center gap-2 text-sm">
              <Users className="h-4 w-4 text-sakura-dark" />
              <span>Authorized Records</span>
              <Badge variant="neutral">{total} total</Badge>
            </CardTitle>

            <div className="relative w-full sm:w-80">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-sakura-muted" />
              <Input
                aria-label="Search patients by MRN or name"
                placeholder="Search by MRN or patient name…"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                className="pl-9"
              />
            </div>
          </div>
        </CardHeader>

        <CardContent className="space-y-4">
          <ErrorBanner
            error={error}
            title="Failed to load patients"
            onRetry={() => void loadPatients()}
          />

          {loading ? (
            <div className="space-y-2.5">
              {Array.from({ length: 5 }).map((_, idx) => (
                <Skeleton key={idx} className="h-14 w-full" />
              ))}
            </div>
          ) : patients.length === 0 ? (
            <div className="flex flex-col items-center justify-center rounded-card border border-dashed border-sakura-border bg-sakura-bg/60 px-6 py-12 text-center">
              <UserPlus className="h-8 w-8 text-sakura-accent" />
              <h3 className="mt-3 text-sm font-semibold text-sakura-text">
                {debouncedSearch
                  ? "No patients match your search"
                  : "No synthetic patients registered yet"}
              </h3>
              <p className="mt-1 max-w-sm text-xs text-sakura-muted">
                {debouncedSearch
                  ? "Try clearing the search query or registering a new synthetic patient."
                  : "Register a synthetic patient to begin charting SOAP notes, uploading PDFs, and running grounded RAG queries."}
              </p>
              {canWriteClinical && (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  className="mt-4"
                  onClick={() => setCreateOpen(true)}
                >
                  <Plus className="h-3.5 w-3.5" />
                  Register Synthetic Patient
                </Button>
              )}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-sakura-border text-[11px] font-medium uppercase tracking-wider text-sakura-muted">
                    <th className="py-2.5 pr-4">MRN</th>
                    <th className="py-2.5 pr-4">Patient</th>
                    <th className="py-2.5 pr-4">DOB / Age</th>
                    <th className="py-2.5 pr-4">Sex</th>
                    <th className="py-2.5 pr-4">Status</th>
                    <th className="py-2.5 text-right">Chart</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-sakura-border/70">
                  {patients.map((patient) => {
                    const age = computeAgeYears(patient.date_of_birth);
                    return (
                      <tr
                        key={patient.id}
                        className="transition-colors hover:bg-sakura-secondary/30"
                      >
                        <td className="py-3 pr-4 font-mono text-xs text-sakura-dark">
                          {patient.medical_record_number}
                        </td>
                        <td className="py-3 pr-4 font-medium text-sakura-text">
                          <Link
                            to={`/patients/${patient.id}`}
                            className="hover:text-sakura-dark hover:underline"
                          >
                            {patient.last_name}, {patient.first_name}
                          </Link>
                        </td>
                        <td className="py-3 pr-4 text-xs text-sakura-muted">
                          {formatShortDate(patient.date_of_birth)}
                          {age !== null ? ` (${age}y)` : ""}
                        </td>
                        <td className="py-3 pr-4 text-xs capitalize text-sakura-muted">
                          {patient.sex}
                        </td>
                        <td className="py-3 pr-4">
                          <StatusBadge status={patient.status} />
                        </td>
                        <td className="py-3 text-right">
                          <Button asChild variant="ghost" size="sm">
                            <Link to={`/patients/${patient.id}`}>
                              Open Chart
                              <ArrowRight className="h-3.5 w-3.5" />
                            </Link>
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {total > PAGE_SIZE && (
            <div className="flex items-center justify-between border-t border-sakura-border pt-3 text-xs text-sakura-muted">
              <span>
                Showing {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of{" "}
                {total}
              </span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!canPrev || loading}
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!canNext || loading}
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      <CreatePatientDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreated={handleCreated}
      />
    </div>
  );
}
