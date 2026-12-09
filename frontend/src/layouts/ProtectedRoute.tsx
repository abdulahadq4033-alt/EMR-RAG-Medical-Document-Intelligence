import { Navigate, Outlet, useLocation } from "react-router-dom";
import { SakuraLogo } from "@/components/brand/SakuraLogo";
import { useAuth } from "@/context/AuthContext";

export function ProtectedRoute() {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-sakura-bg px-4">
        <SakuraLogo />
        <p className="text-xs text-sakura-muted">
          Verifying clinical session and tenant context…
        </p>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  return <Outlet />;
}
