"""
api/main.py - the dashboard API. Reads are read-only; the writes are
POST /tick (forward exactly one day, scripted autopilot agents — no
LLM, no Groq keys) and POST /inject (a user-triggered disaster:
earthquake, outbreak, unemployment; see world/events.py).

Run either way from the repo root:
    python -m api.serve --days 0 --seed 1 --port 8000   (choose seed/days)
    uvicorn api.main:app --reload --port 8000           (fresh town, seed 1;
        --reload resets the town to day 0 on every code change)
"""
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from contracts.schemas import (
    AgentSnapshot, MetricsSnapshot, Observation, OpenRequest, TownSnapshot, WorldEvent,
)
from world.autopilot import run_autopilot
from world.events import inject_event
from world.observation import build_observation
from world.snapshot import (
    agent_snapshot, events_for, metrics_snapshot, open_requests, town_snapshot,
)
from world.world import World

DASHBOARD_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def _record_stats_row(world, mode, run_id):
    """Append today's distribution-shape row to the stats CSV
    (logs/stats_dashboard.csv, override MOHALLA_STATS_CSV), so a live
    dashboard run - Groq included - is comparable with the repeated
    autopilot/stub baselines from experiments.stats. Recording never
    breaks a tick."""
    try:
        import os
        from experiments.stats import append_row, day_row
        if world.day <= 45:
            append_row(os.environ.get("MOHALLA_STATS_CSV",
                                      "logs/stats_dashboard.csv"),
                       day_row(world, mode, run_id, getattr(world, "seed", ""), 45))
    except Exception:
        pass


def create_app(world):
    import datetime as _dt
    _stats_run_id = "dashboard-" + _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    app = FastAPI(title="Mohalla API")
    app.add_middleware(
        CORSMiddleware, allow_origins=DASHBOARD_ORIGINS,
        allow_methods=["GET", "POST"], allow_headers=["*"],
    )

    @app.get("/health")
    def health():
        with world.lock:
            return {"ok": True, "day": world.day}

    import threading as _threading
    _llm_lock = _threading.Lock()

    # Sandbox publishing: while an LLM day runs, /state serves the
    # last completed day, so the dashboard never shows a half-applied
    # day (morning effects before agents have acted).
    _published: dict = {"snapshot": None}

    @app.get("/state", response_model=TownSnapshot)
    def state():
        if _llm_lock.locked() and _published["snapshot"] is not None:
            return _published["snapshot"]
        with world.lock:
            return town_snapshot(world)

    @app.get("/agents/{key}", response_model=AgentSnapshot)
    def agent(key: str):
        with world.lock:
            snap = agent_snapshot(world, key)
        if snap is None:
            raise HTTPException(status_code=404, detail="no such agent")
        return snap

    @app.get("/agents/{key}/observation", response_model=Observation)
    def observation(key: str):
        with world.lock:
            if world.state.get(key) is None:
                raise HTTPException(status_code=404, detail="no such agent")
            return build_observation(world, key)

    @app.get("/events", response_model=list[WorldEvent])
    def events(day: int | None = Query(None, ge=0),
               all_days: bool = Query(False, alias="all")):
        with world.lock:
            if all_days:
                return events_for(world, None)
            return events_for(world, world.day if day is None else day)

    @app.get("/requests", response_model=list[OpenRequest])
    def requests_board():
        with world.lock:
            return open_requests(world)

    @app.get("/metrics", response_model=MetricsSnapshot)
    def metrics():
        with world.lock:
            return metrics_snapshot(world)

    # Per-agent daily thoughts for the dashboard inspector:
    # {role_key: [{day, source, action, thoughts: [..]}]}
    _thoughts: dict[str, list[dict]] = {}

    def _record_thoughts(day, source, entries):
        for e in entries:
            _thoughts.setdefault(e["agent"], []).append(
                {"day": day, "source": source, "action": e.get("type"),
                 "thoughts": e.get("thoughts") or []})

    @app.get("/agents/{key}/thoughts")
    def agent_thoughts(key: str):
        """What this agent thought each day (newest last)."""
        with world.lock:
            if world.state.get(key) is None:
                raise HTTPException(status_code=404, detail="no such agent")
            return _thoughts.get(key, [])

    @app.post("/tick", response_model=TownSnapshot)
    def tick():
        """Forward one day with scripted autopilot agents (no LLM/keys)."""
        with world.lock:
            ending = town_snapshot(world).ending_label
            if ending:
                raise HTTPException(status_code=409,
                                    detail=f"run has ended: {ending}")
            summaries = run_autopilot(world, 1)
            acted = {r["agent"]: r for r in summaries[0]["results"]}
            _record_thoughts(world.day, "autopilot", [
                {"agent": key,
                 "type": acted[key]["type"] if key in acted else "skip",
                 "thoughts": [f"(autopilot) chose {acted[key]['type']}"
                              + ("" if acted[key]["ok"]
                                 else f" — failed: {acted[key].get('message', '')}")]
                 if key in acted else
                 ["(autopilot) nothing needed deciding; routine day."]}
                for key in world.state.alive_keys()])
            _record_stats_row(world, "autopilot", _stats_run_id)
            return town_snapshot(world)

    # LLM tick state persists across clicks: agent memory, call log,
    # and the Groq key pool (daily budgets/pacing keep counting).
    _llm = {"memory": None, "logger": None, "pool": None}

    @app.post("/tick/llm")
    def tick_llm(mode: str = Query("groq")):
        """Forward one day with LLM agents deciding.

        mode=groq: GroqLLM via the key pool, keys from .env
        (AGENT_1..AGENT_20) on the server machine only.
        mode=stub: StubLLM, no keys, for wiring checks.
        A Groq day takes a while (20 agents, pacing) — the frontend
        waits; a second click while one runs gets 409.
        """
        if mode not in ("groq", "stub"):
            raise HTTPException(status_code=400,
                                detail="mode must be groq or stub")
        if not _llm_lock.acquire(blocking=False):
            raise HTTPException(status_code=409,
                                detail="an LLM day is already running")
        try:
            with world.lock:
                _published["snapshot"] = town_snapshot(world)
            if _published["snapshot"].ending_label:
                raise HTTPException(
                    status_code=409,
                    detail=f"run has ended: {_published['snapshot'].ending_label}")
            from agents.adapter import RealWorldAdapter
            from agents.logging import CallLogger
            from agents.memory import MemoryStore
            from orchestrator.world_graph import run_days

            if _llm["memory"] is None:
                _llm["memory"] = MemoryStore()
                _llm["logger"] = CallLogger("logs/agent_calls.jsonl")
            if mode == "stub":
                from agents.stub_llm import StubLLM
                llm = StubLLM()
                usage = None
            else:
                from dotenv import find_dotenv, load_dotenv
                env_file = find_dotenv(usecwd=True)
                if env_file:
                    load_dotenv(env_file)
                from orchestrator.llm import GroqLLM, KeyPool
                if _llm["pool"] is None:
                    _llm["pool"] = KeyPool.from_env()
                if not _llm["pool"]:
                    _llm["pool"] = None
                    raise HTTPException(
                        status_code=400,
                        detail="No Groq keys found. Put AGENT_1..AGENT_20 "
                               "in .env in the repo root (see .env.example), "
                               "then restart the API and try again.")
                llm = GroqLLM(_llm["pool"], logger=_llm["logger"])
                usage = None
            try:
                summaries = run_days(RealWorldAdapter(world), llm, 1,
                                     memory=_llm["memory"],
                                     logger=_llm["logger"])
            except Exception as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"LLM day failed: {type(exc).__name__}: {exc}")
            _record_thoughts(summaries[0]["day"], mode,
                             summaries[0].get("agent_results", []))
            if mode == "groq":
                stats = _llm["pool"].stats()
                usage = {"total_tokens": stats["total_tokens"],
                         "rate_limit_hits": stats["rate_limit_hits"]}
            _record_stats_row(world, mode, _stats_run_id)
            with world.lock:
                return {"state": town_snapshot(world),
                        "summary": {"day": summaries[0]["day"],
                                    "alive": summaries[0]["alive"],
                                    "money_ok": summaries[0]["money_ok"],
                                    "failed": sum(1 for r in summaries[0]["results"]
                                                  if not r["ok"])},
                        "usage": usage}
        finally:
            _llm_lock.release()

    @app.get("/properties")
    def properties():
        from world.extended import list_properties
        with world.lock:
            return list_properties(world)

    @app.get("/ledger")
    def ledger(day: int | None = Query(None, ge=0)):
        """Money movements for a day (default today), newest last."""
        with world.lock:
            d = world.day if day is None else day
            rows = world.db.execute(
                "SELECT t.id, t.day, a.name, b.name, t.amount_cents, t.reason "
                "FROM transactions t JOIN accounts a ON a.id = t.from_account "
                "JOIN accounts b ON b.id = t.to_account WHERE t.day = ? "
                "ORDER BY t.id", (d,)).fetchall()
            return [{"id": r[0], "day": r[1], "from": r[2], "to": r[3],
                     "amount_cents": r[4], "reason": r[5]} for r in rows]

    @app.get("/metrics/full")
    def metrics_full():
        from world.metrics import full_metrics
        with world.lock:
            return full_metrics(world)

    @app.get("/agents/{key}/history")
    def agent_history(key: str):
        """Every logged event about one agent, all days (detail page)."""
        with world.lock:
            if world.state.get(key) is None:
                raise HTTPException(status_code=404, detail="no such agent")
            rows = world.db.execute(
                "SELECT day, kind, text FROM events WHERE agent = ? "
                "ORDER BY id", (key,)).fetchall()
            return [{"day": r[0], "kind": r[1], "text": r[2]} for r in rows]

    @app.post("/inject")
    def inject(body: InjectRequest):
        """Inject a user-triggered disaster; returns its summary + new state."""
        with world.lock:
            try:
                summary = inject_event(world, body.type, target=body.target)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            return {"event": summary, "state": town_snapshot(world)}

    return app


class InjectRequest(BaseModel):
    type: str                      # earthquake | outbreak | unemployment | price_shock
    target: str | None = None      # role key, or null for a random eligible agent


# Module-level app so `uvicorn api.main:app --reload` works from the repo
# root. Fresh town at day 0, seed 1; api.serve remains the way to choose
# the seed or pre-play days.
app = create_app(World(seed=1))