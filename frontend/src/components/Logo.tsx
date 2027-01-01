import { cn } from "@/lib/cn";

/** The brackets of a citation around the fact it points to. Also in public/favicon.svg. */
export function Logo({ inverted = false }: { inverted?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5 font-semibold tracking-tight", inverted ? "text-white" : "text-ink")}>
      <svg viewBox="0 0 32 32" fill="none" className="size-7" aria-hidden>
        <rect width="32" height="32" rx="8" className={inverted ? "fill-white" : "fill-ink"} />
        <path
          d="M12.5 8.5H9v15h3.5M19.5 8.5H23v15h-3.5"
          className={inverted ? "stroke-ink" : "stroke-white"}
          strokeWidth="2.25"
          strokeLinecap="square"
        />
        <circle cx="16" cy="16" r="2.25" className={inverted ? "fill-ink" : "fill-mark"} />
      </svg>
      AI Engine
    </span>
  );
}
