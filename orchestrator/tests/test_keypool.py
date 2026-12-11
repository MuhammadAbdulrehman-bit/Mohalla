"""Tests for A6: the Groq key pool (orchestrator/llm.py).

All keys here are fake test strings. No real key, no network, no Groq call.
"""
import threading

import pytest

from orchestrator.llm import (
    KeyPool,
    KeyPoolExhausted,
    NoKeysConfigured,
    _parse_decision,
)


def _ok_fn(result="done", tokens=10):
    def fn(key_id, secret):
        return result, tokens
    return fn


def _rate_limit_fn():
    def fn(key_id, secret):
        raise RuntimeError("429 rate limit exceeded, retry after 1s")
    return fn


# ---------- construction ----------

def test_empty_pool_reports_no_keys():
    pool = KeyPool([])
    assert not pool
    assert len(pool) == 0
    with pytest.raises(NoKeysConfigured):
        pool.call(_ok_fn())


def test_from_env_reads_four_keys_and_ignores_blanks():
    pool = KeyPool.from_env({"GROQ_API_KEY_1": "k1", "GROQ_API_KEY_2": "",
                             "GROQ_API_KEY_3": "k3"})
    assert pool.key_ids == ["key_1", "key_2"]  # blanks dropped, ids stay compact
    assert len(pool) == 2


def test_from_env_accepts_a_single_groq_api_key():
    pool = KeyPool.from_env({"GROQ_API_KEY": "only-one"})
    assert pool.key_ids == ["key_1"]


def test_key_secrets_never_appear_in_repr():
    pool = KeyPool(["super-secret-value"])
    assert "super-secret-value" not in repr(pool._keys[0])
    assert "super-secret-value" not in repr(pool._keys)


# ---------- most-headroom selection ----------

def test_most_headroom_key_is_picked():
    pool = KeyPool(["k1", "k2"])
    pool.call(_ok_fn(tokens=5000))  # first call lands on key_1
    # key_1 has used 5000 of its 60s tokens; key_2 has full headroom.
    _, _, key_id = pool.call(_ok_fn(tokens=0))
    assert key_id == "key_2"


def test_rate_limit_cools_the_key_and_work_moves_on():
    pool = KeyPool(["k1", "k2"])
    # Fail once on key_1 with a rate limit: pool must retry on key_2.
    attempts = {"n": 0}

    def flaky(key_id, secret):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("429 rate limit exceeded")
        return "ok", 5

    result, _, key_id = pool.call(flaky, max_retries=3)
    assert result == "ok"
    assert key_id == "key_2"
    assert attempts["n"] == 2


def test_auth_errors_are_not_retried():
    pool = KeyPool(["k1", "k2"])
    attempts = {"n": 0}

    def bad_auth(key_id, secret):
        attempts["n"] += 1
        raise RuntimeError("401 invalid api key")

    with pytest.raises(RuntimeError, match="401"):
        pool.call(bad_auth)
    assert attempts["n"] == 1


def test_daily_budget_removes_a_key_for_the_day():
    pool = KeyPool(["only"], daily_budget=100)
    pool.call(_ok_fn(tokens=60))
    pool.call(_ok_fn(tokens=60))  # daily total now 120 > 100
    with pytest.raises(KeyPoolExhausted):
        pool.call(_ok_fn(), acquire_timeout=0.5)


def test_in_flight_limit_blocks_a_second_call():
    pool = KeyPool(["only"], max_in_flight=1)
    started = threading.Event()
    release = threading.Event()

    def slow(key_id, secret):
        started.set()
        release.wait(timeout=5)
        return "slow", 0

    thread = threading.Thread(target=lambda: pool.call(slow))
    thread.start()
    assert started.wait(timeout=5)
    with pytest.raises(KeyPoolExhausted):
        pool.call(_ok_fn(), acquire_timeout=0.5)
    release.set()
    thread.join(timeout=5)


def test_call_returns_result_tokens_and_key_id():
    pool = KeyPool(["k1"])
    result, tokens, key_id = pool.call(_ok_fn("hello", 42))
    assert (result, tokens, key_id) == ("hello", 42, "key_1")


# ---------- decision parsing (GroqLLM helper) ----------

def test_parse_decision_accepts_action_and_lookups():
    assert _parse_decision('{"action": {"type": "skip"}}') == {"action": {"type": "skip"}}
    assert _parse_decision('```json\n{"lookups": [{"tool": "compute_runway", "args": {}}]}\n```') == {
        "lookups": [{"tool": "compute_runway", "args": {}}]}


def test_parse_decision_falls_back_to_skip_on_garbage():
    assert _parse_decision("I think we should just wait.") == {"action": {"type": "skip"}}
    assert _parse_decision("") == {"action": {"type": "skip"}}


# ---------- Bug 2: one llm_call line per real API call ----------

class _MockPool:
    """Stands in for KeyPool.call: returns a canned decision and token
    count without ever calling ChatGroq (no keys, no network)."""

    def __bool__(self):
        return True

    def call(self, fn, *, priority=0, timeout=60, acquire_timeout=120,
             max_retries=3):
        return {"action": {"type": "skip"}}, 123, "key_2"


def _read_lines(path):
    import json

    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def test_groq_prompt_tells_shopkeeper_it_cannot_buy_its_own_goods():
    """Bug 1 (prompt): a shopkeeper is told which goods are its own and
    that it cannot buy them, and which goods it can buy instead."""
    from agents.fake_world import FakeWorld
    from agents.personas import get_persona
    from orchestrator.llm import GroqLLM

    llm = GroqLLM(_MockPool())
    world = FakeWorld()
    prompt = llm._prompt(world.observation("grocery_owner"),
                         get_persona("grocery_owner"), [], None)
    assert "food_grocery" in prompt
    assert "CANNOT buy" in prompt
    assert "food_bread" in prompt  # a good it may buy from another shop
    nurse_prompt = llm._prompt(world.observation("nurse"),
                               get_persona("nurse"), [], None)
    assert "do not sell any buyable goods" in nurse_prompt


def test_groq_llm_logs_exactly_one_llm_call_line_through_agent_graph(tmp_path):
    """Bug 2: GroqLLM.decide() used to log llm_call itself AND the agent
    graph's plan() logged it again from _usage — two lines for one real
    call, same tokens. Now decide() logs nothing and plan() is the sole
    logger, so one decide through the graph writes exactly one line,
    with the mocked tokens/key."""
    from agents.fake_world import FakeWorld
    from agents.graph import build_agent_graph, initial_agent_state
    from agents.logging import CallLogger
    from agents.personas import get_persona
    from orchestrator.llm import GroqLLM

    path = tmp_path / "calls.jsonl"
    logger = CallLogger(path)
    llm = GroqLLM(_MockPool(), logger=logger)

    # decide() alone: no log line at all, but _usage still carries tokens.
    world = FakeWorld()
    decision = llm.decide(world.observation("nurse"), get_persona("nurse"), [])
    assert decision["_usage"] == {"tokens": 123, "key_id": "key_2",
                                  "model": "openai/gpt-oss-120b"}
    assert _read_lines(path) == []

    # One decide through the agent graph: exactly one llm_call line.
    graph = build_agent_graph(FakeWorld(), llm, logger=logger)
    state = graph.invoke(initial_agent_state("nurse"))
    assert state["final_action"]["type"] == "skip"
    llm_lines = [l for l in _read_lines(path) if l["kind"] == "llm_call"]
    assert len(llm_lines) == 1, _read_lines(path)
    assert llm_lines[0]["agent"] == "nurse"
    assert llm_lines[0]["tokens"] == 123
    assert llm_lines[0]["key_used"] == "key_2"
