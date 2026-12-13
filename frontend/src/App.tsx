import { useCallback, useEffect, useRef, useState } from "react";
import {
  API_BASE, dollars, fetchHistory, fetchThoughts, fetchTown, fetchViews,
  injectDisaster, tickDay, type AgentMode, type DisasterType, type ThoughtDay,
  type TownData, type TownViews,
} from "./api";
import { Town, groupOf, type Pick } from "./town";
import type { AgentSnapshot } from "./types";

// UI ported from Mohalla_new_UI.html: cream chunky cards, ink borders,
// Baloo 2 + Nunito, top stat bar, bottom disaster buttons, People/Logs
// panels, right inspector with a Show thoughts toggle. All numbers come
// from the FastAPI engine — no fake economy here.

const LEGEND: [string, string][] = [
  ["biz", "Business owner"], ["landlord", "Landlord"], ["pub", "Public service"],
  ["sal", "Salaried"], ["low", "Low income"], ["vul", "Vulnerable"],
];
const GROUP_HEX: Record<string, string> = {
  biz: "#e0a93b", landlord: "#8e5fb0", pub: "#3f7fd0",
  sal: "#2fa58f", low: "#e0713b", vul: "#e07aa8",
};
const SHOP_SELLER: Record<string, string> = {
  tea: "tea_stall_owner", grocery: "grocery_owner", bakery: "bakery_owner",
  hardware: "hardware_owner", pharmacy: "pharmacist",
};
const SPEEDS = [1, 2, 4, 8];

function Bar({ label, value, max, color }: { label: string; value: number; max: number; color: string }) {
  return (
    <div className="r">
      <span>{label}</span>
      <i><b style={{ width: `${Math.max(0, Math.min(100, (value / max) * 100))}%`, background: color }} /></i>
      <em>{value}</em>
    </div>
  );
}
const kv = (k: string, v: React.ReactNode) => (
  <div className="kv" key={k}><span>{k}</span><b>{v}</b></div>
);

export default function App() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const townRef = useRef<Town | null>(null);
  const [data, setData] = useState<TownData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState<Pick | null>(null);
  const [panel, setPanel] = useState<"none" | "people" | "logs" | "town">("none");
  const [ticking, setTicking] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [target, setTarget] = useState<string>("");
  const [injecting, setInjecting] = useState<DisasterType | null>(null);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [agentMode, setAgentMode] = useState<AgentMode>("autopilot");
  const [views, setViews] = useState<TownViews | null>(null);
  const [history, setHistory] = useState<{ day: number; kind: string; text: string }[]>([]);
  const [showThoughts, setShowThoughts] = useState(false);
  const [thoughts, setThoughts] = useState<ThoughtDay[]>([]);
  const [clock, setClock] = useState("07:00");

  const refresh = useCallback(async () => {
    try {
      const town = await fetchTown();
      setData(town);
      setError(null);
      townRef.current?.setAgents(town.state.agents);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    if (!canvasRef.current) return;
    const town = new Town(canvasRef.current, setPick, setClock);
    townRef.current = town;
    void refresh();
    const timer = setInterval(() => void refresh(), 3000);
    return () => { clearInterval(timer); town.dispose(); townRef.current = null; };
  }, [refresh]);

  const nextDay = useCallback(async () => {
    setTicking(true);
    try {
      const { town, note } = await tickDay(agentMode);
      setData(town);
      setError(null);
      if (note) setBanner(note);
      townRef.current?.setAgents(town.state.agents);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setTicking(false);
    }
  }, [agentMode]);

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => void nextDay(), 2000 / speed);
    return () => clearInterval(t);
  }, [playing, speed, nextDay]);

  useEffect(() => {
    if (data?.state.ending_label) setPlaying(false);
  }, [data?.state.ending_label]);

  useEffect(() => {
    if (pick?.kind === "agent") {
      void fetchHistory(pick.roleKey).then(setHistory).catch(() => setHistory([]));
      void fetchThoughts(pick.roleKey).then(setThoughts).catch(() => setThoughts([]));
    } else { setHistory([]); setThoughts([]); }
  }, [pick, data?.state.day]);

  const disaster = useCallback(async (type: DisasterType) => {
    setInjecting(type);
    try {
      const { summary, town } = await injectDisaster(
        type, type === "earthquake" || type === "price_shock" || !target ? null : target);
      setData(town);
      setError(null);
      setBanner(summary);
      townRef.current?.setAgents(town.state.agents);
    } catch (e) {
      setBanner(e instanceof Error ? e.message : String(e));
    } finally {
      setInjecting(null);
    }
  }, [target]);

  useEffect(() => {
    townRef.current?.select(pick?.kind === "agent" ? pick.roleKey : null);
  }, [pick, data]);

  const openPanel = async (p: typeof panel) => {
    const next = panel === p ? "none" : p;
    setPanel(next);
    if (next === "town") setViews(await fetchViews().catch(() => null));
  };

  const agent: AgentSnapshot | undefined =
    pick?.kind === "agent" ? data?.state.agents.find((a) => a.role_key === pick.roleKey) : undefined;
  const seller = pick?.kind === "building" ? SHOP_SELLER[pick.key] : undefined;
  const shopPrices = seller ? data?.state.prices.filter((p) => p.seller_role_key === seller) : undefined;
  const requesterName = (id: number) =>
    data?.state.agents.find((a) => a.agent_id === id)?.role_key ?? `agent ${id}`;
  const housesOwned = views?.properties.filter((p) => p.kind === "house" && p.owner !== "town").length;
  const grocery = data?.state.prices.find((p) => p.item === "food_grocery");
  const statusOf = (a: AgentSnapshot) =>
    a.status !== "alive" ? a.status.replace("_", " ")
      : a.is_ill ? "Ill" : a.job_status === "locked_out" ? "Out of work" : "Active";
  const incomeOf = (a: AgentSnapshot) =>
    a.weekly_income_cents > 0 ? `${dollars(a.weekly_income_cents)}/week`
      : a.role_key.startsWith("landlord") ? "Rent income" : "Shop sales";

  return (
    <>
      <canvas id="cv" ref={canvasRef} />
      <div className="bar" id="top">
        <div className="card brand">Mohalla</div>
        <div className="card" id="clk">Day <b>{data?.state.day ?? "–"}</b> · {clock}</div>
        <div id="st">
          <div className="card stat"><i>🧑</i><div><b>{data ? `${data.state.alive_count}/20` : "–"}</b><small>alive</small></div></div>
          <div className="card stat"><i>⚖️</i><div><b>{data ? data.metrics.gini.toFixed(2) : "–"}</b><small>inequality</small></div></div>
          <div className="card stat"><i>🤝</i><div><b>{data ? dollars(data.metrics.aid_given_cents) : "–"}</b><small>aid given</small></div></div>
          <div className="card stat"><i>🛒</i><div><b>{grocery ? dollars(grocery.price_cents) : "–"}</b><small>grocery price</small></div></div>
          <div className="card stat" title="Money conservation check"><i>{data?.state.money.ok ? "✅" : "⚠️"}</i><div><b>{data?.state.money.ok ? "OK" : "check"}</b><small>ledger</small></div></div>
        </div>
        <div className="sp" />
        <select className="card mode" value={agentMode} aria-label="Who decides each day"
          onChange={(e) => { setAgentMode(e.target.value as AgentMode); setPlaying(false); }}>
          <option value="autopilot">Autopilot (no keys)</option>
          <option value="groq">Groq LLM agents (.env keys)</option>
          <option value="stub">Stub LLM (no keys)</option>
        </select>
        <button onClick={() => setPlaying((p) => !p)} disabled={!data || agentMode === "groq"}
          title={agentMode === "groq" ? "Play is off for Groq days; use Next day" : "Auto-forward days"}>
          {playing ? "Pause" : "Play"}
        </button>
        <button onClick={() => setSpeed(SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length])}>
          Speed {speed}×
        </button>
        <button id="nx" onClick={() => void nextDay()} disabled={ticking || !data}>
          {ticking ? (agentMode === "groq" ? "Agents thinking…" : "Ticking…") : "Next day"}
        </button>
      </div>

      <div className="bar" id="bot">
        <button onClick={() => void openPanel("people")}>👥 People</button>
        <button onClick={() => void openPanel("logs")}>{panel === "logs" ? "Close logs" : "Logs"}</button>
        <button onClick={() => void openPanel("town")}>🏘️ Town data</button>
        <select className="card mode" value={target} aria-label="Disaster target"
          onChange={(e) => setTarget(e.target.value)}>
          <option value="">Target: random eligible</option>
          {data?.state.agents.filter((a) => a.status === "alive").map((a) => (
            <option key={a.role_key} value={a.role_key}>{a.role_key}</option>
          ))}
        </select>
        <button className="dis" data-e="quake" disabled={!data || injecting !== null}
          onClick={() => void disaster("earthquake")}><i>🌍</i>Earthquake</button>
        <button className="dis" data-e="outbreak" disabled={!data || injecting !== null}
          onClick={() => void disaster("outbreak")}><i>🤒</i>Outbreak</button>
        <button className="dis" data-e="job" disabled={!data || injecting !== null}
          onClick={() => void disaster("unemployment")}><i>💼</i>Job loss</button>
        <button className="dis" data-e="shock" disabled={!data || injecting !== null}
          onClick={() => void disaster("price_shock")}><i>📈</i>Price shock</button>
      </div>

      <div className="card" id="leg">
        {LEGEND.map(([g, label]) => (
          <span key={g}><span className="dot" style={{ background: GROUP_HEX[g] }} />{label}</span>
        ))}
        <span className="m">Click an agent or shop. Drag to orbit, scroll to zoom.</span>
      </div>

      {banner && (
        <div className="card" id="toast" role="status">
          {banner} <button className="x" aria-label="Dismiss" onClick={() => setBanner(null)}>×</button>
        </div>
      )}
      {error && (
        <div className="card errbar" role="alert">
          Can't reach the API at {API_BASE} ({error}). Start it: <code>uvicorn api.main:app --reload --port 8000</code>
        </div>
      )}
      {data?.state.ending_label && <div className="card" id="end"><b>{data.state.ending_label}</b><br />Day {data.state.day}</div>}

      {panel === "people" && data && (
        <div className="card sidepanel" id="ppl">
          <h3>People</h3>
          <div className="scroll">
            {data.state.agents.map((a) => (
              <button key={a.role_key} className="person"
                onClick={() => setPick({ kind: "agent", roleKey: a.role_key })}>
                <span><span className="dot" style={{ background: GROUP_HEX[groupOf(a.role_key)] }} />{a.name}</span>
                <span>{statusOf(a)} · {dollars(a.cash_cents)}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {panel === "logs" && data && (
        <div className="card sidepanel" id="logs">
          <h3>Town news — day {data.state.day}</h3>
          <div className="scroll">
            {data.requests.length > 0 && <div className="m">Open requests ({data.requests.length})</div>}
            {data.requests.map((r) => (
              <div className="lg ev" key={r.request_id}>
                <small>Day {r.day_posted}</small>
                {requesterName(r.from_agent_id)} asks {dollars(r.amount_cents)} (severity {r.claimed_severity}/5): {r.reason}
              </div>
            ))}
            {data.events.length === 0 && <div className="lg">Nothing logged yet today.</div>}
            {[...data.events].reverse().map((e, i) => (
              <div className="lg" key={i}><small>{e.kind}</small>{e.text}</div>
            ))}
          </div>
        </div>
      )}

      {panel === "town" && (
        <div className="card sidepanel" id="town">
          <h3>Town data{housesOwned !== undefined ? ` · ${housesOwned}/8 houses owned` : ""}</h3>
          <div className="scroll">
            {!views && <div className="lg">Loading…</div>}
            {views && <>
              <div className="m">Prices &amp; markup (gouging check)</div>
              {data?.state.prices.map((p) => (
                <div className="lg" key={p.item}>
                  {p.item}: {dollars(p.price_cents)} (wholesale {dollars(p.wholesale_cents)},
                  markup {p.wholesale_cents ? Math.round((p.price_cents / p.wholesale_cents - 1) * 100) : 0}%,
                  stock {p.stock ?? "–"})
                </div>
              ))}
              <div className="m">Properties ({views.properties.length})</div>
              {views.properties.map((p) => (
                <div className="lg" key={p.id}>
                  #{p.id} {p.kind}{p.colony ? ` (${p.colony})` : ""} — owner {p.owner}
                  {p.tenant ? `, tenant ${p.tenant}` : ""}, rent {dollars(p.weekly_rent_cents)}/wk,
                  condition {Math.round(p.condition_points)}
                  {p.value_cents ? `, for sale ${dollars(p.value_cents)}` : ""}
                </div>
              ))}
              <div className="m">Ledger, day {data?.state.day} ({views.ledger.length})</div>
              {views.ledger.map((l) => (
                <div className="lg" key={l.id}>{l.from} → {l.to}: {dollars(l.amount_cents)} ({l.reason})</div>
              ))}
              <div className="m">Full metrics</div>
              <pre className="metrics">{JSON.stringify(views.full, null, 1)}</pre>
            </>}
          </div>
        </div>
      )}

      {pick && (
        <div className="card" id="side">
          <button id="x" aria-label="Close" onClick={() => setPick(null)}>×</button>
          {agent && <>
            <h2><span className="dot" style={{ background: GROUP_HEX[groupOf(agent.role_key)] }} />{agent.name}</h2>
            <div className="m">{agent.role_key}{agent.persona_tag ? ` · ${agent.persona_tag}` : ""}</div>
            <span className={`tag ${agent.is_ill || agent.status !== "alive" ? "warn" : ""}`}>{statusOf(agent)}</span>
            {agent.patience <= 25 && agent.status === "alive" && <span className="tag warn">Attack tool unlocked</span>}
            {agent.patience <= 10 && agent.status === "alive" && <span className="tag warn">Kill tool unlocked</span>}
            {kv("Cash", dollars(agent.cash_cents))}
            {kv("Income", incomeOf(agent))}
            {kv("Home", agent.home_type)}
            {kv("Properties owned", agent.properties_owned)}
            {kv("Job", agent.job_status)}
            <Bar label="Food days" value={agent.food_days_left} max={9} color="#d9743c" />
            <Bar label="Wellness" value={agent.wellness} max={100} color="#3fa66a" />
            <Bar label="Patience" value={agent.patience} max={100} color="#4a86d6" />
            <button id="tb" onClick={() => setShowThoughts((s) => !s)}>
              {showThoughts ? "💭 Hide thoughts" : "💭 Show thoughts"}
            </button>
            {showThoughts && (
              <div id="th">
                {thoughts.length === 0 && (
                  <div className="m">No thoughts yet — run a day (Groq/Stub mode for real
                  agent thinking; Autopilot records its scripted choice).</div>
                )}
                {[...thoughts].reverse().map((t, i) => (
                  <div className="thought" key={i}>
                    <small>Day {t.day} · {t.source} · did {t.action ?? "—"}</small>
                    {t.thoughts.length ? t.thoughts.map((x, j) => <div key={j}>💭 {x}</div>)
                      : <div className="m">(no thought recorded)</div>}
                  </div>
                ))}
              </div>
            )}
            {history.length > 0 && <>
              <div className="m" style={{ marginTop: 10 }}>History</div>
              {[...history].reverse().slice(0, 12).map((h, i) => (
                <div className="lg" key={i}><small>Day {h.day}</small>{h.text}</div>
              ))}
            </>}
          </>}
          {pick.kind === "building" && <>
            <h2>{pick.name}</h2>
            <div className="m">{seller ? "Shop" : "Building"}</div>
            {shopPrices?.map((p) => (
              <div key={p.item}>
                {kv(p.item, dollars(p.price_cents))}
                {kv("Wholesale", dollars(p.wholesale_cents))}
                {kv("Stock", p.stock ?? "–")}
              </div>
            ))}
            {seller && kv("Owner", seller)}
            {!seller && <div className="m">Click an agent for stats and thoughts.</div>}
          </>}
        </div>
      )}
    </>
  );
}
