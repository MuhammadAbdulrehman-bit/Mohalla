import { useCallback, useEffect, useRef, useState } from "react";
import {
  API_BASE, dollars, fetchHistory, fetchThoughts, fetchTown, fetchViews,
  injectDisaster, tickDay, type AgentMode, type DisasterType, type ThoughtDay,
  type TownData, type TownViews,
} from "./api";
import { Town, groupOf, type Pick } from "./town";
import type { AgentSnapshot } from "./types";

// UI ported from Mohalla_new_UI__1.html: dark theme, header tabs
// Town / Agents / Deaths. Town = live feed | 3D map | overview.
// Agents = every agent's stats + thoughts. Deaths = who died and why.
// All numbers come from the FastAPI engine — no fake economy here.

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
type Tab = "town" | "agents" | "deaths";

function Bar({ label, value, max, color }: { label: string; value: number; max: number; color: string }) {
  return (
    <div className="r">
      <span>{label}</span>
      <i><b style={{ width: `${Math.max(0, Math.min(100, (value / max) * 100))}%`, background: color }} /></i>
      <em>{Math.round(value)}</em>
    </div>
  );
}
const kv = (k: string, v: React.ReactNode) => (
  <div className="kv" key={k}><span>{k}</span><b>{v}</b></div>
);

export default function App() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const townRef = useRef<Town | null>(null);
  const [tab, setTab] = useState<Tab>("town");
  const [data, setData] = useState<TownData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState<Pick | null>(null);
  const [feedFilter, setFeedFilter] = useState<"" | "ev" | "bad">("");
  const [showTownData, setShowTownData] = useState(false);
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
  const [allThoughts, setAllThoughts] = useState<Record<string, ThoughtDay[]>>({});
  const [expanded, setExpanded] = useState<string | null>(null);
  const [groupFilter, setGroupFilter] = useState<string>("");
  const [sort, setSort] = useState<"att" | "cash" | "name">("att");
  const [clock, setClock] = useState("07:00");

  const tickingRef = useRef(false);
  const refresh = useCallback(async () => {
    if (tickingRef.current) return; // sandbox: no mid-day state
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

  useEffect(() => {
    if (tab === "town") townRef.current?.resize();
  }, [tab]);

  const nextDay = useCallback(async () => {
    setTicking(true); tickingRef.current = true;
    try {
      const { town, note } = await tickDay(agentMode);
      setData(town);
      setError(null);
      if (note) setBanner(note);
      townRef.current?.setAgents(town.state.agents);
      if (showTownData) setViews(await fetchViews().catch(() => views));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setTicking(false); tickingRef.current = false;
    }
  }, [agentMode, showTownData, views]);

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

  // Agents tab: latest thought per agent (20 small local calls).
  useEffect(() => {
    if (tab !== "agents" || !data) return;
    let live = true;
    void Promise.all(data.state.agents.map(async (a) => {
      try { return [a.role_key, await fetchThoughts(a.role_key)] as const; }
      catch { return [a.role_key, []] as const; }
    })).then((rows) => { if (live) setAllThoughts(Object.fromEntries(rows)); });
    return () => { live = false; };
  }, [tab, data?.state.day]); // eslint-disable-line react-hooks/exhaustive-deps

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
  const statusOf = (a: AgentSnapshot) =>
    a.status !== "alive" ? `${a.status.replace("_", " ")}${a.cause_of_exit ? ` (${a.cause_of_exit})` : ""}`
      : a.is_ill ? "Ill" : a.job_status === "locked_out" ? "Out of work" : "Active";
  const incomeOf = (a: AgentSnapshot) =>
    a.weekly_income_cents > 0 ? `${dollars(a.weekly_income_cents)}/week`
      : a.role_key.startsWith("landlord") ? "Rent income" : "Shop sales";
  const alive = data?.state.agents.filter((a) => a.status === "alive") ?? [];
  const gone = data?.state.agents.filter((a) => a.status !== "alive") ?? [];
  const avg = (f: (a: AgentSnapshot) => number) =>
    alive.length ? alive.reduce((p, a) => p + f(a), 0) / alive.length : 0;
  const grocery = data?.state.prices.find((p) => p.item === "food_grocery");
  const housesOwned = views?.properties.filter((p) => p.kind === "house" && p.owner !== "town").length;
  const attention = (a: AgentSnapshot) =>
    (a.status !== "alive" ? 1000 : 0) + (a.is_ill ? 100 : 0)
    + (9 - a.food_days_left) * 10 + (100 - a.wellness) + (100 - a.patience) / 2;
  const shownAgents = [...(data?.state.agents ?? [])]
    .filter((a) => !groupFilter || groupOf(a.role_key) === groupFilter)
    .sort((x, y) => sort === "cash" ? y.cash_cents - x.cash_cents
      : sort === "name" ? x.name.localeCompare(y.name)
      : attention(y) - attention(x));
  const feedEvents = (data?.events ?? []).filter((e) =>
    !feedFilter || (feedFilter === "bad"
      ? ["illness", "eviction", "homeless", "hungry", "robbed", "attacked", "arrest", "greed"].includes(e.kind)
      : ["news", "disaster", "aid", "request", "greed"].includes(e.kind)));

  const agentCard = (a: AgentSnapshot) => {
    const rows = allThoughts[a.role_key] ?? [];
    const latest = rows[rows.length - 1];
    return (
      <div className={`card ac ${a.status !== "alive" ? "out" : ""}`} key={a.role_key}
        style={{ "--c": GROUP_HEX[groupOf(a.role_key)] } as React.CSSProperties}>
        <div className="top">
          <span className="dot" style={{ background: GROUP_HEX[groupOf(a.role_key)] }} />
          <h4>{a.name}</h4>
          <span className={`tag ${a.is_ill || a.status !== "alive" ? "warn" : ""}`}>{statusOf(a)}</span>
        </div>
        <div className="m">{a.role_key}{a.persona_tag ? ` · ${a.persona_tag}` : ""}</div>
        {kv("Cash", dollars(a.cash_cents))}
        {kv("Income", incomeOf(a))}
        {kv("Home", a.home_type)}
        {kv("Properties", a.properties_owned)}
        <Bar label="Food days" value={a.food_days_left} max={9} color="#d9743c" />
        <Bar label="Wellness" value={a.wellness} max={100} color="#5cc08c" />
        <Bar label="Patience" value={a.patience} max={100} color="#6ea8e8" />
        {latest?.thoughts.length
          ? <div className="tho">“{latest.thoughts[latest.thoughts.length - 1]}”
              <div className="m">Day {latest.day} · {latest.source} · did {latest.action ?? "—"}</div></div>
          : <div className="tho m">No thought recorded yet.</div>}
        <button onClick={() => setExpanded(expanded === a.role_key ? null : a.role_key)}>
          {expanded === a.role_key ? "Hide thoughts" : `All thoughts (${rows.length} days)`}
        </button>
        {expanded === a.role_key && (
          <div id="th">
            {[...rows].reverse().map((t, i) => (
              <div className="thought" key={i}>
                <small>Day {t.day} · {t.source} · did {t.action ?? "—"}</small>
                {t.thoughts.length ? t.thoughts.map((x, j) => <div key={j}>💭 {x}</div>)
                  : <div className="m">(no thought recorded)</div>}
              </div>
            ))}
          </div>
        )}
      </div>
    );
  };

  return (
    <>
      <header id="hd">
        <div className="brand">Mohalla</div>
        <nav id="tabs" role="tablist" aria-label="Views">
          {(["town", "agents", "deaths"] as Tab[]).map((t) => (
            <button key={t} className="tab" role="tab" aria-selected={tab === t}
              onClick={() => setTab(t)}>
              {t === "town" ? "Town" : t === "agents" ? "Agents" : "Deaths"}
              {t === "deaths" && gone.length > 0 && <b>{gone.length}</b>}
            </button>
          ))}
        </nav>
        <div className="sp" />
        <div id="clk">Day <b>{data?.state.day ?? "–"}</b> · {clock}</div>
        <select className="mode" value={agentMode} aria-label="Who decides each day"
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
        <button id="nx" onClick={() => void nextDay()}
          disabled={ticking || !data || !!data.state.ending_label}>
          {data?.state.ending_label ? "Run ended"
            : ticking ? (agentMode === "groq" ? "Agents thinking…" : "Ticking…") : "Next day"}
        </button>
      </header>

      {error && (
        <div className="card errbar" role="alert">
          Can't reach the API at {API_BASE} ({error}). Start it: <code>uvicorn api.main:app --reload --port 8000</code>
        </div>
      )}

      <main id="town" style={{ display: tab === "town" ? undefined : "none" }}>
        <aside className="col">
          <section className="card feed">
            <div className="ph">
              <h3>Live feed <span>day {data?.state.day ?? "–"}</span></h3>
              <span>
                {([["", "All"], ["ev", "Events"], ["bad", "Alerts"]] as const).map(([f, label]) => (
                  <button key={label} className="chip" aria-pressed={feedFilter === f}
                    onClick={() => setFeedFilter(f)}>{label}</button>
                ))}
              </span>
            </div>
            <div className="scroll">
              {(data?.requests.length ?? 0) > 0 && (
                <div className="m">Open requests ({data!.requests.length})</div>
              )}
              {data?.requests.map((r) => (
                <div className="lg ev" key={r.request_id}>
                  <small>Day {r.day_posted}</small>
                  {requesterName(r.from_agent_id)} asks {dollars(r.amount_cents)} (severity {r.claimed_severity}/5): {r.reason}
                </div>
              ))}
              {feedEvents.length === 0 && <div className="lg">Nothing logged yet today.</div>}
              {Object.entries(feedEvents.reduce<Record<string, { kind: string; text: string; n: number }>>(
                (acc, e) => {
                  const k = `${e.kind}|${e.text}`;
                  acc[k] = acc[k] ?? { kind: e.kind, text: e.text, n: 0 };
                  acc[k].n += 1;
                  return acc;
                }, {})).reverse().map(([k, e]) => (
                <div className="lg" key={k}><small>{e.kind}</small>{e.text}{e.n > 1 ? ` ×${e.n}` : ""}</div>
              ))}
            </div>
          </section>
        </aside>

        <section id="map">
          <canvas id="cv" ref={canvasRef} />
          <div className="card" id="leg">
            {LEGEND.map(([g, label]) => (
              <span key={g}><span className="dot" style={{ background: GROUP_HEX[g] }} />{label}</span>
            ))}
            <span className="m">Click an agent or shop.</span>
          </div>
          {banner && (
            <div className="card" id="toast" role="status">
              {banner} <button aria-label="Dismiss" onClick={() => setBanner(null)}>×</button>
            </div>
          )}
          {data?.state.ending_label && (
            <div className="card" id="end"><b>{data.state.ending_label}</b></div>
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
                <Bar label="Wellness" value={agent.wellness} max={100} color="#5cc08c" />
                <Bar label="Patience" value={agent.patience} max={100} color="#6ea8e8" />
                <button id="tb" onClick={() => setShowThoughts((s) => !s)}>
                  {showThoughts ? "Hide thoughts" : "Show thoughts"}
                </button>
                {showThoughts && (
                  <div id="th">
                    {thoughts.length === 0 && (
                      <div className="m">No thoughts yet — run a day (Groq/Stub for real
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
                    {kv("Markup", p.wholesale_cents ? `${Math.round((p.price_cents / p.wholesale_cents - 1) * 100)}%` : "–")}
                    {kv("Stock", p.stock ?? "–")}
                  </div>
                ))}
                {seller && kv("Owner", seller)}
                {!seller && <div className="m">Click an agent for stats and thoughts.</div>}
              </>}
            </div>
          )}
          <div className="card" id="dock">
            <span className="dl">Inject event</span>
            <select className="mode" value={target} aria-label="Disaster target"
              onChange={(e) => setTarget(e.target.value)}>
              <option value="">Target: random eligible</option>
              {alive.map((a) => <option key={a.role_key} value={a.role_key}>{a.role_key}</option>)}
            </select>
            <button className="dis" data-e="quake" disabled={!data || injecting !== null}
              onClick={() => void disaster("earthquake")}>Earthquake</button>
            <button className="dis" data-e="outbreak" disabled={!data || injecting !== null}
              onClick={() => void disaster("outbreak")}>Outbreak</button>
            <button className="dis" data-e="job" disabled={!data || injecting !== null}
              onClick={() => void disaster("unemployment")}>Job loss</button>
            <button className="dis" data-e="shock" disabled={!data || injecting !== null}
              onClick={() => void disaster("price_shock")}>Price shock</button>
          </div>
        </section>

        <aside className="col">
          <section className="card pn">
            <h3>Village overview</h3>
            <div id="kp">
              <div className="kt"><b>{data ? `${data.state.alive_count}/20` : "–"}</b><small>Alive</small></div>
              <div className="kt"><b>{data ? data.metrics.gini.toFixed(2) : "–"}</b><small>Inequality</small></div>
              <div className="kt"><b>{grocery ? dollars(grocery.price_cents) : "–"}</b><small>Grocery</small></div>
            </div>
            {kv("Aid given", data ? dollars(data.metrics.aid_given_cents) : "–")}
            {kv("Ill", alive.filter((a) => a.is_ill).length)}
            {kv("Out of work", alive.filter((a) => a.job_status === "locked_out").length)}
            {kv("Homeless", alive.filter((a) => a.home_type === "homeless").length)}
            {kv("Open requests", data?.requests.length ?? "–")}
            {kv("Ledger", data?.state.money.ok ? "OK ✅" : "check ⚠️")}
            {housesOwned !== undefined && kv("Houses owned", `${housesOwned} / 8`)}
          </section>
          <section className="card pn">
            <h3>Village wellbeing</h3>
            <Bar label="Wellness" value={avg((a) => a.wellness)} max={100} color="#5cc08c" />
            <Bar label="Patience" value={avg((a) => a.patience)} max={100} color="#6ea8e8" />
            <Bar label="Food days" value={avg((a) => a.food_days_left)} max={9} color="#d9743c" />
          </section>
          <section className="card pn">
            <h3>Who holds the cash</h3>
            {LEGEND.map(([g, label]) => {
              const total = alive.reduce((p, a) => p + a.cash_cents, 0) || 1;
              const v = alive.filter((a) => groupOf(a.role_key) === g)
                .reduce((p, a) => p + a.cash_cents, 0) / total * 100;
              return <Bar key={g} label={label} value={v} max={100} color={GROUP_HEX[g]} />;
            })}
          </section>
          <section className="card pn">
            <h3>Town data</h3>
            <button onClick={async () => {
              if (!showTownData) setViews(await fetchViews().catch(() => null));
              setShowTownData((s) => !s);
            }}>{showTownData ? "Hide" : "Show"} prices, properties, ledger, metrics</button>
            {showTownData && views && <>
              <div className="m" style={{ marginTop: 10 }}>Prices &amp; markup (gouging check)</div>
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
          </section>
        </aside>
      </main>

      {tab === "agents" && (
        <section className="view">
          <div className="vh">
            <h2>Agents</h2>
            <span className="m">{alive.length} alive · {gone.length} gone · day {data?.state.day ?? "–"}</span>
            <button className="chip" aria-pressed={groupFilter === ""}
              onClick={() => setGroupFilter("")}>All</button>
            {LEGEND.map(([g, label]) => (
              <button key={g} className="chip" aria-pressed={groupFilter === g}
                onClick={() => setGroupFilter(g)}>{label}</button>
            ))}
            <select className="mode" value={sort} aria-label="Sort agents"
              onChange={(e) => setSort(e.target.value as typeof sort)}>
              <option value="att">Needs attention first</option>
              <option value="cash">Cash, high to low</option>
              <option value="name">Name</option>
            </select>
          </div>
          <div className="grid">{shownAgents.map(agentCard)}</div>
        </section>
      )}

      {tab === "deaths" && (
        <section className="view">
          <div className="vh">
            <h2>Deaths</h2>
            <span className="m">
              {gone.length === 0 ? "Nobody has died or left yet."
                : `${gone.length} gone of 20 · ${alive.length} still in town · day ${data?.state.day}`}
            </span>
          </div>
          {gone.length === 0
            ? <div className="card empty">Everyone is still here. Inject an outbreak from the Town tab if you want to change that.</div>
            : <div className="grid">{gone.map(agentCard)}</div>}
        </section>
      )}
    </>
  );
}
