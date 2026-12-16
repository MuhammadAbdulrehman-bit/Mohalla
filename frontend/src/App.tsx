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


const tone = (v: number) => v >= 66 ? "#3fd0a0" : v >= 40 ? "#ffb627" : "#ff6a55";

// Body scan from the design file, driven by real stats:
// hunger derived from food_days_left, cash/runway from the ledger state.
function Scan({ a, hunger, run }: { a: AgentSnapshot; hunger: number; run: number }) {
  const on = a.status === "alive", W = a.wellness, P = a.patience, H = hunger;
  const tp = tone(P), tw = tone(W), th = tone(100 - H);
  const bp = W < 40 ? .55 : W < 65 ? .85 : 1.2;
  const n = Math.max(0, Math.min(7, Math.round(Math.log10(Math.max(a.cash_cents / 100, 0) + 1) * 2)));
  const lab = (x: number, y: number, t: string, al: string) => (
    <text x={x} y={y} textAnchor={al as never} fontSize="10" fontWeight="700" letterSpacing=".09em" fill="#b39a94">{t}</text>);
  const val = (x: number, y: number, t: string, c: string, al: string) => (
    <text x={x} y={y} textAnchor={al as never} fontFamily="Fraunces,Georgia,serif" fontSize="23" fontWeight="700" fill={c}>{t}</text>);
  return (
    <svg viewBox="0 0 300 330" className={on ? "" : "off"} role="img" aria-label={`Condition scan of ${a.name}`}>
      <defs>
        <clipPath id={`hc${a.agent_id}`}><circle cx="150" cy="56" r="24" /></clipPath>
        <linearGradient id={`sg${a.agent_id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffd27a" stopOpacity="0" />
          <stop offset="1" stopColor="#ffd27a" stopOpacity=".3" />
        </linearGradient>
      </defs>
      <g className={on && W < 40 ? "slump" : ""}>
        <g strokeLinecap="round" fill="none" stroke="rgba(255,214,170,.17)" strokeWidth="13">
          <path d="M118 100L96 178M182 100L204 178" />
          <path d="M138 206L134 290M162 206L166 290" strokeWidth="15" />
        </g>
        <path d="M120 92Q150 84 180 92L176 204Q150 212 124 204Z" fill="rgba(255,214,170,.09)" stroke="rgba(255,226,190,.6)" strokeWidth="1.3" />
        <rect x="144" y="76" width="12" height="12" fill="rgba(255,214,170,.2)" />
        <g className={on && P < 20 ? "shk" : ""}>
          <circle cx="150" cy="56" r="24" fill="rgba(255,214,170,.09)" />
          <g clipPath={`url(#hc${a.agent_id})`}>
            <rect className="heat" x="124" y="30" width="52" height="52" fill={tp} opacity=".8"
              style={{ "--h": (100 - P) / 100 } as React.CSSProperties} />
          </g>
          <circle cx="150" cy="56" r="24" fill="none" stroke="rgba(255,226,190,.6)" strokeWidth="1.3" />
          {on && P < 35 && [0, 1, 2].map((i) => (
            <path key={i} className="stm" style={{ animationDelay: `${i * .7}s` }}
              d={`M${138 + i * 12} 26q-4 -6 0 -11t0 -10`} fill="none" stroke={tp} strokeWidth="2" strokeLinecap="round" />
          ))}
        </g>
      </g>
      <ellipse cx="156" cy="160" rx="17" ry="13" fill={th} opacity={(.22 + H / 150).toFixed(2)} stroke={th} strokeWidth="1.2" />
      {on && H > 55 && [0, .8].map((d) => (
        <ellipse key={d} className="grl" style={{ animationDelay: `${d}s` }} cx="156" cy="160" rx="17" ry="13" fill="none" stroke={th} strokeWidth="1.6" />
      ))}
      <g transform="translate(146 118)">
        <path className={on ? "beat" : ""} style={{ "--bp": `${bp}s`, filter: `drop-shadow(0 0 6px ${tw})` } as React.CSSProperties}
          d="M0 -5C-2 -12-13 -10-13 -2C-13 6 0 12 0 17C0 12 13 6 13 -2C13 -10 2 -12 0 -5Z" fill={on ? tw : "#6b5560"} />
      </g>
      {n ? Array.from({ length: n }, (_, i) => (
        <ellipse key={i} cx={214 + (i % 2 ? 1.5 : -1.5)} cy={286 - i * 5.5} rx="15" ry="5.5"
          fill="#e3a94d" stroke="#8a5d22" strokeWidth="1.2" />
      )) : <ellipse cx="214" cy="286" rx="15" ry="5.5" fill="none" stroke="#ff6a55" strokeDasharray="3 3" />}
      <path className="ecg" d={on ? "M72 118H90L95 106L101 130L106 110L110 118H132" : "M72 118H132"}
        fill="none" stroke={on ? tw : "#6b5560"} strokeWidth="1.7" strokeLinejoin="round" />
      <path d="M72 166H138" stroke={th} strokeWidth="1.3" strokeDasharray="2 3" opacity=".8" />
      <path d="M174 50H226" stroke={tp} strokeWidth="1.3" strokeDasharray="2 3" opacity=".8" />
      {lab(14, 104, "WELLNESS", "start")}{val(14, 127, on ? String(Math.round(W)) : "—", on ? tw : "#86706b", "start")}
      {lab(14, 152, "HUNGER", "start")}{val(14, 175, on ? String(Math.round(H)) : "—", on ? th : "#86706b", "start")}
      {lab(286, 34, "PATIENCE", "end")}{val(286, 57, on ? String(Math.round(P)) : "—", on ? tp : "#86706b", "end")}
      {lab(286, 238, "CASH", "end")}{val(286, 261, dollars(a.cash_cents), run < 7 ? "#ff6a55" : "#ffb627", "end")}
      <text x="286" y="279" textAnchor="end" fontSize="11" fontWeight="700"
        fill={run < 7 ? "#ff6a55" : run < 14 ? "#ffb627" : "#b39a94"}>
        {run >= 100 ? "99+" : Math.round(run)} days left</text>
      {on ? <rect className="scn" x="0" y="-40" width="300" height="40" fill={`url(#sg${a.agent_id})`} />
        : <text x="150" y="318" textAnchor="middle" fontSize="10" fontWeight="700" letterSpacing=".2em" fill="#86706b">NO SIGNAL</text>}
    </svg>
  );
}

function GraveArt({ a }: { a: AgentSnapshot }) {
  const fs = Math.max(8, Math.min(15, Math.floor(50 / (a.name.length * .58))));
  return (
    <svg viewBox="0 0 200 150" role="img" aria-label={`Tombstone of ${a.name}`}>
      <defs><linearGradient id={`st${a.agent_id}`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stopColor="#c9bcae" /><stop offset="1" stopColor="#8a7a70" /></linearGradient></defs>
      <circle className="moon" cx="164" cy="30" r="12" fill="#ffeccf" />
      <ellipse className="mist" cx="60" cy="122" rx="120" ry="8" fill="#d9b9a0" opacity=".1" />
      <path d="M-400 126Q100 110 600 126V300H-400Z" fill="#170f12" />
      <g opacity=".5"><path d="M22 130V108Q22 98 32 98Q42 98 42 108V130Z" fill="#6b5560" />
        <path d="M158 130V112Q158 104 166 104Q174 104 174 112V130Z" fill="#6b5560" /></g>
      <g className="gs">
        <path d="M70 130V64Q70 38 100 38Q130 38 130 64V130Z" fill={`url(#st${a.agent_id})`} stroke="rgba(255,255,255,.2)" />
        <path d="M100 47v14M94 53h12" stroke="#4d3f38" strokeWidth="2.2" strokeLinecap="round" opacity=".7" />
        <text x="100" y="87" textAnchor="middle" fontFamily="Fraunces,Georgia,serif" fontWeight="700" fontSize={fs} fill="#fff" opacity=".3">{a.name}</text>
        <text x="100" y="86" textAnchor="middle" fontFamily="Fraunces,Georgia,serif" fontWeight="700" fontSize={fs} fill="#3b2e29">{a.name}</text>
      </g>
      <ellipse cx="100" cy="130" rx="38" ry="6" fill="#26191c" />
      <circle cx="84" cy="130" r="1.8" fill="#ffb627" /><circle cx="119" cy="131" r="1.8" fill="#ff6a55" />
    </svg>
  );
}

function LeaveArt({ a }: { a: AgentSnapshot }) {
  return (
    <svg viewBox="0 0 200 150" role="img" aria-label={`${a.name} left town`}>
      <circle cx="178" cy="112" r="34" fill="#ffb627" opacity=".16" />
      <path d="M-400 118H600V300H-400Z" fill="#1e141a" />
      <path className="rd" d="M-400 136H600" stroke="#b39a94" strokeWidth="2" opacity=".5" />
      <g opacity=".5"><path d="M20 118V92L38 78L56 92V118Z" fill="#3b2a33" />
        <rect x="33" y="98" width="10" height="20" fill="#160e12" /><rect x="24" y="96" width="7" height="7" fill="#160e12" /></g>
      <g className="sw"><rect x="82" y="78" width="46" height="36" rx="7" fill="#c98a39" />
        <path d="M96 78v-7Q96 66 101 66h8Q114 66 114 71v7" fill="none" stroke="#8a5d22" strokeWidth="3.5" strokeLinecap="round" />
        <path d="M94 78v36M116 78v36" stroke="#8a5d22" strokeWidth="3" opacity=".6" />
        <rect x="101" y="92" width="8" height="8" rx="2" fill="#f0d08a" /></g>
      <g className="ar" fill="none" stroke="#ffb627" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round">
        <path d="M146 88l10 10l-10 10" /><path d="M158 88l10 10l-10 10" opacity=".55" /></g>
    </svg>
  );
}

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
  const [groupFilter, setGroupFilter] = useState<string>("");
  const [sort, setSort] = useState<"att" | "def" | "well" | "pat" | "cash">("att");
  const [panels, setPanels] = useState<{ l: boolean; r: boolean }>(() => {
    try { return JSON.parse(localStorage.getItem("mohalla.panels") || "") || { l: true, r: true }; }
    catch { return { l: true, r: true }; }
  });
  const [cur, setCur] = useState(0);
  const [flipped, setFlipped] = useState<string | null>(null);
  const swipeX = useRef<number | null>(null);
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
  }, [tab, panels]);
  useEffect(() => {
    try { localStorage.setItem("mohalla.panels", JSON.stringify(panels)); } catch { /* private mode */ }
  }, [panels]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (/SELECT|INPUT|TEXTAREA/.test(tag) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (tab === "town") {
        if (e.key === "[") setPanels((p) => ({ ...p, l: !p.l }));
        else if (e.key === "]") setPanels((p) => ({ ...p, r: !p.r }));
        else if (e.key === "f" || e.key === "F")
          setPanels((p) => { const o = p.l || p.r; return { l: !o, r: !o }; });
      } else if (tab === "agents") {
        if (e.key === "ArrowRight") setCur((c) => c + 1);
        if (e.key === "ArrowLeft") setCur((c) => c - 1);
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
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
  const hungerOf = (a: AgentSnapshot) => Math.round((1 - a.food_days_left / 9) * 100);
  const runOf = (a: AgentSnapshot) =>
    a.cash_cents / ((grocery?.price_cents ?? 400) + (a.role_key.startsWith("landlord") ? 0 : 1200 / 7));
  const riskOf = (a: AgentSnapshot) => a.status !== "alive" ? -1
    : (a.is_ill ? 3 : 0) + (hungerOf(a) > 70 ? 2 : hungerOf(a) > 55 ? 1 : 0)
    + (a.wellness < 50 ? 2 : 0) + (a.patience < 30 ? 2 : 0)
    + (runOf(a) < 7 ? 2 : runOf(a) < 14 ? 1 : 0)
    + (a.job_status === "locked_out" ? 1 : 0);
  const flagOf = (a: AgentSnapshot) => a.status !== "alive" ? statusOf(a)
    : a.is_ill ? "Ill" : hungerOf(a) > 70 ? "Starving" : a.wellness < 50 ? "Weak"
    : a.patience < 30 ? "Angry" : a.job_status === "locked_out" ? "No job"
    : runOf(a) < 7 ? "Broke" : "";
  const shownAgents = [...(data?.state.agents ?? [])]
    .filter((a) => !groupFilter || groupOf(a.role_key) === groupFilter)
    .sort((x, y) => ((y.status === "alive" ? 1 : 0) - (x.status === "alive" ? 1 : 0))
      || (sort === "cash" ? x.cash_cents - y.cash_cents
        : sort === "def" ? x.agent_id - y.agent_id
        : sort === "well" ? x.wellness - y.wellness
        : sort === "pat" ? x.patience - y.patience
        : riskOf(y) - riskOf(x) || x.agent_id - y.agent_id));
  const curIdx = Math.max(0, Math.min(cur, shownAgents.length - 1));
  const HIDDEN_KINDS = ["action_order", "day_end"];
  const ALERT_KINDS = ["illness", "eviction", "homeless", "hungry", "robbed",
    "attacked", "arrest", "greed", "death", "disaster"];
  const feedEvents = (data?.events ?? []).filter((e) =>
    !HIDDEN_KINDS.includes(e.kind) &&
    (!feedFilter || (feedFilter === "bad"
      ? ALERT_KINDS.includes(e.kind)
      : !ALERT_KINDS.includes(e.kind))));
  // Log grouped by day, newest day first; duplicates collapsed per day.
  const logDays = [...new Set(feedEvents.map((e) => e.day))].sort((a, b) => b - a)
    .map((day) => {
      const rows = new Map<string, { kind: string; text: string; n: number }>();
      for (const e of feedEvents.filter((x) => x.day === day)) {
        const who = e.agent_id
          ? data?.state.agents.find((a) => a.agent_id === e.agent_id)?.role_key
          : null;
        const text = who && !e.text.includes(who) ? `${who}: ${e.text}` : e.text;
        const k = `${e.kind}|${text}`;
        const row = rows.get(k) ?? { kind: e.kind, text, n: 0 };
        row.n += 1; rows.set(k, row);
      }
      return { day, rows: [...rows.values()].reverse() };
    });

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

      <main id="town" className={`${panels.l ? "" : "hl"} ${panels.r ? "" : "hr"}`}
        style={{ display: tab === "town" ? undefined : "none" }}>
        <aside className="col">
          <section className="card feed">
            <div className="ph">
              <h3>Logs <span>day {data?.state.day ?? "–"}</span></h3>
              <span>
                {([["", "All"], ["ev", "Events"], ["bad", "Alerts"]] as const).map(([f, label]) => (
                  <button key={label} className="chip" aria-pressed={feedFilter === f}
                    onClick={() => setFeedFilter(f)}>{label}</button>
                ))}
              </span>
            </div>
            <div className="scroll">
              {(data?.requests.length ?? 0) > 0 && feedFilter !== "bad" && <>
                <div className="dayhead">Open requests ({data!.requests.length})</div>
                {data!.requests.map((r) => (
                  <div className="lg ev" key={r.request_id}>
                    {requesterName(r.from_agent_id)} asks {dollars(r.amount_cents)}
                    {" "}(severity {r.claimed_severity}/5, day {r.day_posted}): {r.reason}
                  </div>
                ))}
              </>}
              {logDays.length === 0 && <div className="lg">Nothing logged yet. Run a day.</div>}
              {logDays.map(({ day, rows }) => (
                <div key={day}>
                  <div className="dayhead">Day {day}</div>
                  {rows.map((e, i) => (
                    <div className={`lg ${ALERT_KINDS.includes(e.kind) ? "bad" : "ev"}`} key={i}>
                      <small>{e.kind.replace(/_/g, " ")}</small>
                      {e.text}{e.n > 1 ? ` ×${e.n}` : ""}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          </section>
        </aside>

        <section id="map">
          <canvas id="cv" ref={canvasRef} /><div id="vg" />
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
            <button className="pt" aria-pressed={panels.l} aria-label="Toggle feed panel"
              title="Feed panel  ( [ )" onClick={() => setPanels((p) => ({ ...p, l: !p.l }))}>
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="2" y="3" width="14" height="12" rx="2.5" /><path d="M7 3v12" /></svg>
            </button>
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
            <button className="pt" aria-pressed={panels.r} aria-label="Toggle overview panel"
              title="Overview panel  ( ] )" onClick={() => setPanels((p) => ({ ...p, r: !p.r }))}>
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="2" y="3" width="14" height="12" rx="2.5" /><path d="M11 3v12" /></svg>
            </button>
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
            <button className="chip" aria-pressed={groupFilter === ""}
              onClick={() => { setGroupFilter(""); setCur(0); }}>All</button>
            {LEGEND.map(([g, label]) => (
              <button key={g} className="chip" aria-pressed={groupFilter === g}
                onClick={() => { setGroupFilter(g); setCur(0); }}>
                <span className="dot" style={{ background: GROUP_HEX[g] }} />{label}</button>
            ))}
            <select className="mode" value={sort} aria-label="Sort agents"
              onChange={(e) => { setSort(e.target.value as typeof sort); setCur(0); }}>
              <option value="att">Needs attention first</option>
              <option value="def">Default order</option>
              <option value="well">Lowest wellness</option>
              <option value="pat">Lowest patience</option>
              <option value="cash">Least cash</option>
            </select>
            <span className="m">{shownAgents.length ? curIdx + 1 : 0} of {shownAgents.length}.{" "}
              {alive.filter((a) => riskOf(a) >= 2).length
                ? `${alive.filter((a) => riskOf(a) >= 2).length} need attention`
                : "Everyone is doing fine"}</span>
          </div>
          <div id="ag"
            onPointerDown={(e) => { swipeX.current = e.clientX; }}
            onPointerUp={(e) => {
              if (swipeX.current !== null && Math.abs(e.clientX - swipeX.current) > 50)
                setCur(curIdx + (e.clientX < swipeX.current ? 1 : -1));
              swipeX.current = null;
            }}>
            {shownAgents.map((a, i) => {
              const o = i - curIdx, ao = Math.abs(o);
              const rows = allThoughts[a.role_key] ?? [];
              const latest = rows[rows.length - 1];
              const flag = flagOf(a);
              return (
                <article key={a.role_key}
                  className={`dk ${o === 0 ? "ctr" : ""} ${riskOf(a) >= 4 ? "crit" : ""} ${a.status !== "alive" ? "out" : ""} ${flipped === a.role_key ? "flip" : ""}`}
                  style={{ "--c": GROUP_HEX[groupOf(a.role_key)],
                    transform: `translateX(calc(-50% + ${o * 270}px)) translateZ(${-ao * 90}px) rotateY(${-o * 16}deg) scale(${1 - ao * .06})`,
                    opacity: ao > 2 ? 0 : 1 - ao * .22, zIndex: 20 - ao,
                    visibility: ao > 2 ? "hidden" : "visible" } as React.CSSProperties}
                  onClick={() => { if (o !== 0) setCur(i);
                    else setFlipped(flipped === a.role_key ? null : a.role_key); }}
                  onPointerMove={(e) => {
                    if (o !== 0) return;
                    const r = e.currentTarget.getBoundingClientRect();
                    const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
                    e.currentTarget.style.setProperty("--ry", `${(x - .5) * 16}deg`);
                    e.currentTarget.style.setProperty("--rx", `${(.5 - y) * 16}deg`);
                    e.currentTarget.style.setProperty("--mx", `${x * 100}%`);
                    e.currentTarget.style.setProperty("--my", `${y * 100}%`);
                  }}
                  onPointerLeave={(e) => {
                    e.currentTarget.style.setProperty("--rx", "0deg");
                    e.currentTarget.style.setProperty("--ry", "0deg");
                  }}>
                  <div className="tw"><div className="in">
                    <div className="f">
                      <div className="hd2">
                        <div><h4>{a.name}</h4>
                          <div className="m">{a.role_key} · {LEGEND.find(([g]) => g === groupOf(a.role_key))?.[1]}</div></div>
                        <span className={`tag ${a.status === "alive" && flag ? "warn" : a.is_ill || a.status !== "alive" ? "warn" : ""}`}>
                          {a.status === "alive" && flag ? flag : statusOf(a)}</span>
                      </div>
                      <div className="stg"><Scan a={a} hunger={hungerOf(a)} run={runOf(a)} /></div>
                      <div className="ministats">
                        <span>Cash <b>{dollars(a.cash_cents)}</b></span>
                        <span>Income <b>{incomeOf(a)}</b></span>
                        <span>Food <b>{a.food_days_left}d</b></span>
                        <span>Home <b>{a.home_type}</b></span>
                        <span>Props <b>{a.properties_owned}</b></span>
                        <span>Job <b>{a.job_status}</b></span>
                      </div>
                      <div className="tho">
                        <small>💭 Thought{latest ? ` · day ${latest.day} · ${latest.source} · did ${latest.action ?? "—"}` : ""}</small>
                        {latest?.thoughts.length
                          ? latest.thoughts.map((t, j) => <div key={j}>“{t}”</div>)
                          : <div className="m">No thought recorded yet — run a day first
                              (Groq/Stub for real thinking).</div>}
                      </div>
                      <div className="ft">
                        <button onClick={(e) => { e.stopPropagation(); setFlipped(flipped === a.role_key ? null : a.role_key); }}>Details ↻ flip</button>
                        {a.status === "alive" && (
                          <button className="pri" onClick={(e) => {
                            e.stopPropagation(); setPick({ kind: "agent", roleKey: a.role_key }); setTab("town");
                            setTimeout(() => townRef.current?.focusAgent(a.role_key), 250);
                          }}>On map</button>)}
                      </div>
                    </div>
                    <div className="f bk">
                      <h4>{a.name}</h4>
                      <div className="m">{a.role_key}{a.persona_tag ? ` · ${a.persona_tag}` : ""}</div>
                      {kv("Status", statusOf(a))}
                      {kv("Cash", dollars(a.cash_cents))}
                      {kv("Income", incomeOf(a))}
                      {kv("Money left", `${runOf(a) >= 100 ? "99+" : Math.round(runOf(a))} days`)}
                      {kv("Home", a.home_type)}
                      {kv("Properties owned", a.properties_owned)}
                      {kv("Job", a.job_status)}
                      {kv("Food days", a.food_days_left)}
                      <div className="m" style={{ marginTop: 12 }}>
                        Thoughts ({rows.length} days)</div>
                      {[...rows].reverse().slice(0, 6).map((t, j) => (
                        <div className="thought" key={j}>
                          <small>Day {t.day} · {t.source} · did {t.action ?? "—"}</small>
                          {t.thoughts.length ? t.thoughts.map((x, k) => <div key={k}>💭 {x}</div>)
                            : <div className="m">(no thought recorded)</div>}
                        </div>
                      ))}
                      <div className="ft">
                        <button onClick={(e) => { e.stopPropagation(); setFlipped(null); }}>Back ↻</button>
                        {a.status === "alive" && (
                          <button className="pri" onClick={(e) => {
                            e.stopPropagation(); setPick({ kind: "agent", roleKey: a.role_key }); setTab("town");
                            setTimeout(() => townRef.current?.focusAgent(a.role_key), 250);
                          }}>On map</button>)}
                      </div>
                    </div>
                  </div></div>
                </article>
              );
            })}
            {shownAgents.length === 0 && (
              <div className="card empty" style={{ margin: "40px auto" }}>No agents in this group.</div>)}
          </div>
          <div id="dkc">
            <button id="pva" aria-label="Previous agent" onClick={() => setCur(curIdx - 1)}>‹</button>
            <div id="dots">
              {shownAgents.map((a, i) => (
                <button key={a.role_key} aria-label={a.name}
                  className={`dt ${riskOf(a) >= 4 ? "crit" : riskOf(a) >= 2 ? "warn" : ""} ${a.status !== "alive" ? "out" : ""} ${i === curIdx ? "on" : ""}`}
                  style={{ "--c": GROUP_HEX[groupOf(a.role_key)] } as React.CSSProperties}
                  onClick={() => setCur(i)}>{a.name[0]}</button>
              ))}
            </div>
            <button id="nxa" aria-label="Next agent" onClick={() => setCur(curIdx + 1)}>›</button>
          </div>
        </section>
      )}

      {tab === "deaths" && (
        <section className="view">
          <div className="vh">
            <h2>Deaths</h2>
            <span className="m">
              {gone.filter((a) => a.status === "dead").length} died,{" "}
              {gone.filter((a) => a.status !== "dead").length} left town
            </span>
          </div>
          {gone.filter((a) => a.status === "dead").length === 0
            ? <div className="card empty"><h2>No one has died yet</h2>
                <div className="m">Deaths appear here on the day they happen. Trigger an
                outbreak on the Town tab to see how the town copes.</div>
                <button onClick={() => setTab("town")}>Go to Town</button></div>
            : <div className="grid">
                {gone.filter((a) => a.status === "dead").map((a) => (
                  <article className="card dd" key={a.role_key}
                    style={{ "--c": GROUP_HEX[groupOf(a.role_key)] } as React.CSSProperties}>
                    <div className="sc gv"><GraveArt a={a} />
                      <span className="tag gray">{a.cause_of_exit ?? "dead"}</span></div>
                    <div className="bd"><h4>{a.name}</h4>
                      <div className="m">{a.role_key} · {LEGEND.find(([g]) => g === groupOf(a.role_key))?.[1]}</div>
                      <div className="cz" style={{ "--k": "#ff6a55" } as React.CSSProperties}>
                        {a.cause_of_exit === "disease" ? "Died of illness"
                          : a.cause_of_exit === "starvation" ? "Died of starvation"
                          : a.cause_of_exit === "violence" ? "Killed"
                          : `Died (${a.cause_of_exit ?? "unknown"})`}</div>
                      {kv("Cash at the end", dollars(a.cash_cents))}
                      {kv("Properties owned", a.properties_owned)}
                    </div>
                  </article>
                ))}
              </div>}
          {gone.filter((a) => a.status !== "dead").length > 0 && <>
            <h3 className="gh">Left town</h3>
            <div className="grid">
              {gone.filter((a) => a.status !== "dead").map((a) => (
                <article className="card dd" key={a.role_key}
                  style={{ "--c": GROUP_HEX[groupOf(a.role_key)] } as React.CSSProperties}>
                  <div className="sc lf"><LeaveArt a={a} />
                    <span className="tag gray">{a.cause_of_exit ?? a.status}</span></div>
                  <div className="bd"><h4>{a.name}</h4>
                    <div className="m">{a.role_key} · {LEGEND.find(([g]) => g === groupOf(a.role_key))?.[1]}</div>
                    <div className="cz" style={{ "--k": "#ffb627" } as React.CSSProperties}>
                      {a.cause_of_exit === "exodus" ? "Left after losing their home" : "Left town"}</div>
                    {kv("Cash at the end", dollars(a.cash_cents))}
                    {kv("Properties owned", a.properties_owned)}
                  </div>
                </article>
              ))}
            </div>
          </>}
        </section>
      )}
    </>
  );
}
