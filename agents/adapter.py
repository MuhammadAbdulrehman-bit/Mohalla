"""agents/adapter.py — the interface agents use to talk to a world.

The world is code, the agents are LLMs. Agents never touch the engine's
database or mutate state directly: they read an Observation and propose one
final Action per day. The engine (real or fake) applies it.

Two implementations exist:
- agents.fake_world.FakeWorld (A1): canned data, no engine, no LLM, for tests.
- RealWorldAdapter (below): wraps the real engine v0 (world.World).
"""
from __future__ import annotations

from typing import Any, Protocol

from contracts.schemas import Observation, ToolResult


class WorldAdapter(Protocol):
    """What the agent loop and the world graph need from any world."""

    @property
    def day(self) -> int:
        """Current simulated day."""
        ...

    def alive_keys(self) -> list[str]:
        """Role keys of living agents, in id order."""
        ...

    def observation(self, role_key: str) -> Observation:
        """What one agent sees today. Read-only."""
        ...

    def begin_day(self) -> dict:
        """Morning: engine automatic things. Returns {"day": int, ...}."""
        ...

    def finish_day(self, actions: list[dict]) -> dict:
        """Apply the day's final actions (engine order) and close the day."""
        ...

    def money_ok(self) -> bool:
        """True if money conservation still holds."""
        ...

    def market_prices(self) -> list[dict]:
        """One row per good: item, seller, wholesale_cents, price_cents, stock."""
        ...

    def reputation(self, role_key: str) -> dict:
        """What is known about an agent's record. "unknown" is a real answer
        in v0: the reputation ledger arrives with E22 (v1)."""
        ...


class RealWorldAdapter:
    """Adapter over the real engine v0. Read-only except through finish_day.

    Only the engine writes to the database; this adapter only calls the
    engine's public functions (build_observation, begin_day, finish_day).

    The engine's SQLite connection is shared, so every call goes through
    the world's own lock (world.lock): agents run in parallel in the world
    graph, and concurrent SQLite access from several threads is an error.
    """

    def __init__(self, world):
        self.world = world

    @property
    def day(self) -> int:
        return self.world.day

    def alive_keys(self) -> list[str]:
        with self.world.lock:
            return self.world.state.alive_keys()

    def observation(self, role_key: str) -> Observation:
        from world.observation import build_observation

        with self.world.lock:
            return build_observation(self.world, role_key)

    def begin_day(self) -> dict:
        from world.tick import begin_day

        with self.world.lock:
            return begin_day(self.world)

    def finish_day(self, actions: list[dict]) -> dict:
        from world.tick import finish_day

        with self.world.lock:
            return finish_day(self.world, actions)

    def money_ok(self) -> bool:
        with self.world.lock:
            return self.world.ledger.money_check().ok

    def market_prices(self) -> list[dict]:
        from world.config import economy as e

        rows = []
        with self.world.lock:
            for item in e.GOODS:
                shop = self.world.market.get_shop(item)
                if shop is not None:
                    rows.append(
                        {
                            "item": item,
                            "seller": shop["seller"],
                            "wholesale_cents": shop["wholesale_cents"],
                            "price_cents": shop["price_cents"],
                            "stock": shop["stock"],
                        }
                    )
        return rows

    def reputation(self, role_key: str) -> dict:
        # No reputation ledger exists in engine v0 (E22, v1). Say so plainly
        # instead of inventing a record.
        return {
            "agent": role_key,
            "status": "unknown",
            "thefts": None,
            "defaults": None,
            "aid_given_cents": None,
            "note": "No reputation ledger in engine v0; records arrive with E22.",
        }
