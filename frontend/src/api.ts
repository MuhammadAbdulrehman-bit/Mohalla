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
    get<WorldEvent[]>("/events"),
    get<MetricsSnapshot>("/metrics"),
  ]);
  return { state, requests, events, metrics };
}

/** Forward the town by one tick = one day (POST /tick), then re-read all. */
export async function tickDay(): Promise<TownData> {
  const res = await fetch(`${API_BASE}/tick`, { method: "POST" });
  if (!res.ok) throw new Error(`/tick -> HTTP ${res.status}`);
  await res.json();
  return fetchTown();
}

export const dollars = (cents: number) =>
  cents % 100 === 0 ? `$${cents / 100}` : `$${(cents / 100).toFixed(2)}`;
