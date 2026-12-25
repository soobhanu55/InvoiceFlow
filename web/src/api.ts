import type { Done, Event } from "./types.ts";

export const API: string = (import.meta as { env?: Record<string, string> }).env?.VITE_API_URL ?? "http://localhost:8000";

/** Splits a server-sent-event stream into events. Chunks may end anywhere, even inside a character's JSON. */
export function sseParser(): (chunk: string) => Event[] {
  let buffer = "";
  return (chunk) => {
    buffer += chunk;
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    return parts.filter((p) => p.startsWith("data: ")).map((p) => JSON.parse(p.slice(6)) as Event);
  };
}

export class ApiError extends Error {}

export async function* stream(path: string, body?: FormData): AsyncGenerator<Event> {
  const r = await fetch(API + path, { method: "POST", body });
  if (!r.ok || !r.body) {
    const detail = await r.json().then((j) => j.detail, () => null);
    throw new ApiError(typeof detail === "string" ? detail : "The server could not run this invoice.");
  }
  const parse = sseParser();
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    yield* parse(value);
  }
}

export async function decide(runId: string, decision: "approve" | "reject"): Promise<Done> {
  const r = await fetch(`${API}/runs/${runId}/decision`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ decision }) });
  if (!r.ok) throw new ApiError((await r.json().catch(() => ({}))).detail ?? "The decision was not saved.");
  return r.json();
}

/** True once the API answers. It sleeps when nobody uses it and needs a moment to start. */
export async function wake(signal: AbortSignal): Promise<boolean> {
  for (let i = 0; i < 12 && !signal.aborted; i++) {
    try {
      if ((await fetch(`${API}/health`, { signal: AbortSignal.any([signal, AbortSignal.timeout(20_000)]) })).ok) return true;
    } catch { /* still starting */ }
    await new Promise((r) => setTimeout(r, 2500));
  }
  return false;
}
