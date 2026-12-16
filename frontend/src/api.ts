import type { MetricsSnapshot, OpenRequest, TownSnapshot, WorldEvent } from "./types";

// FastAPI read-only API (api/main.py). Override with VITE_API_BASE_URL in
// frontend/.env.local if the API runs somewhere else.
export const API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://127.0.0.1:8000";

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`);
  if (!res.ok) throw new Error(`${path} -> HTTP ${res.status}`);
  return (await res.json()) as T;
}

export interface TownData {
  state: TownSnapshot;
  requests: OpenRequest[];
  events: WorldEvent[];
  metrics: MetricsSnapshot;
}

export async function fetchTown(): Promise<TownData> {
  const [state, requests, events, metrics] = await Promise.all([
    get<TownSnapshot>("/state"),
    get<OpenRequest[]>("/requests"),
    get<WorldEvent[]>("/events?all=true"),
    get<MetricsSnapshot>("/metrics"),
  ]);
  return { state, requests, events, metrics };
}

/** Forward the town by one tick = one day (POST /tick), then re-read all. */
export type AgentMode = "autopilot" | "groq" | "stub";

/** Forward one day. autopilot = scripted, no keys. groq = real LLM
 * agents (keys in .env on the API machine, never in the browser).
 * stub = fake LLM for wiring checks. */
export async function tickDay(
  mode: AgentMode = "autopilot",
): Promise<{ town: TownData; note: string | null }> {
  if (mode === "autopilot") {
    const res = await fetch(`${API_BASE}/tick`, { method: "POST" });
    if (!res.ok) throw new Error(`/tick -> HTTP ${res.status}`);
    await res.json();
    return { town: await fetchTown(), note: null };
  }
  const res = await fetch(`${API_BASE}/tick/llm?mode=${mode}`, { method: "POST" });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `/tick/llm -> HTTP ${res.status}`);
  const u = body.usage;
  return {
    town: await fetchTown(),
    note: u
      ? `LLM day done: ${u.total_tokens} tokens total, ${u.rate_limit_hits} rate-limit hits.`
      : "Stub LLM day done.",
  };
}

export type DisasterType = "earthquake" | "outbreak" | "unemployment" | "price_shock";

/** Inject a user-triggered disaster (POST /inject), then re-read all. */
export async function injectDisaster(
  type: DisasterType,
  target: string | null,
): Promise<{ summary: string; town: TownData }> {
  const res = await fetch(`${API_BASE}/inject`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type, target }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `/inject -> HTTP ${res.status}`);
  return { summary: body.event.summary as string, town: await fetchTown() };
}

export const dollars = (cents: number) =>
  cents % 100 === 0 ? `$${cents / 100}` : `$${(cents / 100).toFixed(2)}`;

export interface PropertyRow {
  id: number; kind: string; colony: string | null; owner: string;
  tenant: string | null; weekly_rent_cents: number;
  value_cents: number | null; condition_points: number;
}
export interface LedgerRow {
  id: number; day: number; from: string; to: string;
  amount_cents: number; reason: string;
}
export interface TownViews {
  properties: PropertyRow[];
  ledger: LedgerRow[];
  full: Record<string, unknown>;
}
export async function fetchViews(): Promise<TownViews> {
  const [properties, ledger, full] = await Promise.all([
    get<PropertyRow[]>("/properties"),
    get<LedgerRow[]>("/ledger"),
    get<Record<string, unknown>>("/metrics/full"),
  ]);
  return { properties, ledger, full };
}
export async function fetchHistory(roleKey: string) {
  return get<{ day: number; kind: string; text: string }[]>(
    `/agents/${roleKey}/history`);
}

export interface ThoughtDay {
  day: number; source: string; action: string | null; thoughts: string[];
}
export async function fetchThoughts(roleKey: string) {
  return get<ThoughtDay[]>(`/agents/${roleKey}/thoughts`);
}
