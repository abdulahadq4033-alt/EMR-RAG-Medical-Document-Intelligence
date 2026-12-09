import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium transition-colors",
  {
    variants: {
      variant: {
        neutral: "border-sakura-border bg-sakura-bg text-sakura-muted",
        sakura: "border-sakura-border bg-sakura-secondary text-sakura-dark",
        success: "border-status-success/20 bg-status-success-bg text-status-success",
        warning: "border-status-warning/25 bg-status-warning-bg text-status-warning",
        error: "border-status-error/25 bg-status-error-bg text-status-error",
        info: "border-status-info/25 bg-status-info-bg text-status-info",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
