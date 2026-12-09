import { cn } from "@/lib/utils";

interface SakuraLogoProps {
  className?: string;
  compact?: boolean;
}

export function SakuraLogo({ className, compact = false }: SakuraLogoProps) {
  return (
    <div className={cn("inline-flex items-center gap-2.5", className)}>
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-control border border-sakura-border bg-sakura-secondary shadow-washi">
        <svg
          viewBox="0 0 32 32"
          fill="none"
          aria-hidden="true"
          className="h-5 w-5"
        >
          <path
            d="M16 4.5C17.8 7.6 18.5 10.6 16 13.6C13.5 10.6 14.2 7.6 16 4.5Z"
            fill="#E89AAF"
            stroke="#B95F7D"
            strokeWidth="1.1"
          />
          <path
            d="M26.9 12.4C24.4 15.1 21.8 16.6 18.2 15.1C20.2 12 23.3 11.4 26.9 12.4Z"
            fill="#E89AAF"
            stroke="#B95F7D"
            strokeWidth="1.1"
          />
          <path
            d="M22.7 25.2C19.3 24.3 17.1 22.3 16.9 18.4C20.4 18.9 22.5 21.4 22.7 25.2Z"
            fill="#E89AAF"
            stroke="#B95F7D"
            strokeWidth="1.1"
          />
          <path
            d="M9.3 25.2C9.5 21.4 11.6 18.9 15.1 18.4C14.9 22.3 12.7 24.3 9.3 25.2Z"
            fill="#E89AAF"
            stroke="#B95F7D"
            strokeWidth="1.1"
          />
          <path
            d="M5.1 12.4C8.7 11.4 11.8 12 13.8 15.1C10.2 16.6 7.6 15.1 5.1 12.4Z"
            fill="#E89AAF"
            stroke="#B95F7D"
            strokeWidth="1.1"
          />
          <circle cx="16" cy="15.8" r="2.1" fill="#B95F7D" />
        </svg>
      </div>
      {!compact && (
        <div className="leading-tight">
          <div className="font-serif text-sm font-semibold tracking-tight text-sakura-text">
            Sakura EMR
          </div>
          <div className="text-[11px] font-medium text-sakura-muted">
            Clinical Document Intelligence
          </div>
        </div>
      )}
    </div>
  );
}
