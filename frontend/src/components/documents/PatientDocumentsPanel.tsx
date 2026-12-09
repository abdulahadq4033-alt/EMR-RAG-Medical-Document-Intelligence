import { useCallback, useEffect, useRef, useState } from "react";
import {
  ExternalLink,
  FileText,
  Layers,
  Loader2,
  RefreshCw,
  Upload,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { ErrorBanner } from "@/components/common/ErrorBanner";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuth } from "@/context/AuthContext";
import { cn, formatBytes, formatDateTime } from "@/lib/utils";
import {
  fetchDocumentVersionPdfBlob,
  getProcessingJob,
  listDocumentVersionChunks,
  listDocumentVersionPages,
  listDocumentVersions,
  uploadPatientPdf,
} from "@/services/documents";
import type {
  DocumentChunkItem,
  DocumentItem,
  DocumentPageItem,
  DocumentType,
  DocumentVersion,
  ProcessingJob,
} from "@/types/api";

interface PatientDocumentsPanelProps {
  patientId: string;
  documents: DocumentItem[];
  onRefresh: () => Promise<void> | void;
}

const DOC_TYPE_OPTIONS: Array<{ value: DocumentType; label: string }> = [
  { value: "lab_report", label: "Lab Report" },
  { value: "discharge_summary", label: "Discharge Summary" },
  { value: "progress_note", label: "Progress Note" },
  { value: "imaging_report", label: "Imaging Report" },
  { value: "prescription", label: "Prescription" },
  { value: "other", label: "Other" },
];

const ACTIVE_JOB_STATUSES = new Set(["pending", "queued", "running"]);

export function PatientDocumentsPanel({
  patientId,
  documents,
  onRefresh,
}: PatientDocumentsPanelProps) {
  const { canUploadDocuments } = useAuth();

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [documentType, setDocumentType] = useState<DocumentType>("lab_report");
  const [displayName, setDisplayName] = useState("");
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadError, setUploadError] = useState<unknown>(null);
  const [activeJob, setActiveJob] = useState<ProcessingJob | null>(null);
  const uploadAbortRef = useRef<AbortController | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [selectedDocId, setSelectedDocId] = useState<string | null>(
    () => documents[0]?.id ?? null
  );
  const [versions, setVersions] = useState<DocumentVersion[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(
    null
  );
  const [pages, setPages] = useState<DocumentPageItem[]>([]);
  const [chunks, setChunks] = useState<DocumentChunkItem[]>([]);
  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);
  const [pdfError, setPdfError] = useState<unknown>(null);
  const [loadingInspector, setLoadingInspector] = useState(false);
  const pendingDocIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (selectedDocId && documents.some((d) => d.id === selectedDocId)) {
      if (pendingDocIdRef.current === selectedDocId) {
        pendingDocIdRef.current = null;
      }
      return;
    }
    if (selectedDocId && pendingDocIdRef.current === selectedDocId) {
      return;
    }
    if (documents.length > 0) {
      setSelectedDocId(documents[0].id);
    } else {
      setSelectedDocId(null);
      setVersions([]);
      setSelectedVersionId(null);
    }
  }, [documents, selectedDocId]);

  const loadDocumentVersions = useCallback(async (docId: string) => {
    setLoadingInspector(true);
    setPdfError(null);
    try {
      const vers = await listDocumentVersions(docId);
      setVersions(vers);
      setSelectedVersionId(vers[0]?.id ?? null);
    } catch (err) {
      setPdfError(err);
      setVersions([]);
      setSelectedVersionId(null);
    } finally {
      setLoadingInspector(false);
    }
  }, []);

  useEffect(() => {
    if (selectedDocId) {
      void loadDocumentVersions(selectedDocId);
    }
  }, [selectedDocId, loadDocumentVersions]);

  useEffect(() => {
    if (!selectedVersionId) {
      setPages([]);
      setChunks([]);
      setPdfBlobUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
      return;
    }

    let cancelled = false;
    const controller = new AbortController();

    async function loadVersionArtifacts(versionId: string) {
      setLoadingInspector(true);
      setPdfError(null);
      try {
        const [pagesRes, chunksRes, blob] = await Promise.all([
          listDocumentVersionPages(versionId),
          listDocumentVersionChunks(versionId),
          fetchDocumentVersionPdfBlob(versionId, controller.signal),
        ]);
        if (cancelled) return;
        setPages(pagesRes);
        setChunks(chunksRes);
        const nextUrl = URL.createObjectURL(blob);
        setPdfBlobUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return nextUrl;
        });
      } catch (err) {
        if (cancelled || (err as Error)?.name === "AbortError") return;
        setPdfError(err);
      } finally {
        if (!cancelled) setLoadingInspector(false);
      }
    }

    void loadVersionArtifacts(selectedVersionId);
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [selectedVersionId]);

  useEffect(() => {
    return () => {
      if (pdfBlobUrl) URL.revokeObjectURL(pdfBlobUrl);
    };
  }, [pdfBlobUrl]);

  // Poll active processing job until terminal state
  useEffect(() => {
    if (!activeJob || !ACTIVE_JOB_STATUSES.has(activeJob.status)) return;

    const timer = window.setTimeout(async () => {
      try {
        const latest = await getProcessingJob(activeJob.id);
        setActiveJob(latest);
        if (!ACTIVE_JOB_STATUSES.has(latest.status)) {
          await onRefresh();
          if (selectedDocId) {
            await loadDocumentVersions(selectedDocId);
          }
          if (latest.status === "completed") {
            toast.success("PDF extraction and indexing completed.");
          } else if (latest.status === "failed") {
            toast.error("PDF processing failed. Inspect activity for details.");
          }
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 2500);

    return () => window.clearTimeout(timer);
  }, [activeJob, onRefresh, selectedDocId, loadDocumentVersions]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile) return;

    if (
      selectedFile.type !== "application/pdf" &&
      !selectedFile.name.toLowerCase().endsWith(".pdf")
    ) {
      setUploadError(new Error("Only PDF documents (.pdf) are supported."));
      return;
    }

    const controller = new AbortController();
    uploadAbortRef.current = controller;
    setUploading(true);
    setUploadProgress(0);
    setUploadError(null);

    try {
      const resp = await uploadPatientPdf({
        patientId,
        file: selectedFile,
        documentType,
        displayName: displayName.trim() || undefined,
        onProgress: setUploadProgress,
        signal: controller.signal,
      });

      toast.success("PDF stored in private MinIO and queued for extraction.");
      setSelectedFile(null);
      setDisplayName("");
      if (fileInputRef.current) fileInputRef.current.value = "";

      pendingDocIdRef.current = resp.document_id;
      setSelectedDocId(resp.document_id);
      await onRefresh();

      try {
        const job = await getProcessingJob(resp.processing_job_id);
        setActiveJob(job);
      } catch {
        // Job polling is best-effort
      }
    } catch (err) {
      setUploadError(err);
    } finally {
      setUploading(false);
      uploadAbortRef.current = null;
    }
  };

  const selectedDoc = documents.find((d) => d.id === selectedDocId) ?? null;
  const selectedVersion =
    versions.find((v) => v.id === selectedVersionId) ?? null;

  return (
    <div className="space-y-6">
      {canUploadDocuments && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-sm">
              <Upload className="h-4 w-4 text-sakura-dark" />
              Upload Synthetic Clinical PDF
            </CardTitle>
            <CardDescription>
              Files are hashed (SHA-256), stored privately in MinIO, extracted
              page-by-page, and indexed in ChromaDB.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <ErrorBanner error={uploadError} title="PDF upload failed" />

            <form
              onSubmit={handleUpload}
              className="grid gap-3 sm:grid-cols-12 sm:items-end"
            >
              <div className="space-y-1.5 sm:col-span-4">
                <Label htmlFor="pdf_file">PDF File</Label>
                <Input
                  ref={fileInputRef}
                  id="pdf_file"
                  type="file"
                  accept="application/pdf,.pdf"
                  disabled={uploading}
                  onChange={(e) => {
                    setUploadError(null);
                    setSelectedFile(e.target.files?.[0] ?? null);
                  }}
                />
              </div>

              <div className="space-y-1.5 sm:col-span-3">
                <Label htmlFor="doc_type">Document Type</Label>
                <Select
                  value={documentType}
                  onValueChange={(v) => setDocumentType(v as DocumentType)}
                  disabled={uploading}
                >
                  <SelectTrigger id="doc_type">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {DOC_TYPE_OPTIONS.map((opt) => (
                      <SelectItem key={opt.value} value={opt.value}>
                        {opt.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-1.5 sm:col-span-3">
                <Label htmlFor="doc_display_name">
                  Display Name <span className="text-sakura-muted">(optional)</span>
                </Label>
                <Input
                  id="doc_display_name"
                  placeholder="CBC Panel Dec 2026"
                  disabled={uploading}
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                />
              </div>

              <div className="flex gap-2 sm:col-span-2">
                <Button
                  type="submit"
                  className="w-full"
                  disabled={!selectedFile || uploading}
                >
                  {uploading ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      {uploadProgress}%
                    </>
                  ) : (
                    <>
                      <Upload className="h-3.5 w-3.5" />
                      Upload
                    </>
                  )}
                </Button>
                {uploading && (
                  <Button
                    type="button"
                    variant="outline"
                    size="icon"
                    aria-label="Cancel upload"
                    onClick={() => uploadAbortRef.current?.abort()}
                  >
                    <X className="h-4 w-4" />
                  </Button>
                )}
              </div>
            </form>

            {uploading && (
              <div className="space-y-1">
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-sakura-secondary">
                  <div
                    className="h-full bg-sakura-dark transition-all"
                    style={{ width: `${uploadProgress}%` }}
                  />
                </div>
                <p className="text-[11px] text-sakura-muted">
                  Uploading PDF bytes… {uploadProgress}%
                </p>
              </div>
            )}

            {activeJob && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-sakura-border bg-sakura-bg px-3.5 py-2 text-xs">
                <div className="flex items-center gap-2">
                  {ACTIVE_JOB_STATUSES.has(activeJob.status) && (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-sakura-dark" />
                  )}
                  <span className="font-medium text-sakura-text">
                    Processing job {activeJob.id.slice(0, 8)}
                  </span>
                  <StatusBadge status={activeJob.status} />
                  {activeJob.error_code && (
                    <span className="text-status-error">
                      ({activeJob.error_code})
                    </span>
                  )}
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => void onRefresh()}
                >
                  <RefreshCw className="h-3 w-3" />
                  Refresh
                </Button>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Document Directory + Preview Inspector */}
      <div className="grid gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-4">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
            <div>
              <CardTitle className="text-sm">Patient Documents</CardTitle>
              <CardDescription>{documents.length} PDF records</CardDescription>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label="Refresh documents"
              onClick={() => void onRefresh()}
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>
          </CardHeader>
          <CardContent className="space-y-2.5">
            {documents.length === 0 ? (
              <p className="rounded-control border border-dashed border-sakura-border bg-sakura-bg/60 p-4 text-xs text-sakura-muted">
                No PDF documents uploaded for this patient yet.
              </p>
            ) : (
              documents.map((doc) => {
                const active = doc.id === selectedDocId;
                return (
                  <button
                    key={doc.id}
                    type="button"
                    onClick={() => setSelectedDocId(doc.id)}
                    className={cn(
                      "w-full rounded-control border p-3 text-left transition-colors",
                      active
                        ? "border-sakura-dark bg-sakura-secondary/60"
                        : "border-sakura-border bg-sakura-bg/50 hover:bg-sakura-secondary/30"
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="line-clamp-1 text-xs font-semibold text-sakura-text">
                        {doc.display_name}
                      </span>
                      <StatusBadge status={doc.status} />
                    </div>
                    <div className="mt-1.5 flex items-center justify-between text-[11px] text-sakura-muted">
                      <span className="capitalize">
                        {doc.document_type.replace(/_/g, " ")}
                      </span>
                      <span>{formatDateTime(doc.created_at)}</span>
                    </div>
                  </button>
                );
              })
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-8">
          <CardHeader className="pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle className="flex items-center gap-2 text-base">
                  <FileText className="h-4 w-4 text-sakura-dark" />
                  <span>
                    {selectedDoc ? selectedDoc.display_name : "Document Inspector"}
                  </span>
                </CardTitle>
                {selectedVersion && (
                  <CardDescription className="mt-1 flex flex-wrap items-center gap-2">
                    <span>v{selectedVersion.version_number}</span>
                    <span>·</span>
                    <span>{formatBytes(selectedVersion.size_bytes)}</span>
                    <span>·</span>
                    <span>{selectedVersion.page_count} pages</span>
                    <span>·</span>
                    <StatusBadge status={selectedVersion.processing_status} />
                  </CardDescription>
                )}
              </div>

              {versions.length > 1 && selectedVersionId && (
                <Select
                  value={selectedVersionId}
                  onValueChange={setSelectedVersionId}
                >
                  <SelectTrigger className="w-36">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {versions.map((v) => (
                      <SelectItem key={v.id} value={v.id}>
                        Version {v.version_number}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
          </CardHeader>

          <CardContent className="space-y-4">
            <ErrorBanner
              error={pdfError}
              title="Unable to load document artifacts"
              onRetry={() =>
                selectedDocId ? void loadDocumentVersions(selectedDocId) : undefined
              }
            />

            {!selectedDoc ? (
              <p className="text-xs text-sakura-muted">
                Select a document on the left to inspect its inline PDF preview,
                extracted pages, and indexed chunks.
              </p>
            ) : loadingInspector && !pdfBlobUrl ? (
              <div className="flex items-center gap-2 py-10 text-xs text-sakura-muted">
                <Loader2 className="h-4 w-4 animate-spin text-sakura-dark" />
                Streaming authorized PDF content and provenance…
              </div>
            ) : (
              <Tabs defaultValue="preview">
                <TabsList>
                  <TabsTrigger value="preview">Inline PDF Preview</TabsTrigger>
                  <TabsTrigger value="pages">
                    Extracted Pages ({pages.length})
                  </TabsTrigger>
                  <TabsTrigger value="chunks">
                    <Layers className="mr-1.5 h-3.5 w-3.5" />
                    Indexed Chunks ({chunks.length})
                  </TabsTrigger>
                </TabsList>

                <TabsContent value="preview" className="space-y-3">
                  {pdfBlobUrl ? (
                    <>
                      <div className="flex items-center justify-between text-xs text-sakura-muted">
                        <span>
                          Authorized inline stream from private object storage
                        </span>
                        <a
                          href={pdfBlobUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-sakura-dark hover:underline"
                        >
                          Open in new tab
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      </div>
                      <iframe
                        src={pdfBlobUrl}
                        title={`PDF preview for ${selectedDoc.display_name}`}
                        className="h-[540px] w-full rounded-control border border-sakura-border bg-white"
                      />
                    </>
                  ) : (
                    <p className="text-xs text-sakura-muted">
                      PDF preview unavailable for this version.
                    </p>
                  )}
                </TabsContent>

                <TabsContent value="pages" className="space-y-3">
                  {pages.length === 0 ? (
                    <p className="text-xs text-sakura-muted">
                      No extracted pages available yet. Processing may still be
                      queued or in progress.
                    </p>
                  ) : (
                    pages.map((page) => (
                      <div
                        key={page.id}
                        className="rounded-control border border-sakura-border bg-sakura-bg/60 p-3.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <Badge variant="sakura">
                              Page {page.page_number}
                            </Badge>
                            <Badge variant="neutral">
                              {page.extraction_method}
                            </Badge>
                            <span className="text-[11px] text-sakura-muted">
                              Quality {page.quality_score} · {page.char_count} chars
                            </span>
                          </div>
                          {page.quality_warnings.length > 0 && (
                            <Badge variant="warning">
                              {page.quality_warnings.join(", ")}
                            </Badge>
                          )}
                        </div>
                        <pre className="mt-2.5 max-h-56 overflow-y-auto whitespace-pre-wrap font-sans text-xs leading-relaxed text-sakura-text">
                          {page.extracted_text || "(Empty page text)"}
                        </pre>
                      </div>
                    ))
                  )}
                </TabsContent>

                <TabsContent value="chunks" className="space-y-3">
                  {chunks.length === 0 ? (
                    <p className="text-xs text-sakura-muted">
                      No indexed chunks available yet.
                    </p>
                  ) : (
                    chunks.map((chunk) => (
                      <div
                        key={chunk.id}
                        className="rounded-control border border-sakura-border bg-sakura-bg/60 p-3.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <Badge variant="sakura">
                              Chunk #{chunk.chunk_index}
                            </Badge>
                            <Badge variant="neutral">
                              Pages {chunk.page_start}–{chunk.page_end}
                            </Badge>
                            {chunk.section_heading && (
                              <span className="text-xs font-medium text-sakura-dark">
                                {chunk.section_heading}
                              </span>
                            )}
                          </div>
                          <span className="font-mono text-[10px] text-sakura-muted">
                            {chunk.embedding_model_id ?? "pending embedding"}
                          </span>
                        </div>
                        <p className="mt-2 whitespace-pre-wrap text-xs leading-relaxed text-sakura-text">
                          {chunk.text}
                        </p>
                      </div>
                    ))
                  )}
                </TabsContent>
              </Tabs>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
