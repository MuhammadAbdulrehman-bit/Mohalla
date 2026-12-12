"""
api/main.py - the dashboard API. Reads are read-only; the one write is
POST /tick, which forwards the town by exactly one day (one tick) using
the scripted autopilot agents (world/autopilot.py — no LLM, no Groq
keys, same agents api.serve plays before serving).
"""
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from contracts.schemas import (
    AgentSnapshot, MetricsSnapshot, Observation, OpenRequest, TownSnapshot, WorldEvent,
)
from world.autopilot import run_autopilot
from world.observation import build_observation
from world.snapshot import (
    agent_snapshot, events_for, metrics_snapshot, open_requests, town_snapshot,
)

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

    return app