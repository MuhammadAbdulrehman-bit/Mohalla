"""Tests for A2/A3/A8: the agent graph, tool rounds, validator retries,
skip-turn rule, memory and logging."""
import json

from agents.defaults import default_action, needs_decision
from agents.fake_world import FakeWorld
from agents.graph import build_agent_graph, initial_agent_state
from agents.logging import CallLogger
from agents.memory import MemoryStore
from agents.stub_llm import StubLLM


class ScriptedLLM:
    """Returns queued decisions, then skips. Counts calls."""

    def __init__(self, decisions):
        self.decisions = list(decisions)
        self.calls = 0

    def decide(self, obs, persona, tool_history, error=None):
        self.calls += 1
        if self.decisions:
            return self.decisions.pop(0)
        return {"action": {"agent": obs.role_key, "type": "skip"}}


def _run(role_key, llm, world=None, memory=None, logger=None):
    world = world or FakeWorld()
    graph = build_agent_graph(world, llm, memory=memory or MemoryStore(),
                              logger=logger or CallLogger("/tmp/mohalla-test.jsonl"))
    return graph.invoke(initial_agent_state(role_key))


# ---------- skip-turn (A8) ----------

def test_no_llm_call_when_nothing_needs_a_decision(tmp_path):
    world = FakeWorld(canned_request=False)
    world.set_state("nurse", food_days_left=8)
    llm = StubLLM()
    logger = CallLogger(tmp_path / "calls.jsonl")
    state = _run("nurse", llm, world=world, logger=logger)
    assert llm.calls == 0
    assert state["skipped"] is True
    assert state["final_action"]["type"] == "skip"


def test_needs_decision_triggers():
    world = FakeWorld(canned_request=False)
    world.set_state("nurse", food_days_left=8)
    obs = world.observation("nurse")
    assert needs_decision(obs) is False
    assert needs_decision(world.observation("student")) is True  # canned request
    world.set_state("nurse", food_days_left=2)
    assert needs_decision(world.observation("nurse")) is True  # hungry


def test_default_action_eats_then_buys_then_skips():
    world = FakeWorld(canned_request=False)
    obs = world.observation("nurse")
    assert default_action(obs, world.market_prices())["type"] == "buy"  # hungry, no food
    world.apply_action({"agent": "nurse", "type": "buy", "item": "food_grocery", "quantity": 1})
    obs = world.observation("nurse")
    assert default_action(obs, world.market_prices())["type"] == "eat"
    world.set_state("nurse", food_days_left=8)
    obs = world.observation("nurse")
    assert default_action(obs, world.market_prices())["type"] == "skip"


# ---------- tool rounds (A3) ----------

def test_lookup_rounds_are_capped_at_three_rounds_and_six_calls(tmp_path):
    world = FakeWorld()
    # Always ask for 2 look-ups: 3 rounds x 2 = 6, then the cap stops it.
    llm = ScriptedLLM([{"lookups": [{"tool": "compute_runway", "args": {}},
                                   {"tool": "list_market", "args": {}}]}] * 5)
    logger = CallLogger(tmp_path / "calls.jsonl")
    state = _run("nurse", llm, world=world, logger=logger)
    assert state["rounds_used"] == 3
    assert state["lookups_used"] == 6
    assert state["final_action"] is not None
    assert state["final_action"]["agent"] == "nurse"


def test_stub_llm_does_one_lookup_round_then_gives(tmp_path):
    world = FakeWorld()
    world.set_state("nurse", food_days_left=8)  # not hungry: aid is the decision
    llm = StubLLM()
    state = _run("nurse", llm, world=world, logger=CallLogger(tmp_path / "calls.jsonl"))
    assert state["rounds_used"] == 1
    assert state["lookups_used"] == 1
    assert state["final_action"]["type"] == "give"
    assert state["final_action"]["target"] == "student"


# ---------- validator retries (A2) ----------

def test_invalid_action_is_retried_then_replaced_by_skip(tmp_path):
    world = FakeWorld()
    world.set_state("nurse", food_days_left=8)  # default routine is skip
    llm = ScriptedLLM([
        {"action": {"agent": "nurse", "type": "give", "target": "student",
                    "amount_cents": 999999}},  # more cash than the nurse has
        {"action": {"agent": "nurse", "type": "give", "target": "student",
                    "amount_cents": 999999}},  # invalid again
        {"action": {"agent": "nurse", "type": "give", "target": "student",
                    "amount_cents": 999999}},  # invalid a third time
    ])
    state = _run("nurse", llm, world=world, logger=CallLogger(tmp_path / "calls.jsonl"))
    assert llm.calls == 3  # 1 first try + 2 validator retries
    assert state["final_action"]["type"] == "skip"


def test_invalid_action_then_valid_action_is_accepted(tmp_path):
    world = FakeWorld()
    llm = ScriptedLLM([
        {"action": {"agent": "nurse", "type": "buy", "item": "not_a_good", "quantity": 1}},
        {"action": {"agent": "nurse", "type": "skip"}},
    ])
    state = _run("nurse", llm, world=world, logger=CallLogger(tmp_path / "calls.jsonl"))
    assert state["final_action"]["type"] == "skip"
    assert state["validation_retries"] == 1


def test_own_shop_buy_is_rejected_by_validator_then_retried(tmp_path):
    """Bug 1: a shopkeeper proposing an own-shop buy gets it rejected by
    the validator (with the seller check) and retries with a valid action,
    instead of the buy reaching the engine and failing there."""
    world = FakeWorld()
    llm = ScriptedLLM([
        {"action": {"agent": "grocery_owner", "type": "buy",
                    "item": "food_grocery", "quantity": 1}},
        {"action": {"agent": "grocery_owner", "type": "skip"}},
    ])
    state = _run("grocery_owner", llm, world=world,
                 logger=CallLogger(tmp_path / "calls.jsonl"))
    # Two LLM calls and one retry prove the first (own-shop) proposal was
    # rejected by the validator; otherwise it would have been accepted.
    assert llm.calls == 2
    assert state["validation_retries"] == 1
    assert state["final_action"]["type"] == "skip"


# ---------- reflect / memory ----------

def test_reflect_stores_a_memory(tmp_path):
    world = FakeWorld()
    memory = MemoryStore()
    _run("nurse", StubLLM(), world=world, memory=memory,
         logger=CallLogger(tmp_path / "calls.jsonl"))
    assert memory.count("nurse") == 1
    assert memory.recall("nurse", "buy")


def test_memory_recall_finds_matching_notes():
    memory = MemoryStore()
    memory.add("nurse", "Day 1: gave the student money for food", 1)
    memory.add("nurse", "Day 2: bought bread at the bakery", 2)
    assert memory.recall("nurse", "student food")[0]["day"] == 1
    assert memory.recent("nurse")[0]["day"] == 2


# ---------- logging (A9) ----------

def test_logger_writes_jsonl_with_tokens_seconds_and_key(tmp_path):
    path = tmp_path / "calls.jsonl"
    logger = CallLogger(path)
    logger.llm_call(day=1, agent="nurse", seconds=0.5, tokens=120, key_id="AGENT 2",
                    model="openai/gpt-oss-120b")
    logger.tool_call(day=1, agent="nurse", tool="compute_runway", arguments={},
                     ok=True, seconds=0.01)
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(lines) == 2
    assert lines[0]["kind"] == "llm_call"
    assert lines[0]["tokens"] == 120
    assert lines[0]["key_used"] == "AGENT 2"
    assert lines[1]["kind"] == "tool_call"
    assert lines[1]["tool"] == "compute_runway"


# ---------- buy-as-look-up (429 fix) ----------

def test_buy_inside_lookups_is_treated_as_the_final_action(tmp_path):
    """The model keeps calling "buy" as a look-up tool. When a lookups
    list contains a buy entry, the graph must treat it as the candidate
    final action (and validate it) instead of running it as a look-up."""
    world = FakeWorld()
    world.set_state("nurse", food_days_left=8)
    llm = ScriptedLLM([
        {"lookups": [{"tool": "buy",
                      "args": {"item": "food_grocery", "quantity": 1}}]},
    ])
    state = _run("nurse", llm, world=world,
                 logger=CallLogger(tmp_path / "calls.jsonl"))
    assert state["final_action"]["type"] == "buy"
    assert state["final_action"]["item"] == "food_grocery"
    assert state["lookups_used"] == 0  # never executed as a look-up


def test_own_shop_buy_inside_lookups_is_rejected_then_retried(tmp_path):
    """A buy-as-look-up for the agent's own shop must still be rejected
    by the validator, with a retry — the re-routing never bypasses
    validation."""
    world = FakeWorld()
    world.set_state("grocery_owner", food_days_left=8)
    llm = ScriptedLLM([
        {"lookups": [{"tool": "buy",
                      "args": {"item": "food_grocery", "quantity": 1}}]},
        {"action": {"agent": "grocery_owner", "type": "skip"}},
    ])
    state = _run("grocery_owner", llm, world=world,
                 logger=CallLogger(tmp_path / "calls.jsonl"))
    assert llm.calls == 2
    assert state["validation_retries"] == 1
    assert state["final_action"]["type"] == "skip"


def test_graph_threads_valid_recipient_names_to_llm(tmp_path):
    """The prompt's give recipient list comes from the adapter's living
    agents (minus self), so it stays correct if agents die."""
    seen = {}

    class CapturingLLM:
        def decide(self, obs, persona, tool_history, error=None,
                   market_prices=None, recipient_names=None):
            seen["recipient_names"] = recipient_names
            return {"action": {"type": "skip"}}

    world = FakeWorld()
    _run("nurse", CapturingLLM(), world=world,
         logger=CallLogger(tmp_path / "calls.jsonl"))
    assert seen["recipient_names"] == [
        k for k in world.alive_keys() if k != "nurse"]
