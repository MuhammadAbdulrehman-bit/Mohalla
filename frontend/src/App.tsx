import { useCallback, useEffect, useRef, useState } from "react";
import {
  API_BASE, dollars, fetchHistory, fetchTown, fetchViews, injectDisaster,
  tickDay, type AgentMode, type DisasterType, type TownData, type TownViews,
} from "./api";
import { Town, groupOf, type Pick } from "./town";
import type { AgentSnapshot } from "./types";

const LEGEND: [string, string][] = [
  ["biz", "Business owner"], ["landlord", "Landlord"], ["pub", "Public service"],
  ["sal", "Salaried"], ["low", "Low income"], ["vul", "Vulnerable"],
];
const GROUP_HEX: Record<string, string> = {
  biz: "#e0a93b", landlord: "#8e5fb0", pub: "#3f7fd0",
  sal: "#2fa58f", low: "#e0713b", vul: "#e07aa8",
};
// Shop building key -> seller role key in /state prices.
const SHOP_SELLER: Record<string, string> = {
  tea: "tea_stall_owner", grocery: "grocery_owner", bakery: "bakery_owner",
  hardware: "hardware_owner", pharmacy: "pharmacist",
};

function Bar({ label, value, max, color }: { label: string; value: number; max: number; color: string }) {
  return (
    <div className="r">
      <span>{label}</span>
      <i><b style={{ width: `${Math.max(0, Math.min(100, (value / max) * 100))}%`, background: color }} /></i>
      <em>{value}</em>
    </div>
  );
}

export default function App() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const townRef = useRef<Town | null>(null);
  const [data, setData] = useState<TownData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState<Pick | null>(null);
  const [showLogs, setShowLogs] = useState(false);
  const [showStats, setShowStats] = useState(false);
  const [ticking, setTicking] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [target, setTarget] = useState<string>("");   // "" = random eligible
  const [injecting, setInjecting] = useState<DisasterType | null>(null);
  const [playing, setPlaying] = useState(false);
  const [agentMode, setAgentMode] = useState<AgentMode>("autopilot");
  const [views, setViews] = useState<TownViews | null>(null);
  const [showViews, setShowViews] = useState(false);
  const [history, setHistory] = useState<{ day: number; kind: string; text: string }[]>([]);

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
    const town = new Town(canvasRef.current, setPick);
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
    const t = setInterval(() => void nextDay(), 2000);
    return () => clearInterval(t);
  }, [playing, nextDay]);

  useEffect(() => {
    if (data?.state.ending_label) setPlaying(false);
  }, [data?.state.ending_label]);

  const toggleViews = useCallback(async () => {
    if (!showViews) {
      try { setViews(await fetchViews()); } catch { /* banner via refresh */ }
    }
    setShowViews((v) => !v);
  }, [showViews]);

  useEffect(() => {
    if (pick?.kind === "agent") {
      void fetchHistory(pick.roleKey).then(setHistory).catch(() => setHistory([]));
    } else setHistory([]);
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

  const agent: AgentSnapshot | undefined =
    pick?.kind === "agent" ? data?.state.agents.find((a) => a.role_key === pick.roleKey) : undefined;
  const seller = pick?.kind === "building" ? SHOP_SELLER[pick.key] : undefined;
  const shopPrices = seller ? data?.state.prices.filter((p) => p.seller_role_key === seller) : undefined;
  const requesterName = (id: number) =>
    data?.state.agents.find((a) => a.agent_id === id)?.role_key ?? `agent ${id}`;

  return (
    <>
      <canvas id="cv" ref={canvasRef} />
      <div className="bar top">
        <div className="chip title"><b>Mohalla</b><span>20 agents, one town</span></div>
        <div className="chip">
          {data ? <>Day <b>{data.state.day}</b> · alive <b>{data.state.alive_count}</b>/20</> : "Loading…"}
        </div>
        {data && (
          <div className="chip" title="Money conservation check, wealth inequality, total aid given">
            money {data.state.money.ok ? "✓" : "✗"} · gini {data.metrics.gini.toFixed(2)} ·
            aid given {dollars(data.metrics.aid_given_cents)}
          </div>
        )}
        <div className="sp" />
        <button onClick={() => setPlaying((p) => !p)}
          disabled={!data || agentMode === "groq"}
          title={agentMode === "groq"
            ? "Play is off for Groq days (they take a while); use Next day"
            : "Auto-forward one day every 2 seconds"}>
          {playing ? "⏸ Pause" : "▶ Play"}
        </button>
        <button className="primary" onClick={() => void nextDay()} disabled={ticking || !data}
          title="Forward the town by one tick = one day">
          {ticking ? (agentMode === "groq" ? "Agents thinking…" : "Ticking…") : "Next day ▸"}
        </button>
      </div>

      <div id="controls">
        <section>
          <h3>Town controls</h3>
          <p>One click on <b>Next day</b> is one tick = one day. Wages and
          rent settle every 7 days.</p>
          <label className="target">
            Who decides each day?
            <select value={agentMode}
              onChange={(e) => { setAgentMode(e.target.value as AgentMode); setPlaying(false); }}>
              <option value="autopilot">Autopilot (scripted, no keys)</option>
              <option value="groq">Groq LLM agents (keys in .env)</option>
              <option value="stub">Stub LLM (no keys, wiring check)</option>
            </select>
          </label>
          {agentMode === "groq" && (
            <p>Keys are read by the API from <code>.env</code> in the repo
            root (<code>AGENT_1</code>…<code>AGENT_20</code>). A Groq day
            takes a while — 20 agents with pacing — so Play is off in
            this mode; click Next day per day.</p>
          )}
          <div className="row">
            <button onClick={() => setShowStats((s) => !s)} aria-pressed={showStats}>
              {showStats ? "Hide" : "Show"} agent stats
            </button>
            <button onClick={() => setShowLogs((s) => !s)} aria-pressed={showLogs}>
              {showLogs ? "Hide" : "Show"} requests &amp; events
              {data ? ` (${data.requests.length + data.events.length})` : ""}
            </button>
            <button onClick={() => void toggleViews()} aria-pressed={showViews}>
              {showViews ? "Hide" : "Show"} town data
            </button>
            <button onClick={() => void refresh()}>Refresh</button>
          </div>
        </section>
        <section>
          <h3>Disasters — you trigger them</h3>
          <p>These change the real simulation, not just the picture.
          Agents see the news next day and react.</p>
          <label className="target">
            Target for outbreak / job loss
            <select value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">Random eligible agent</option>
              {(data?.state.agents ?? []).map((a) => (
                <option key={a.role_key} value={a.role_key}>
                  {a.role_key}{a.is_ill ? " (ill)" : ""}{a.job_status === "locked_out" ? " (no job)" : ""}
                </option>
              ))}
            </select>
          </label>
          <button className="disaster" disabled={!data || injecting !== null}
            onClick={() => void disaster("earthquake")}>
            {injecting === "earthquake" ? "Shaking…" : "🌍 Earthquake"}
            <small>Damages every home, destroys food packs, halves shop stock</small>
          </button>
          <button className="disaster" disabled={!data || injecting !== null}
            onClick={() => void disaster("outbreak")}>
            {injecting === "outbreak" ? "Infecting…" : "🤒 Outbreak"}
            <small>One patient zero gets flu; it spreads each morning</small>
          </button>
          <button className="disaster" disabled={!data || injecting !== null}
            onClick={() => void disaster("unemployment")}>
            {injecting === "unemployment" ? "Firing…" : "💼 Unemployment"}
            <small>A salaried agent loses their job and wages</small>
          </button>
          <button className="disaster" disabled={!data || injecting !== null}
            onClick={() => void disaster("price_shock")}>
            {injecting === "price_shock" ? "Shocking…" : "📈 Price shock"}
            <small>Food wholesale costs jump; watch for price gouging</small>
          </button>
        </section>
        <section className="hint">
          Drag to orbit · scroll to zoom · click an agent or shop for details.
        </section>
      </div>

      {banner && (
        <div className="chip banner" role="status">
          {banner}
          <button className="x" aria-label="Dismiss" onClick={() => setBanner(null)}>×</button>
        </div>
      )}

      {error && (
        <div className="chip error">
          Cannot reach the FastAPI API at {API_BASE} ({error}). Start it from the repo root:
          <code> uvicorn api.main:app --reload --port 8000</code> (or <code>python -m api.serve --days 0 --seed 1 --port 8000</code>) — retrying every 3s.
        </div>
      )}
      {data?.state.ending_label && <div className="chip end">{data.state.ending_label}</div>}

      {(agent || pick?.kind === "building") && (
        <div id="side">
          <button className="x" aria-label="Close" onClick={() => setPick(null)}>×</button>
          {agent ? (
            <>
              <h2>{agent.name}</h2>
              <div className="m">
                <span className="dot" style={{ background: GROUP_HEX[groupOf(agent.role_key)] }} />
                {agent.role_key} · {agent.status} · {agent.job_status}
                {agent.is_ill ? " · ill" : ""}
              </div>
              <Bar label="Food days" value={agent.food_days_left} max={9} color="#2fa58f" />
              <Bar label="Wellness" value={agent.wellness} max={100} color="#3f7fd0" />
              <Bar label="Patience" value={agent.patience} max={100} color="#e0a93b" />
              <div className="kv"><span>Cash</span><b>{dollars(agent.cash_cents)}</b></div>
              <div className="kv"><span>Home</span><b>{agent.home_type}</b></div>
              <div className="kv"><span>Properties</span><b>{agent.properties_owned}</b></div>
              {agent.persona_tag && <div className="kv"><span>Persona</span><b>{agent.persona_tag}</b></div>}
              {history.length > 0 && (
                <>
                  <h3>History</h3>
                  <div className="hist">
                    {[...history].reverse().slice(0, 30).map((h, i) => (
                      <div className="lg" key={i}><small>Day {h.day}</small>{h.text}</div>
                    ))}
                  </div>
                </>
              )}
            </>
          ) : pick?.kind === "building" ? (
            <>
              <h2>{pick.name}</h2>
              {shopPrices && shopPrices.length > 0 ? (
                shopPrices.map((p) => (
                  <div className="kv" key={p.item}>
                    <span>{p.item}</span>
                    <b>{dollars(p.price_cents)}{p.stock === null ? "" : ` · stock ${p.stock}`}</b>
                  </div>
                ))
              ) : (
                <div className="m">No prices — not a shop in the current engine.</div>
              )}
            </>
          ) : null}
        </div>
      )}

      {showStats && data && (
        <div id="stats">
          <h3>All agents — day {data.state.day} ({data.state.agents.length})</h3>
          <table>
            <thead>
              <tr>
                <th>Agent</th><th>Cash</th><th>Food</th><th>Well</th>
                <th>Pat</th><th>Status</th><th>Job</th><th>Home</th>
              </tr>
            </thead>
            <tbody>
              {data.state.agents.map((a) => (
                <tr
                  key={a.role_key}
                  className={pick?.kind === "agent" && pick.roleKey === a.role_key ? "sel" : ""}
                  onClick={() => setPick({ kind: "agent", roleKey: a.role_key })}
                >
                  <td>
                    <span className="dot" style={{ background: GROUP_HEX[groupOf(a.role_key)] }} />
                    {a.role_key}{a.is_ill ? " 🤒" : ""}
                  </td>
                  <td>{dollars(a.cash_cents)}</td>
                  <td>{a.food_days_left}</td>
                  <td>{a.wellness}</td>
                  <td>{a.patience}</td>
                  <td>{a.status}</td>
                  <td>{a.job_status}</td>
                  <td>{a.home_type}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {showViews && views && data && (
        <div id="views">
          <h3>Prices &amp; markup (gouging check)</h3>
          {data.state.prices.map((p) => (
            <div className="kv" key={p.item}>
              <span>{p.item} · {p.seller_role_key}</span>
              <b>{dollars(p.price_cents)} (wholesale {dollars(p.wholesale_cents)},
                x{(p.price_cents / p.wholesale_cents).toFixed(2)}
                {p.stock === null ? "" : `, stock ${p.stock}`})</b>
            </div>
          ))}
          <h3>Properties ({views.properties.length})</h3>
          {views.properties.map((p) => (
            <div className="kv" key={p.id}>
              <span>#{p.id} {p.kind}{p.colony ? ` ${p.colony}` : ""} · owner {p.owner}
                {p.tenant ? ` · tenant ${p.tenant}` : " · vacant"}</span>
              <b>{p.weekly_rent_cents ? `${dollars(p.weekly_rent_cents)}/wk · ` : ""}
                cond {Math.round(p.condition_points)}
                {p.value_cents ? ` · for sale ${dollars(p.value_cents)}` : ""}</b>
            </div>
          ))}
          <h3>Ledger, day {data.state.day} ({views.ledger.length})</h3>
          {views.ledger.length === 0 && <div className="lg">No money moved today.</div>}
          {[...views.ledger].reverse().slice(0, 60).map((r) => (
            <div className="lg" key={r.id}>
              <small>{r.reason}</small>{r.from} → {r.to} {dollars(r.amount_cents)}
            </div>
          ))}
          <h3>Metrics</h3>
          <pre className="metrics">{JSON.stringify(views.full, null, 1)}</pre>
        </div>
      )}

      {showLogs && data && (
        <div id="logs">
          <h3>Open requests ({data.requests.length})</h3>
          {data.requests.length === 0 && <div className="lg">No open requests.</div>}
          {data.requests.map((r) => (
            <div className="lg" key={r.request_id}>
              <small>Day {r.day_posted}</small>
              {requesterName(r.from_agent_id)} asked for {dollars(r.amount_cents)}
              {" "}(claimed severity {r.claimed_severity}){r.reason ? ` — ${r.reason}` : ""}
            </div>
          ))}
          <h3>Events, day {data.state.day} ({data.events.length})</h3>
          {data.events.length === 0 && <div className="lg">No events today.</div>}
          {[...data.events].reverse().map((e, i) => (
            <div className="lg" key={i}><small>{e.kind}</small>{e.text}</div>
          ))}
        </div>
      )}

      <div className="bar bot">
        <div className="chip">
          {data
            ? `${data.requests.length} open request${data.requests.length === 1 ? "" : "s"} · drag to orbit, scroll to zoom, click an agent or shop`
            : "Waiting for the API…"}
        </div>
        <div className="sp" />
        <div className="chip leg">
          {LEGEND.map(([g, name]) => (
            <span key={g} className="leg-item">
              <span className="dot" style={{ background: GROUP_HEX[g] }} />{name}
            </span>
          ))}
        </div>
      </div>
    </>
  );
}
