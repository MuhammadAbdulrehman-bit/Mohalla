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


def create_app(world):
    app = FastAPI(title="Mohalla API")
    app.add_middleware(
        CORSMiddleware, allow_origins=DASHBOARD_ORIGINS,
        allow_methods=["GET", "POST"], allow_headers=["*"],
    )

    @app.get("/health")
    def health():
        with world.lock:
            return {"ok": True, "day": world.day}

    @app.get("/state", response_model=TownSnapshot)
    def state():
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
    def events(day: int | None = Query(None, ge=0)):
        with world.lock:
            return events_for(world, world.day if day is None else day)

    @app.get("/requests", response_model=list[OpenRequest])
    def requests_board():
        with world.lock:
            return open_requests(world)

    @app.get("/metrics", response_model=MetricsSnapshot)
    def metrics():
        with world.lock:
            return metrics_snapshot(world)

    @app.post("/tick", response_model=TownSnapshot)
    def tick():
        """Forward the town by one tick = one day, then return the new state."""
        with world.lock:
            run_autopilot(world, 1)
            return town_snapshot(world)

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