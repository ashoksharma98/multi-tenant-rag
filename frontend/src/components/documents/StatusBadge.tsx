import { Badge, type BadgeTone } from "@/components/ui/Badge";
import type { DocumentStatus } from "@/api/types";

const CONFIG: Record<DocumentStatus, { label: string; tone: BadgeTone }> = {
  pending: { label: "Queued", tone: "neutral" },
  processing: { label: "Processing", tone: "active" },
  completed: { label: "Ready", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const { label, tone } = CONFIG[status];
  return <Badge tone={tone}>{label}</Badge>;
}

export function isInFlight(status: DocumentStatus): boolean {
  return status === "pending" || status === "processing";
}
