import { useEffect, useState } from "react";
import {
  Activity,
  Building2,
  LayoutDashboard,
  LogOut,
  Menu,
  Settings,
  Sparkles,
  Users,
  X,
} from "lucide-react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { SakuraLogo } from "@/components/brand/SakuraLogo";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/context/AuthContext";
import { cn, extractDoctorGreetingName } from "@/lib/utils";
import { fetchAiHealth } from "@/services/queries";
import type { AiHealthStatus } from "@/types/api";

const NAV_ITEMS = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/patients", label: "Patients", icon: Users, end: false },
  { to: "/assistant", label: "RAG Assistant", icon: Sparkles, end: false },
  { to: "/activity", label: "Processing", icon: Activity, end: false },
  { to: "/settings", label: "Settings", icon: Settings, end: false },
];

export function ClinicalShell() {
  const { session, logout } = useAuth();
  const navigate = useNavigate();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [aiHealth, setAiHealth] = useState<AiHealthStatus | null>(null);

  useEffect(() => {
    let mounted = true;
    fetchAiHealth()
      .then((res) => {
        if (mounted) setAiHealth(res);
      })
      .catch(() => {
        if (mounted) setAiHealth(null);
      });
    return () => {
      mounted = false;
    };
  }, []);

  const handleLogout = async () => {
    await logout();
    navigate("/login", { replace: true });
  };

  const clinicianName = session?.user.email
    ? extractDoctorGreetingName(session.user.email)
    : "Clinician";
  const primaryRole = session?.roles[0]?.replace(/_/g, " ") ?? "staff";

  return (
    <div className="min-h-screen bg-sakura-bg text-sakura-text">
      <div className="mx-auto flex min-h-screen max-w-[1480px]">
        {/* Desktop Sidebar */}
        <aside className="hidden w-64 shrink-0 flex-col border-r border-sakura-border bg-sakura-surface/90 lg:flex">
          <div className="flex h-16 items-center border-b border-sakura-border px-5">
            <SakuraLogo />
          </div>

          <nav aria-label="Primary navigation" className="flex-1 space-y-1 p-3">
            {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-3 rounded-control px-3 py-2 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-sakura-secondary text-sakura-dark shadow-washi"
                      : "text-sakura-muted hover:bg-sakura-secondary/50 hover:text-sakura-text"
                  )
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{label}</span>
              </NavLink>
            ))}
          </nav>

          <div className="border-t border-sakura-border p-4">
            <div className="rounded-card border border-sakura-border bg-sakura-bg p-3">
              <div className="flex items-center gap-2 text-xs font-medium text-sakura-text">
                <Building2 className="h-3.5 w-3.5 text-sakura-dark" />
                <span className="truncate">{session?.hospital.name}</span>
              </div>
              <div className="mt-1 flex items-center justify-between text-[11px] text-sakura-muted">
                <span>Tenant {session?.hospital.code}</span>
                <span className="capitalize">{primaryRole}</span>
              </div>
            </div>
          </div>
        </aside>

        {/* Mobile Nav Drawer */}
        {mobileNavOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <div
              className="fixed inset-0 bg-sakura-text/25"
              onClick={() => setMobileNavOpen(false)}
            />
            <aside className="relative z-10 flex w-64 flex-col border-r border-sakura-border bg-sakura-surface">
              <div className="flex h-16 items-center justify-between border-b border-sakura-border px-4">
                <SakuraLogo />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label="Close navigation"
                  onClick={() => setMobileNavOpen(false)}
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>
              <nav className="flex-1 space-y-1 p-3">
                {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
                  <NavLink
                    key={to}
                    to={to}
                    end={end}
                    onClick={() => setMobileNavOpen(false)}
                    className={({ isActive }) =>
                      cn(
                        "flex items-center gap-3 rounded-control px-3 py-2 text-sm font-medium transition-colors",
                        isActive
                          ? "bg-sakura-secondary text-sakura-dark"
                          : "text-sakura-muted hover:bg-sakura-secondary/50 hover:text-sakura-text"
                      )
                    }
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    <span>{label}</span>
                  </NavLink>
                ))}
              </nav>
            </aside>
          </div>
        )}

        {/* Main Content Column */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b border-sakura-border bg-sakura-surface/90 px-4 backdrop-blur-sm sm:px-6">
            <div className="flex items-center gap-3">
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Open navigation"
                className="lg:hidden"
                onClick={() => setMobileNavOpen(true)}
              >
                <Menu className="h-5 w-5" />
              </Button>
              <div className="flex items-center gap-2">
                <Badge variant="sakura">{session?.hospital.code}</Badge>
                <span className="hidden text-xs font-medium text-sakura-muted sm:inline">
                  {session?.hospital.name}
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2.5">
              <Badge
                variant={aiHealth?.available ? "success" : "warning"}
                className="hidden sm:inline-flex"
              >
                <span
                  className={cn(
                    "h-1.5 w-1.5 rounded-full",
                    aiHealth?.available ? "bg-status-success" : "bg-status-warning"
                  )}
                />
                {aiHealth
                  ? aiHealth.available
                    ? `Model Ready · ${aiHealth.model_id}`
                    : `Model Offline · ${aiHealth.model_id}`
                  : "Model Status Unknown"}
              </Badge>

              <div className="hidden text-right md:block">
                <div className="text-xs font-medium text-sakura-text">
                  {clinicianName}
                </div>
                <div className="text-[11px] text-sakura-muted">
                  {session?.user.email}
                </div>
              </div>

              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleLogout}
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Sign Out</span>
              </Button>
            </div>
          </header>

          <main className="flex-1 p-4 sm:p-6">
            <Outlet />
          </main>
        </div>
      </div>
    </div>
  );
}
