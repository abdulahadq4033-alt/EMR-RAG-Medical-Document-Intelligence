import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SoapNotesPanel } from "@/components/patients/SoapNotesPanel";
import { AssistantPage } from "@/pages/AssistantPage";

vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({
    canWriteClinical: true,
    canUploadDocuments: true,
    isAuthenticated: true,
    isLoading: false,
    session: {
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
    },
  }),
}));

const createClinicalNoteMock = vi.fn();
vi.mock("@/services/patients", async () => {
  const actual = await vi.importActual<typeof import("@/services/patients")>(
    "@/services/patients"
  );
  return {
    ...actual,
    createPatientClinicalNote: (...args: unknown[]) =>
      createClinicalNoteMock(...args),
    listPatients: vi.fn(async () => ({
      items: [
        {
          id: "pat-1",
          hospital_id: "h-1",
          medical_record_number: "SYNTH-1001",
          first_name: "Aoi",
          last_name: "Takahashi",
          date_of_birth: "1985-04-12",
          sex: "female",
          status: "active",
          created_at: "2026-12-01T10:00:00Z",
          updated_at: "2026-12-01T10:00:00Z",
        },
      ],
      total: 1,
      limit: 100,
      offset: 0,
    })),
  };
});

const fetchAiHealthMock = vi.fn();
const submitPatientQueryMock = vi.fn();
const listAiQueriesMock = vi.fn();

vi.mock("@/services/queries", () => ({
  fetchAiHealth: () => fetchAiHealthMock(),
  submitPatientQuery: (...args: unknown[]) => submitPatientQueryMock(...args),
  listAiQueries: (...args: unknown[]) => listAiQueriesMock(...args),
  getAiQueryResult: vi.fn(),
}));

describe("SOAP Documentation and MedGemma RAG Assistant", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("validates SOAP finalization and submits structured vitals", async () => {
    const existingNote = {
      id: "note-old",
      hospital_id: "h-1",
      patient_id: "pat-1",
      encounter_id: "enc-0",
      author_user_id: "u-1",
      note_type: "soap",
      status: "final",
      subjective: "Prior visit note.",
      objective: "Normal.",
      vitals_json: {},
      assessment: "Prior stable.",
      plan: "Continue.",
      finalized_at: "2026-12-09T10:00:00Z",
      created_at: "2026-12-09T10:00:00Z",
      updated_at: "2026-12-09T10:00:00Z",
    };
    const newNote = {
      id: "note-1",
      hospital_id: "h-1",
      patient_id: "pat-1",
      encounter_id: "enc-1",
      author_user_id: "u-1",
      note_type: "soap",
      status: "final",
      subjective: "Synthetic dry cough for 3 days.",
      objective: "Lungs clear.",
      vitals_json: { systolic_bp_mmhg: 118, heart_rate_bpm: 74 },
      assessment: "Viral upper respiratory presentation.",
      plan: "Rest and hydration.",
      finalized_at: "2026-12-10T01:00:00Z",
      created_at: "2026-12-10T01:00:00Z",
      updated_at: "2026-12-10T01:00:00Z",
    };
    createClinicalNoteMock.mockResolvedValue(newNote);

    const onSaved = vi.fn();
    const { rerender } = render(
      <SoapNotesPanel
        patientId="pat-1"
        encounters={[]}
        notes={[existingNote]}
        onSaved={onSaved}
      />
    );

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /New Note/i }));

    // Finalize without required fields shows validation alert
    await user.click(screen.getByRole("button", { name: /Finalize Note/i }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      /Finalizing a SOAP note requires Subjective, Assessment, and Plan/i
    );
    expect(createClinicalNoteMock).not.toHaveBeenCalled();

    // Fill structured vitals + SOAP fields and finalize
    await user.type(screen.getByLabelText(/Systolic BP/i), "118");
    await user.type(screen.getByLabelText(/Heart Rate/i), "74");
    await user.type(
      screen.getByLabelText(/S — Subjective/i),
      "Synthetic dry cough for 3 days."
    );
    await user.type(screen.getByLabelText(/O — Objective/i), "Lungs clear.");
    await user.type(
      screen.getByLabelText(/A — Assessment/i),
      "Viral upper respiratory presentation."
    );
    await user.type(
      screen.getByLabelText(/P — Plan/i),
      "Rest and hydration."
    );

    await user.click(screen.getByRole("button", { name: /Finalize Note/i }));

    await waitFor(() => {
      expect(createClinicalNoteMock).toHaveBeenCalledWith(
        "pat-1",
        expect.objectContaining({
          status: "final",
          vitals: { systolic_bp_mmhg: 118, heart_rate_bpm: 74 },
          subjective: "Synthetic dry cough for 3 days.",
          assessment: "Viral upper respiratory presentation.",
          plan: "Rest and hydration.",
        })
      );
    });
    expect(onSaved).toHaveBeenCalled();

    // Re-render with refreshed notes list and verify selection stays on the newly created note
    rerender(
      <SoapNotesPanel
        patientId="pat-1"
        encounters={[]}
        notes={[newNote, existingNote]}
        onSaved={onSaved}
      />
    );
    expect(screen.getByLabelText(/S — Subjective/i)).toHaveValue(
      "Synthetic dry cough for 3 days."
    );
  });

  it("shows real backend MedGemma health and renders grounded citations", async () => {
    fetchAiHealthMock.mockResolvedValue({
      available: false,
      provider: "ollama",
      model_id: "medgemma:4b",
      verified: false,
      verification_note: "Local Ollama service not running.",
    });
    listAiQueriesMock.mockResolvedValue([]);
    submitPatientQueryMock.mockResolvedValue({
      query_id: "q-1",
      response_id: "r-1",
      patient_id: "pat-1",
      status: "completed",
      evidence_status: "answered",
      answer: "Hemoglobin was recorded at 13.4 g/dL on Page 1.",
      limitations: [],
      citations: [
        {
          chunk_id: "chunk-1111-2222",
          document_id: "doc-1",
          document_version_id: "ver-1",
          page_number: 1,
          quote: "Hemoglobin: 13.4 g/dL",
          verified: true,
        },
      ],
      structured_references: [
        { record_type: "patient", record_id: "pat-1" },
      ],
      model_metadata: {
        provider: "ollama",
        model_id: "medgemma:4b",
        model_revision: "latest",
        runtime: "ollama",
        prompt_version: "v1",
        verified: true,
        verification_note: null,
      },
      guardrail_flags: [],
    });

    render(
      <MemoryRouter initialEntries={["/assistant?patientId=pat-1"]}>
        <AssistantPage />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/Local MedGemma inference gateway is currently unavailable/i)
    ).toBeInTheDocument();

    const user = userEvent.setup();
    await user.type(
      screen.getByLabelText(/Clinical Question/i),
      "What is the hemoglobin result?"
    );
    await user.click(screen.getByRole("button", { name: /Run Grounded Query/i }));

    expect(
      await screen.findByText(/Hemoglobin was recorded at 13.4 g\/dL on Page 1/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Verified Quote/i)).toBeInTheDocument();
    expect(screen.getByText(/Hemoglobin: 13.4 g\/dL/i)).toBeInTheDocument();
  });

  it("shows Model Missing warning when gateway is reachable but model_present is false", async () => {
    fetchAiHealthMock.mockResolvedValue({
      available: true,
      model_present: false,
      provider: "ollama",
      model_id: "medgemma-2-e4b-unverified",
      verified: false,
      verification_note: "MedGemma model is not pulled locally.",
    });
    listAiQueriesMock.mockResolvedValue([]);

    render(
      <MemoryRouter initialEntries={["/assistant?patientId=pat-1"]}>
        <AssistantPage />
      </MemoryRouter>
    );

    expect(
      await screen.findByText(/Configured model "medgemma-2-e4b-unverified" is not pulled in ollama/i)
    ).toBeInTheDocument();
    expect(screen.getByText("Model Missing")).toBeInTheDocument();
  });
});
