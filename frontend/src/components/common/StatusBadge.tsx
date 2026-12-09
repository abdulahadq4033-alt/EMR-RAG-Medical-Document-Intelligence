import { Badge, type BadgeProps } from "@/components/ui/badge";

const STATUS_VARIANTS: Record<string, BadgeProps["variant"]> = {
  active: "success",
  completed: "success",
  indexed: "success",
  final: "success",
  answered: "success",
  finished: "success",
  ready: "success",
  verified: "success",

  processing: "info",
  running: "info",
  extracted: "info",
  in_progress: "info",
  queued: "sakura",
  pending: "sakura",
  stored: "sakura",
  uploading: "sakura",
  planned: "sakura",

  draft: "warning",
  partial_evidence: "warning",
  conflicting_evidence: "warning",
  abstained: "warning",
  insufficient_evidence: "warning",
  amended: "warning",

  failed: "error",
  error: "error",
  cancelled: "neutral",
  inactive: "neutral",
  deceased: "neutral",
};

function formatStatusLabel(value: string): string {
  return value.replace(/_/g, " ");
}

interface StatusBadgeProps {
  status: string;
  label?: string;
  className?: string;
}

export function StatusBadge({ status, label, className }: StatusBadgeProps) {
  const normalized = status.toLowerCase();
  const variant = STATUS_VARIANTS[normalized] ?? "neutral";
  return (
    <Badge variant={variant} className={className}>
      <span className="capitalize">{label ?? formatStatusLabel(status)}</span>
    </Badge>
  );
}
