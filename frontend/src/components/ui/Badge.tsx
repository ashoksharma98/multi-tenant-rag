import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type BadgeTone = "neutral" | "success" | "warning" | "danger" | "active";

const dots: Record<BadgeTone, string> = {
  neutral: "bg-line-strong",
  success: "bg-positive",
  warning: "bg-caution",
  danger: "bg-critical",
  active: "bg-ink animate-breathe",
};

/** A status: a colored dot and its name, so it never depends on color alone. */
export function Badge({ tone = "neutral", children }: { tone?: BadgeTone; children: ReactNode }) {
  return (
    <span className={cn("flex w-fit items-center gap-2 whitespace-nowrap", tone === "danger" ? "text-critical" : "text-ink-soft")}>
      <span className={cn("size-1.5 shrink-0 rounded-full", dots[tone])} aria-hidden />
      {children}
    </span>
  );
}
