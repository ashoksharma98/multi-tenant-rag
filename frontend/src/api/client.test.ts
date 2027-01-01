import { beforeEach, expect, test, vi } from "vitest";

// Zustand's persist reads localStorage when the store is created.
const storage = new Map<string, string>();
const localStorage = {
  getItem: (k: string) => storage.get(k) ?? null,
  setItem: (k: string, v: string) => void storage.set(k, v),
  removeItem: (k: string) => void storage.delete(k),
};
vi.stubGlobal("window", { localStorage });
vi.stubGlobal("localStorage", localStorage);

const { api, ApiError, errorFrom } = await import("./client");
const { useAuthStore } = await import("@/store/authStore");

const user = { id: "u1", email: "a@example.com", full_name: null, role: "admin", tenant_id: "t1", is_active: true, created_at: "" } as const;
const json = (status: number, body: unknown, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });

beforeEach(() => useAuthStore.setState({ accessToken: "old", refreshToken: "r1", user }));

/** The first call to the API is a 401; `refresh` answers the refresh request. */
function server(refresh: () => Response) {
  const fetch = vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith("/auth/refresh")) return refresh();
    const token = (init.headers as Record<string, string>).Authorization;
    return token === "Bearer new" ? json(200, { ok: true }) : json(401, { detail: "Access token has expired." });
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

test("an expired token is refreshed once for simultaneous requests", async () => {
  const fetch = server(() => json(200, { access_token: "new", refresh_token: "r2", token_type: "bearer", expires_in: 1, user }));
  expect(await Promise.all([api.get("/a"), api.get("/b")])).toEqual([{ ok: true }, { ok: true }]);
  expect(fetch.mock.calls.filter(([url]) => url.endsWith("/auth/refresh"))).toHaveLength(1);
});

test("a rejected refresh token ends the session", async () => {
  server(() => json(401, { detail: "Invalid refresh token." }));
  await expect(api.get("/a")).rejects.toThrow("Your session expired");
  expect(useAuthStore.getState().user).toBeNull();
});

test.each([
  ["rate limited", () => json(429, { detail: "Slow down." })],
  ["server error", () => json(503, { detail: "Down." })],
  ["offline", () => { throw new TypeError("Failed to fetch"); }],
])("a temporary refresh failure keeps the session: %s", async (_name, refresh) => {
  server(refresh);
  await expect(api.get("/a")).rejects.toBeInstanceOf(ApiError);
  expect(useAuthStore.getState().refreshToken).toBe("r1");
});

test("errors say how long to wait, and give a reference for unexpected ones", async () => {
  expect((await errorFrom(json(429, { detail: "Slow down." }, { "Retry-After": "42" }))).message).toBe("Slow down. (42 seconds left.)");
  expect((await errorFrom(json(500, { detail: "Internal server error.", request_id: "abc" }))).message).toContain("Reference: abc");
  expect((await errorFrom(json(402, { detail: "No credits." }))).message).toBe("No credits.");
  expect((await errorFrom(new Response("<html>", { status: 502 }))).message).toBe("Request failed (502).");
});
