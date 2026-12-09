import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "sonner";
import { AuthProvider } from "@/context/AuthContext";
import { ClinicalShell } from "@/layouts/ClinicalShell";
import { ProtectedRoute } from "@/layouts/ProtectedRoute";
import { ActivityPage } from "@/pages/ActivityPage";
import { AssistantPage } from "@/pages/AssistantPage";
import { LoginPage } from "@/pages/LoginPage";
import { OverviewPage } from "@/pages/OverviewPage";
import { PatientProfilePage } from "@/pages/PatientProfilePage";
import { PatientsPage } from "@/pages/PatientsPage";
import { SettingsPage } from "@/pages/SettingsPage";

export function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<ProtectedRoute />}>
            <Route element={<ClinicalShell />}>
              <Route path="/" element={<OverviewPage />} />
              <Route path="/patients" element={<PatientsPage />} />
              <Route
                path="/patients/:patientId"
                element={<PatientProfilePage />}
              />
              <Route path="/assistant" element={<AssistantPage />} />
              <Route path="/activity" element={<ActivityPage />} />
              <Route path="/settings" element={<SettingsPage />} />
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
      <Toaster
        position="top-right"
        toastOptions={{
          style: {
            background: "#FFFFFF",
            border: "1px solid #F0E2E6",
            color: "#30282D",
          },
        }}
      />
    </AuthProvider>
  );
}

export default App;
