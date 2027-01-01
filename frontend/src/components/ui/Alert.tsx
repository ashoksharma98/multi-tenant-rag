import type { ReactNode } from "react";
import { AlertCircle, Info, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";

type AlertTone = "error" | "warning" | "info";

const styles: Record<AlertTone, string> = {
  error: "bg-critical-wash text-critical",
  warning: "bg-caution-wash text-caution",
  info: "bg-wash text-ink-soft",
};

const icons = { error: AlertCircle, warning: TriangleAlert, info: Info };

export function Alert({ tone = "error", children }: { tone?: AlertTone; children: ReactNode }) {
  const Icon = icons[tone];
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={cn("flex animate-rise items-start gap-2.5 rounded-lg px-3.5 py-2.5 text-sm", styles[tone])}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1 break-words">{children}</div>
    </div>
  );
}
