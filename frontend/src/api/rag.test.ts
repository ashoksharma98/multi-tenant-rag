import { expect, test, vi } from "vitest";

vi.stubGlobal("window", { localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} } });
const { streamRagChat } = await import("./rag");

const event = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

async function run(body: string) {
  // Split in the middle of events, as a network does.
  const bytes = new TextEncoder().encode(body);
  const stream = new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += 7) controller.enqueue(bytes.slice(i, i + 7));
      controller.close();
    },
  });
  vi.stubGlobal("fetch", async () => new Response(stream));
  const log: unknown[] = [];
  await streamRagChat("q", 5, {
    onToken: (t) => log.push(t),
    onDone: (r) => log.push(r),
    onError: (m) => log.push(`error: ${m}`),
  });
  return log;
}

test("reports a refusal", async () => {
  const body = event("sources", []) + event("token", { token: "I could not find it – sorry." }) + event("done", { refused: true });
  expect(await run(body)).toEqual(["I could not find it – sorry.", { refused: true }]);
});

test("a stream that stops without an ending is an error", async () => {
  expect(await run(event("token", { token: "Half an" }))).toEqual(["Half an", "error: The response ended early. Please try again."]);
  expect(await run(event("error", { detail: "Interrupted." }))).toEqual(["error: Interrupted."]);
});
