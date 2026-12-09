import * as React from "react";
import { cn } from "@/lib/utils";

export const Input = React.forwardRef<
  HTMLInputElement,
  React.InputHTMLAttributes<HTMLInputElement>
>(({ className, type, ...props }, ref) => (
  <input
    type={type}
    className={cn(
      "flex h-9 w-full rounded-control border border-sakura-border bg-sakura-surface px-3 py-1.5 text-sm text-sakura-text placeholder:text-sakura-muted/75 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sakura-accent/60 focus-visible:border-sakura-dark disabled:cursor-not-allowed disabled:opacity-50",
      className
    )}
    ref={ref}
    {...props}
  />
));
Input.displayName = "Input";
