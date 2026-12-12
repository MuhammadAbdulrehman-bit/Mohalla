"""Tests for A10/A11: the world graph and the 3-day stub integration."""
import json

import pytest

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
    # Each action line carries the agent's state after the engine ran it:
    # hunger (food days left), cash, and food packs owned.
    for line in action_lines:
        assert isinstance(line["hunger"], int), line
        assert isinstance(line["cash_cents"], int), line
        assert isinstance(line["food_owned"], dict), line
        assert line["food_owned_total"] == sum(line["food_owned"].values())
        assert all(item.startswith("food_") for item in line["food_owned"])
    # The nurse's rejected buy left her with no food and her cash intact.
    assert nurse[0]["food_owned"] == {}
    assert nurse[0]["food_owned_total"] == 0


# ---------- 429 fix: daily exhaustion stops the run, reasoning effort ----------

def test_daily_budget_exhaustion_stops_run_with_exit_code_3(capsys, monkeypatch):
    """If every account hits its daily budget, run.py must stop with the
    clear message and exit code 3 — no agents skipped, no defaults used.
    No real keys or network: the Groq LLM is replaced with one whose pool
    is already exhausted."""
    from orchestrator import run as run_module
    from orchestrator.llm import DailyBudgetExhausted, GroqLLM, KeyPool

    pool = KeyPool(["only"], daily_budget=1)
    pool.call(lambda key_id, secret: ("x", 10))  # daily total now 10 > 1
    llm = GroqLLM(pool)
    adapter = FakeWorld(seed=1)

    monkeypatch.setattr(
        run_module, "build_adapter_and_llm",
        lambda mode, seed, logger, reasoning_effort=None: (adapter, llm))
    code = run_module.main(["--days", "1", "--seed", "1", "--mode", "groq"])
    assert code == 3
    out = capsys.readouterr()
    assert "All Groq accounts exhausted their daily token budget" in out.err
    assert "no agents were skipped" in out.err.lower() or "skipped" in out.err.lower()
    # The usage summary is still printed, so the user can see what ran out.
    assert "Groq usage:" in out.out
    assert "total_tokens=10" in out.out


def test_reasoning_effort_cli_flag_is_accepted(capsys):
    """--reasoning-effort low/medium parses; an invalid value is rejected
    by argparse. Stub mode ignores the value (no Groq call is made)."""
    from orchestrator import run as run_module

    assert run_module.main(["--days", "1", "--mode", "stub",
                            "--reasoning-effort", "medium"]) == 0
    assert run_module.resolve_reasoning_effort("medium") == "medium"
    assert run_module.resolve_reasoning_effort(None) == "low"
    with pytest.raises(SystemExit):
        run_module.main(["--days", "1", "--mode", "stub",
                         "--reasoning-effort", "high"])


def test_reasoning_effort_env_is_used_when_cli_is_absent(monkeypatch):
    from orchestrator import run as run_module

    monkeypatch.setenv("GROQ_REASONING_EFFORT", "medium")
    assert run_module.resolve_reasoning_effort(None) == "medium"
    monkeypatch.delenv("GROQ_REASONING_EFFORT")
    assert run_module.resolve_reasoning_effort(None) == "low"


# ---------- decision_source on action log lines ----------

def _action_lines(tmp_path, world, llm):
    path = tmp_path / "calls.jsonl"
    run_days(world, llm, 1, memory=MemoryStore(), logger=CallLogger(path))
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    return [l for l in lines if l["kind"] == "action"]


def test_action_log_decision_source_llm(tmp_path):
    lines = _action_lines(tmp_path, FakeWorld(seed=1), StubLLM())
    assert len(lines) == 20
    assert all(l["decision_source"] == "llm" for l in lines)
    assert all(l["decision_source_reason"] is None for l in lines)


def test_action_log_decision_source_default_skip_turn(tmp_path):
    class QuietWorld(FakeWorld):
        def observation(self, role_key):
            obs = super().observation(role_key)
            obs.news = []
            obs.what_changed = []
            obs.open_requests = []
            return obs

    world = QuietWorld(seed=1, canned_request=False)
    for role in e.ROLES:
        world.set_state(role["key"], food_days_left=8)
    lines = _action_lines(tmp_path, world, StubLLM())
    assert len(lines) == 20
    assert all(l["tool"] == "skip" for l in lines)
    assert all(l["decision_source"] == "default" for l in lines)
    assert all(l["decision_source_reason"] == "no_decision_needed"
               for l in lines)


def test_action_log_decision_source_default_fallback(tmp_path):
    class AlwaysInvalidLLM:
        def decide(self, obs, persona, tool_history, error=None):
            # Eat food nobody holds: validator rejects, retries exhaust.
            return {"action": {"agent": obs.role_key, "type": "eat",
                               "item": "food_grocery"}}

    lines = _action_lines(tmp_path, FakeWorld(seed=1), AlwaysInvalidLLM())
    nurse = [l for l in lines if l["agent"] == "nurse"]
    assert len(nurse) == 1
    assert nurse[0]["decision_source"] == "default"
    assert nurse[0]["decision_source_reason"] == "validation_retries_exhausted"


def test_action_log_decision_source_no_llm_action(tmp_path):
    class EmptyLLM:
        def decide(self, obs, persona, tool_history, error=None):
            return {}

    lines = _action_lines(tmp_path, FakeWorld(seed=1), EmptyLLM())
    assert all(l["decision_source"] == "default" for l in lines)
    assert all(l["decision_source_reason"] == "no_llm_action" for l in lines)


# ---------- max_give_cents on give action log lines ----------

def test_action_log_give_line_carries_morning_max_give(tmp_path):
    """A give line records the giving limit that applied that morning
    (pre-action), so the amount can be read against its limit. Fake
    world morning: cash 5000, rent 1200, one week of food 3 x 400 =
    1200, safe 2600, max_give 1300. The nurse gives 500, leaving 4500;
    the logged limit must still be the morning 1300, not the
    post-action 1050. Non-give lines carry None."""
    class GiveLLM:
        def decide(self, obs, persona, tool_history, error=None):
            if obs.role_key == "nurse":
                return {"action": {"agent": "nurse", "type": "give",
                                   "target": "teacher",
                                   "amount_cents": 500}}
            return {"action": {"agent": obs.role_key, "type": "skip"}}

    lines = _action_lines(tmp_path, FakeWorld(seed=1), GiveLLM())
    nurse = [l for l in lines if l["agent"] == "nurse"]
    assert len(nurse) == 1
    assert nurse[0]["result"]["ok"] is True
    assert nurse[0]["cash_cents"] == 4500  # state AFTER the give
    assert nurse[0]["max_give_cents"] == 1300  # limit BEFORE it
    assert all(l["max_give_cents"] is None for l in lines
               if l["tool"] != "give")
