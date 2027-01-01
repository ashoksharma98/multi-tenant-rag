import { useAuthStore } from "@/store/authStore";
import type { ApiErrorBody, TokenResponse } from "./types";

const API_PREFIX = "/api/v1";

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, detail: unknown, message: string) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

/** FastAPI's own validation errors come back as detail: [{msg, loc, type}]. */
export function extractMessage(status: number, body: ApiErrorBody | null): string {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail.map((d) => (typeof d === "object" && d && "msg" in d ? (d as { msg: string }).msg : String(d))).join(" ");
  }
  if (status === 0) return "Could not reach the server. Check your connection and try again.";
  return `Request failed (${status}).`;
}

/** What to tell the user about a failed response. */
export async function errorFrom(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => null)) as ApiErrorBody | null;
  let message = extractMessage(res.status, body);
  const wait = Number(res.headers.get("Retry-After"));
  if (res.status === 429 && wait > 0) {
    message += ` (${wait < 90 ? `${wait} second${wait === 1 ? "" : "s"}` : `${Math.ceil(wait / 60)} minutes`} left.)`;
  }
  // Only unexpected errors carry an id. It finds the matching entry in the server's log.
  if (body?.request_id) message = `Something went wrong on the server. Reference: ${body.request_id}`;
  return new ApiError(res.status, body, message);
}

// Refresh tokens rotate on use (single-use) -- if two requests both 401 at
// once and each independently called /auth/refresh, the second call would
// find the token already rotated out from under it and fail. Sharing one
// in-flight promise means every concurrent 401 waits on the SAME refresh.
// The lock and rehydrate() below do the same across browser tabs, which each hold
// their own copy: the server treats a second use as theft and ends the session.
let refreshPromise: Promise<string | null> | null = null;

/** The new access token, or null if the session is over. Throws if the server could not be asked. */
async function performRefresh(): Promise<string | null> {
  const before = useAuthStore.getState();
  await useAuthStore.persist.rehydrate();
  const latest = useAuthStore.getState();
  if (latest.user?.id !== before.user?.id) return null; // another tab logged out, or in as someone else
  if (latest.refreshToken !== before.refreshToken) return latest.accessToken; // another tab already refreshed

  const refreshToken = latest.refreshToken;
  if (!refreshToken) return null;

  let res: Response;
  try {
    res = await fetch(`${API_PREFIX}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
  } catch {
    throw new ApiError(0, null, extractMessage(0, null));
  }
  // Being offline, rate limited or hitting a server error says nothing about the
  // session, so only an actual rejection logs the user out.
  if (res.status === 429 || res.status >= 500) throw await errorFrom(res);
  if (!res.ok) {
    useAuthStore.getState().clearSession();
    return null;
  }
  const data = (await res.json()) as TokenResponse;
  useAuthStore.getState().setSession(data);
  return data.access_token;
}

export function refreshAccessToken(): Promise<string | null> {
  if (!refreshPromise) {
    // Web Locks need HTTPS or localhost; without them, tabs may still collide.
    const run = navigator.locks
      ? navigator.locks.request("ai-engine-refresh", performRefresh)
      : performRefresh();
    refreshPromise = run.finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  form?: FormData;
  signal?: AbortSignal;
  /** Internal: set on the retried attempt so we never loop on a stale token. */
  _retried?: boolean;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, form, signal, _retried } = options;
  const token = useAuthStore.getState().accessToken;

  const headers: Record<string, string> = {};
  if (!form) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;

  let res: Response;
  try {
    res = await fetch(`${API_PREFIX}${path}`, {
      method,
      headers,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
      signal,
    });
  } catch {
    throw new ApiError(0, null, extractMessage(0, null));
  }

  if (res.status === 401 && token && !_retried) {
    const newToken = await refreshAccessToken();
    if (newToken) {
      return request<T>(path, { ...options, _retried: true });
    }
    throw new ApiError(401, null, "Your session expired. Please log in again.");
  }

  if (res.status === 204) return undefined as T;

  if (!res.ok) throw await errorFrom(res);

  const contentType = res.headers.get("content-type") ?? "";
  const data = contentType.includes("application/json") ? await res.json().catch(() => null) : null;
  return data as T;
}

export const api = {
  get: <T>(path: string, opts?: RequestOptions) => request<T>(path, { ...opts, method: "GET" }),
  post: <T>(path: string, body?: unknown, opts?: RequestOptions) => request<T>(path, { ...opts, method: "POST", body }),
  delete: <T>(path: string, opts?: RequestOptions) => request<T>(path, { ...opts, method: "DELETE" }),
  postForm: <T>(path: string, form: FormData, opts?: RequestOptions) => request<T>(path, { ...opts, method: "POST", form }),
};

export { API_PREFIX };
