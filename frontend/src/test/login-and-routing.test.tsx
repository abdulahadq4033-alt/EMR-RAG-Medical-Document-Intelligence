import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/App";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Authentication and Protected Routing", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    window.history.pushState({}, "", "/");
    vi.restoreAllMocks();
  });

  it("redirects unauthenticated users to split-screen login and signs in against /auth/login", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/login")) {
        return jsonResponse({
          access_token: "test-jwt-token",
          token_type: "bearer",
          expires_in: 3600,
          user: {
            id: "u-1",
            email: "synthetic.doctor.north@emr-seed.invalid",
            status: "active",
          },
          hospital: {
            id: "h-1",
            code: "SYNTH-HOSP-A",
            name: "Synthetic General Hospital North",
          },
          roles: ["doctor"],
        });
      }
      if (url.includes("/patients")) {
        return jsonResponse({ items: [], total: 2, limit: 5, offset: 0 });
      }
      if (url.includes("/documents") || url.includes("/clinical-notes") || url.includes("/encounters") || url.includes("/processing-jobs")) {
        return jsonResponse({ items: [], total: 0, limit: 5, offset: 0 });
      }
      if (url.includes("/ai-queries")) {
        return jsonResponse([]);
      }
      if (url.includes("/ai/health")) {
        return jsonResponse({
          available: true,
          provider: "ollama",
          model_id: "medgemma:4b",
          verified: true,
        });
      }
      return jsonResponse({});
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    expect(await screen.findByText("Clinician Sign In")).toBeInTheDocument();
    expect(
      screen.getByText(/Calm, verifiable intelligence for clinical records/i)
    ).toBeInTheDocument();

    const user = userEvent.setup();
    await user.type(
      screen.getByLabelText(/Clinician Email/i),
      "synthetic.doctor.north@emr-seed.invalid"
    );
    await user.type(screen.getByLabelText(/Password/i), "SyntheticPass123!");
    await user.click(screen.getByRole("button", { name: /Sign in to Workspace/i }));

    await waitFor(() => {
      expect(screen.getByText(/Welcome back, Doctor North/i)).toBeInTheDocument();
    });

    expect(screen.getAllByText("SYNTH-HOSP-A").length).toBeGreaterThan(0);
    expect(window.sessionStorage.getItem("emr_rag_access_token")).toBe(
      "test-jwt-token"
    );
  });
});
