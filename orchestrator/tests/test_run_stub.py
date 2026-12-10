"""Tests for A10/A11: the world graph and the 3-day stub integration."""
from agents.adapter import RealWorldAdapter
from agents.fake_world import FakeWorld
from agents.memory import MemoryStore
from agents.stub_llm import StubLLM
from orchestrator.world_graph import run_days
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
