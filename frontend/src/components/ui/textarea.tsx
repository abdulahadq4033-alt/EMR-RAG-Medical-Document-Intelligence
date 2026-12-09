import * as React from "react";
import { cn } from "@/lib/utils";

export const Textarea = React.forwardRef<
  HTMLTextAreaElement,
  React.TextareaHTMLAttributes<HTMLTextAreaElement>
>(({ className, ...props }, ref) => (
  <textarea
    className={cn(
      "flex min-h-[88px] w-full rounded-control border border-sakura-border bg-sakura-surface px-3 py-2 text-sm text-sakura-text placeholder:text-sakura-muted/75 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sakura-accent/60 focus-visible:border-sakura-dark disabled:cursor-not-allowed disabled:opacity-50",
      className
    )}
    ref={ref}
    {...props}
  />
));
Textarea.displayName = "Textarea";
