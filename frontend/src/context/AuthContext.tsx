import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  setAuthToken,
  setUnauthorizedHandler,
} from "@/services/api-client";
import {
  fetchCurrentSession,
  loginWithPassword,
  logoutSession,
} from "@/services/auth";
import type { AuthSession } from "@/types/api";

const TOKEN_STORAGE_KEY = "emr_rag_access_token";

const CLINICAL_WRITE_ROLES = new Set([
  "platform_admin",
  "hospital_admin",
  "doctor",
  "nurse",
  "records_staff",
]);

const DOCUMENT_UPLOAD_ROLES = new Set([
  "platform_admin",
  "hospital_admin",
  "doctor",
  "records_staff",
]);

interface LoginInput {
  email: string;
  password: string;
  hospital_code?: string;
}

interface AuthContextValue {
  session: AuthSession | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  canWriteClinical: boolean;
  canUploadDocuments: boolean;
  hasRole: (...roles: string[]) => boolean;
  login: (input: LoginInput) => Promise<AuthSession>;
  logout: () => Promise<void>;
  refreshSession: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readStoredToken(): string | null {
  try {
    return window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeStoredToken(token: string | null): void {
  try {
    if (token) {
      window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage unavailability in restricted contexts
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(() => Boolean(readStoredToken()));

  const clearSession = useCallback(() => {
    writeStoredToken(null);
    setAuthToken(null);
    setSession(null);
  }, []);

  const refreshSession = useCallback(async () => {
    const token = readStoredToken();
    if (!token) {
      clearSession();
      setIsLoading(false);
      return;
    }
    setAuthToken(token);
    try {
      const current = await fetchCurrentSession();
      setSession(current);
    } catch {
      clearSession();
    } finally {
      setIsLoading(false);
    }
  }, [clearSession]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      clearSession();
    });
    return () => setUnauthorizedHandler(null);
  }, [clearSession]);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  const login = useCallback(async (input: LoginInput): Promise<AuthSession> => {
    const response = await loginWithPassword({
      email: input.email.trim(),
      password: input.password,
      hospital_code: input.hospital_code?.trim() || undefined,
    });
    writeStoredToken(response.access_token);
    setAuthToken(response.access_token);
    const nextSession: AuthSession = {
      user: response.user,
      hospital: response.hospital,
      roles: response.roles,
    };
    setSession(nextSession);
    setIsLoading(false);
    return nextSession;
  }, []);

  const logout = useCallback(async () => {
    try {
      await logoutSession();
    } catch {
      // Stateless logout always clears client session even if server call fails
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const value = useMemo<AuthContextValue>(() => {
    const roles = session?.roles ?? [];
    return {
      session,
      isLoading,
      isAuthenticated: Boolean(session),
      canWriteClinical: roles.some((r) => CLINICAL_WRITE_ROLES.has(r)),
      canUploadDocuments: roles.some((r) => DOCUMENT_UPLOAD_ROLES.has(r)),
      hasRole: (...targetRoles: string[]) =>
        targetRoles.some((role) => roles.includes(role)),
      login,
      logout,
      refreshSession,
    };
  }, [session, isLoading, login, logout, refreshSession]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}
