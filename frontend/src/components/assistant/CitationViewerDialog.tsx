import { useEffect, useState } from "react";
import { ExternalLink, FileText, Loader2 } from "lucide-react";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { StatusBadge } from "@/components/common/StatusBadge";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  fetchDocumentVersionPdfBlob,
  listDocumentVersionPages,
} from "@/services/documents";
import type { CitationItem, DocumentPageItem } from "@/types/api";

interface CitationViewerDialogProps {
  citation: CitationItem | null;
  onOpenChange: (open: boolean) => void;
}

export function CitationViewerDialog({
  citation,
  onOpenChange,
}: CitationViewerDialogProps) {
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [pageItem, setPageItem] = useState<DocumentPageItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!citation) {
      setPdfUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
      setPageItem(null);
      setError(null);
      return;
    }

    let cancelled = false;
    const controller = new AbortController();

    async function loadCitationSource(target: CitationItem) {
      setLoading(true);
      setError(null);
      try {
        const [blob, pages] = await Promise.all([
          fetchDocumentVersionPdfBlob(
            target.document_version_id,
            controller.signal
          ),
          listDocumentVersionPages(target.document_version_id),
        ]);
        if (cancelled) return;
        const matched =
          pages.find((p) => p.page_number === target.page_number) ?? null;
        setPageItem(matched);
        const url = URL.createObjectURL(blob);
        setPdfUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return url;
        });
      } catch (err) {
        if (cancelled || (err as Error)?.name === "AbortError") return;
        setError(err);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void loadCitationSource(citation);
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [citation]);

  useEffect(() => {
    return () => {
      if (pdfUrl) URL.revokeObjectURL(pdfUrl);
    };
  }, [pdfUrl]);

  return (
    <Dialog open={Boolean(citation)} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-4xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-sakura-dark" />
            <span>
              Source Provenance · Page {citation?.page_number ?? "—"}
            </span>
          </DialogTitle>
          <DialogDescription>
            Authorized document stream and extracted text for chunk{" "}
            <span className="font-mono">{citation?.chunk_id}</span>.
          </DialogDescription>
        </DialogHeader>

        {citation && (
          <div className="space-y-4">
            <div className="rounded-control border border-sakura-border bg-sakura-secondary/40 p-3 text-xs">
              <div className="mb-1 flex flex-wrap items-center gap-2">
                <StatusBadge
                  status={citation.verified ? "verified" : "draft"}
                  label={citation.verified ? "Verified Citation" : "Unverified"}
                />
                <Badge variant="neutral">Page {citation.page_number}</Badge>
                <span className="font-mono text-[11px] text-sakura-muted">
                  Version {citation.document_version_id}
                </span>
              </div>
              {citation.quote && (
                <blockquote className="mt-1.5 border-l-2 border-sakura-dark pl-2.5 italic text-sakura-text">
                  “{citation.quote}”
                </blockquote>
              )}
            </div>

            <ErrorBanner error={error} title="Could not stream cited PDF" />

            {loading ? (
              <div className="flex items-center gap-2 py-12 text-xs text-sakura-muted">
                <Loader2 className="h-4 w-4 animate-spin text-sakura-dark" />
                Loading authorized PDF stream and page text…
              </div>
            ) : (
              <div className="grid gap-4 lg:grid-cols-12">
                <div className="space-y-2 lg:col-span-7">
                  {pdfUrl ? (
                    <>
                      <div className="flex items-center justify-between text-[11px] text-sakura-muted">
                        <span>PDF Preview (Page {citation.page_number})</span>
                        <a
                          href={`${pdfUrl}#page=${citation.page_number}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-sakura-dark hover:underline"
                        >
                          Open in new tab
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      </div>
                      <iframe
                        src={`${pdfUrl}#page=${citation.page_number}`}
                        title={`Citation PDF page ${citation.page_number}`}
                        className="h-[420px] w-full rounded-control border border-sakura-border bg-white"
                      />
                    </>
                  ) : (
                    <p className="text-xs text-sakura-muted">
                      PDF preview unavailable.
                    </p>
                  )}
                </div>

                <div className="space-y-2 lg:col-span-5">
                  <div className="text-[11px] font-medium text-sakura-muted">
                    Extracted Text (Page {citation.page_number})
                  </div>
                  <div className="h-[420px] overflow-y-auto rounded-control border border-sakura-border bg-sakura-bg p-3 text-xs leading-relaxed text-sakura-text">
                    {pageItem?.extracted_text ? (
                      <pre className="whitespace-pre-wrap font-sans">
                        {pageItem.extracted_text}
                      </pre>
                    ) : (
                      <span className="text-sakura-muted">
                        No extracted page text found for page{" "}
                        {citation.page_number}.
                      </span>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
