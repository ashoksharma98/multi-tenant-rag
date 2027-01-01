export function formatNumber(n: number): string {
  return n.toLocaleString();
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return `${Number(value.toFixed(1))} ${units[i]}`;
}

/** "in 3 days" / "2 hours ago", for trial/refill countdowns. */
export function formatRelativeToNow(iso: string): string {
  const diffMs = new Date(iso).getTime() - Date.now();
  const future = diffMs >= 0;
  const abs = Math.abs(diffMs);

  const minutes = Math.round(abs / 60_000);
  const hours = Math.round(abs / 3_600_000);
  const days = Math.round(abs / 86_400_000);

  let text: string;
  if (minutes < 60) text = `${minutes} minute${minutes === 1 ? "" : "s"}`;
  else if (hours < 24) text = `${hours} hour${hours === 1 ? "" : "s"}`;
  else text = `${days} day${days === 1 ? "" : "s"}`;

  return future ? `in ${text}` : `${text} ago`;
}

/** Where a chunk came from: "page 3", a quoted heading, or its position in the file. */
export function formatLocation(chunk: { page_number: number | null; section: string | null; chunk_index?: number }): string {
  if (chunk.page_number !== null) return `page ${chunk.page_number}`;
  if (chunk.section !== null) return `"${chunk.section}"`;
  return chunk.chunk_index === undefined ? "" : `passage ${chunk.chunk_index + 1}`;
}

export function formatDuration(ms: number): string {
  if (ms === 0) return "–"; // not measured, as for documents
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

const ACTIVITIES: Record<string, string> = {
  "documents.upload": "Document",
  "rag.chat": "Question",
  "rag.chat.stream": "Question",
  "chat.message": "Chat",
  search: "Search",
};

/** A usage log's endpoint in plain words. */
export function formatActivity(endpoint: string): string {
  return ACTIVITIES[endpoint] ?? endpoint;
}
