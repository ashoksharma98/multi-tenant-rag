import { API_PREFIX, errorFrom, refreshAccessToken } from "./client";
import { useAuthStore } from "@/store/authStore";
import type { CitationCheck, SearchResultChunk } from "./types";

export interface RagStreamHandlers {
  onSources?: (sources: SearchResultChunk[]) => void;
  onToken?: (token: string) => void;
  onCitations?: (check: CitationCheck) => void;
  /** `refused`: nothing relevant was found, so the LLM was not asked. */
  onDone?: (result: { refused: boolean }) => void;
  onError?: (message: string) => void;
}

/** Returns true for the event that ends a stream. */
export function processEvent(raw: string, handlers: RagStreamHandlers): boolean {
  let eventType = "message";
  let data = "";
  for (const line of raw.split("\n")) {
    if (line.startsWith("event:")) eventType = line.slice(6).trim();
    else if (line.startsWith("data:")) data += line.slice(5).trim();
  }
  if (!data) return false;

  if (eventType === "sources") {
    handlers.onSources?.(JSON.parse(data) as SearchResultChunk[]);
  } else if (eventType === "token") {
    handlers.onToken?.((JSON.parse(data) as { token: string }).token);
  } else if (eventType === "citations") {
    handlers.onCitations?.(JSON.parse(data) as CitationCheck);
  } else if (eventType === "error") {
    handlers.onError?.((JSON.parse(data) as { detail?: string }).detail ?? "The response was interrupted.");
    return true;
  } else if (eventType === "done") {
    handlers.onDone?.(JSON.parse(data) as { refused: boolean });
    return true;
  }
  return false;
}

/**
 * The generic `request<T>` helper in client.ts assumes a single parsed JSON
 * body, which doesn't fit an SSE token stream -- so this talks to fetch
 * directly, including its own one-shot 401-refresh-and-retry.
 */
export async function streamRagChat(
  query: string,
  topK: number,
  handlers: RagStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const doFetch = (token: string | null) =>
    fetch(`${API_PREFIX}/rag/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ query, top_k: topK, stream: true }),
      signal,
    });

  let res: Response;
  try {
    res = await doFetch(useAuthStore.getState().accessToken);
  } catch {
    if (signal?.aborted) return;
    handlers.onError?.("Could not reach the server. Check your connection and try again.");
    return;
  }

  if (res.status === 401) {
    let newToken: string | null;
    try {
      newToken = await refreshAccessToken();
    } catch (err) {
      handlers.onError?.((err as Error).message);
      return;
    }
    if (!newToken) {
      handlers.onError?.("Your session expired. Please log in again.");
      return;
    }
    try {
      res = await doFetch(newToken);
    } catch {
      if (signal?.aborted) return;
      handlers.onError?.("Could not reach the server. Check your connection and try again.");
      return;
    }
  }

  if (!res.ok || !res.body) {
    handlers.onError?.((await errorFrom(res)).message);
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let ended = false;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let sepIndex: number;
      while ((sepIndex = buffer.indexOf("\n\n")) !== -1) {
        const rawEvent = buffer.slice(0, sepIndex);
        buffer = buffer.slice(sepIndex + 2);
        ended = processEvent(rawEvent, handlers) || ended;
      }
    }
  } catch {
    if (signal?.aborted) return;
    handlers.onError?.("Connection to the server was lost mid-response.");
    return;
  }

  // A proxy or a restarting server can close the connection without an error.
  if (!ended) handlers.onError?.("The response ended early. Please try again.");
}
