import { useCallback, useEffect, useRef, useState } from "react";
import { API_BASE, dollars, fetchTown, tickDay, type TownData } from "./api";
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
      const town = await tickDay();
      setData(town);
      setError(null);
      townRef.current?.setAgents(town.state.agents);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setTicking(false);
    }
  }, []);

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
        <div className="chip"><b>Mohalla</b></div>
        <div className="chip">
          {data ? <>Day <b>{data.state.day}</b> · alive <b>{data.state.alive_count}</b>/20</> : "Loading…"}
        </div>
        {data && (
          <div className="chip">
            money {data.state.money.ok ? "✓" : "✗"} · gini {data.metrics.gini.toFixed(2)} ·
            aid given {dollars(data.metrics.aid_given_cents)}
          </div>
        )}
        <div className="sp" />
        <button onClick={() => void nextDay()} disabled={ticking || !data}>
          {ticking ? "Ticking…" : "Next day ▸"}
        </button>
        <button onClick={() => setShowStats((s) => !s)}>Agent stats</button>
        <button onClick={() => void refresh()}>Refresh</button>
        <button onClick={() => setShowLogs((s) => !s)}>
          Logs{data ? ` (${data.events.length + data.requests.length})` : ""}
        </button>
      </div>

      {error && (
        <div className="chip error">
          Cannot reach the FastAPI API at {API_BASE} ({error}). Start it from the repo root:
          <code> python -m api.serve --days 7 --seed 1 --port 8000</code> — retrying every 3s.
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
