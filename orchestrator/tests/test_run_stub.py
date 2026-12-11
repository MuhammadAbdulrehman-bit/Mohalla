"""Tests for A10/A11: the world graph and the 3-day stub integration."""
import json

from agents.adapter import RealWorldAdapter
from agents.fake_world import FakeWorld
from agents.logging import CallLogger
from agents.memory import MemoryStore
from agents.stub_llm import StubLLM
from orchestrator.world_graph import run_days
from world.config import economy as e
from world.world import World


def test_world_graph_runs_three_days_on_the_fake_world():
    summaries = run_days(FakeWorld(seed=1), StubLLM(), 3,
                         memory=MemoryStore())
    assert len(summaries) == 3
    for summary in summaries:
        assert summary["money_ok"] is True
        assert summary["alive"] == 20
        assert len(summary["results"]) == 20
        assert len(summary["agent_results"]) == 20


def test_stub_run_on_the_real_engine_three_days():
    """A11: all 20 agents, 3 days, real engine v0, no LLM, no keys."""
    adapter = RealWorldAdapter(World(seed=1))
    summaries = run_days(adapter, StubLLM(), 3, memory=MemoryStore())
    assert [s["day"] for s in summaries] == [1, 2, 3]
    for summary in summaries:
        assert summary["money_ok"] is True, summary
        assert summary["alive"] == 20
        assert len(summary["results"]) == 20
        # Every action the engine ran was accepted: no rejected actions.
        failed = [r for r in summary["results"] if not r["ok"]]
        assert failed == [], failed
    assert adapter.money_ok()
    assert adapter.day == 3


def test_stub_run_is_reproducible_from_the_same_seed():
    first = run_days(RealWorldAdapter(World(seed=7)), StubLLM(), 3)
    second = run_days(RealWorldAdapter(World(seed=7)), StubLLM(), 3)
    assert [s["results"] for s in first] == [s["results"] for s in second]
    third = run_days(RealWorldAdapter(World(seed=8)), StubLLM(), 3)
    assert [s["results"] for s in first] != [s["results"] for s in third]


# ---------- Bug 3: action log lines must carry the real engine result ----------

class _ExpensiveBuyLLM:
    """Proposes a buy the validator accepts but the engine rejects
    (100 packs at $4 = $400, far more cash than any agent has), for the
    nurse; everyone else skips."""

    def decide(self, obs, persona, tool_history, error=None):
        if obs.role_key == "nurse":
            return {"action": {"agent": "nurse", "type": "buy",
                               "item": "food_grocery", "quantity": 100}}
        return {"action": {"agent": obs.role_key, "type": "skip"}}


def test_world_graph_action_log_records_real_engine_results(tmp_path):
    """Bug 3: action lines used to be written by the agent graph BEFORE
    the engine ran the action, with ok=None — the log recorded the
    proposal, never the outcome. Now engine_resolve logs each action
    once, after finish_day, so every line has a real ok True/False,
    and a rejected action shows ok False with the engine's error_code."""
    path = tmp_path / "calls.jsonl"
    logger = CallLogger(path)
    summaries = run_days(FakeWorld(seed=1), _ExpensiveBuyLLM(), 1,
                         memory=MemoryStore(), logger=logger)
    assert summaries[0]["money_ok"] is True
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    action_lines = [l for l in lines if l["kind"] == "action"]
    # Exactly one action line per agent per day, including skip-turn
    # default actions (most agents take the default route here).
    assert len(action_lines) == 20, action_lines
    assert {l["agent"] for l in action_lines} == {r["key"] for r in e.ROLES}
    assert all(l["result"]["ok"] is not None for l in action_lines)
    nurse = [l for l in action_lines if l["agent"] == "nurse"]
    assert len(nurse) == 1
    assert nurse[0]["result"]["ok"] is False
    assert nurse[0]["result"]["error_code"] == "insufficient_funds"
    assert "costs" in nurse[0]["result"]["message"]
    assert nurse[0]["arguments"]["quantity"] == 100  # full action kept
    # Everyone else's action really succeeded.
    assert all(l["result"]["ok"] is True for l in action_lines
               if l["agent"] != "nurse")
