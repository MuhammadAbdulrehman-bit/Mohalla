"""Tests for A6: the Groq key pool (orchestrator/llm.py).

All keys here are fake test strings. No real key, no network, no Groq call.
"""
import threading

import pytest

from orchestrator.llm import (
    DailyBudgetExhausted,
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
    assert pool.key_ids == ["AGENT 1", "AGENT 2"]  # blanks dropped, ids stay compact
    assert len(pool) == 2


def test_from_env_accepts_a_single_groq_api_key():
    pool = KeyPool.from_env({"GROQ_API_KEY": "only-one"})
    assert pool.key_ids == ["AGENT 1"]


def test_key_secrets_never_appear_in_repr():
    pool = KeyPool(["super-secret-value"])
    assert "super-secret-value" not in repr(pool._keys[0])
    assert "super-secret-value" not in repr(pool._keys)


# ---------- most-headroom selection ----------

def test_most_headroom_key_is_picked():
    pool = KeyPool(["k1", "k2"])
    pool.call(_ok_fn(tokens=5000))  # first call lands on AGENT 1
    # AGENT 1 has used 5000 of its 60s tokens; AGENT 2 has full headroom.
    _, _, key_id = pool.call(_ok_fn(tokens=0))
    assert key_id == "AGENT 2"


def test_rate_limit_cools_the_account_and_work_moves_to_another_account():
    # 429s are per account (organization), so the failing account cools
    # down and the retry goes to a different account. With one account
    # the pool would have to wait out the cooldown instead.
    pool = KeyPool(accounts=[["k1"], ["k2"]])
    # Fail once on account_1 with a rate limit: pool must retry on account_2.
    attempts = {"n": 0}

    def flaky(key_id, secret):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("429 rate limit exceeded")
        return "ok", 5

    result, _, key_id = pool.call(flaky, max_retries=3)
    assert result == "ok"
    assert key_id == "AGENT 2"
    assert attempts["n"] == 2
    assert pool.stats()["rate_limit_hits"] == 1
    assert pool.stats()["accounts"][0]["rate_limit_hits"] == 1
    assert pool.stats()["accounts"][1]["rate_limit_hits"] == 0


def test_auth_errors_are_not_retried():
    pool = KeyPool(["k1", "k2"])
    attempts = {"n": 0}

    def bad_auth(key_id, secret):
        attempts["n"] += 1
        raise RuntimeError("401 invalid api key")

    with pytest.raises(RuntimeError, match="401"):
        pool.call(bad_auth)
    assert attempts["n"] == 1


def test_daily_budget_exhaustion_stops_the_run():
    # Daily budget is per account now. Once the only account is over
    # budget, the next call raises DailyBudgetExhausted — never a silent
    # skip/default, and never KeyPoolExhausted (which is for timeouts).
    pool = KeyPool(["only"], daily_budget=100)
    pool.call(_ok_fn(tokens=60))
    pool.call(_ok_fn(tokens=60))  # daily total now 120 > 100
    with pytest.raises(DailyBudgetExhausted):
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
    assert (result, tokens, key_id) == ("hello", 42, "AGENT 1")


# ---------- decision parsing (GroqLLM helper) ----------

def test_parse_decision_accepts_action_and_lookups():
    assert _parse_decision('{"action": {"type": "skip"}}') == {"action": {"type": "skip"}}
    # The thought rides in the same reply and is kept for the dashboard.
    assert _parse_decision(
        '{"thought": "Rent is coming, so I will wait.", "action": {"type": "skip"}}'
    ) == {"action": {"type": "skip"}, "thought": "Rent is coming, so I will wait."}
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
             max_retries=3, estimate_tokens=0):
        return {"action": {"type": "skip"}}, 123, "AGENT 2"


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
    assert decision["_usage"] == {"tokens": 123, "key_id": "AGENT 2",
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
    assert llm_lines[0]["key_used"] == "AGENT 2"


# ---------- 429 fix: AGENT_1..20, per-account tracking, pacing ----------

class _FakeClock:
    """A clock the test controls: sleep() advances it instantly, so
    pacing/cooldown waits take no real time."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, seconds)


def _agent_env():
    """20 fake keys, AGENT_1..20."""
    return {f"AGENT_{n}": f"secret-{n}" for n in range(1, 21)}


def test_agent_env_parses_twenty_keys_into_four_accounts_of_five():
    pool = KeyPool.from_env(_agent_env())
    assert pool.account_ids == ["account_1", "account_2", "account_3", "account_4"]
    assert len(pool) == 20
    stats = pool.stats()
    assert [len(a["key_ids"]) for a in stats["accounts"]] == [5, 5, 5, 5]
    assert stats["accounts"][0]["key_ids"] == ["AGENT 1", "AGENT 2", "AGENT 3", "AGENT 4", "AGENT 5"]
    assert stats["accounts"][1]["key_ids"][0] == "AGENT 6"
    assert stats["accounts"][2]["key_ids"][0] == "AGENT 11"
    assert stats["accounts"][3]["key_ids"][-1] == "AGENT 20"


def test_account_tokens_are_shared_across_its_keys():
    """Tokens are tracked per account, not per key: a call on any key of
    account 1 counts against account 1's 60 s window and daily total,
    and leaves the other accounts untouched."""
    pool = KeyPool.from_env(_agent_env())
    pool.call(_ok_fn(tokens=5000))
    stats = pool.stats()
    assert stats["accounts"][0]["tokens_last_60s"] == 5000
    assert stats["accounts"][0]["tokens_today"] == 5000
    assert stats["total_tokens"] == 5000
    for acct in stats["accounts"][1:]:
        assert acct["tokens_last_60s"] == 0
        assert acct["tokens_today"] == 0


def test_explicit_account_lists_override_agent_blocks():
    """If the AGENT-block order is wrong, GROQ_ACCOUNT_n_KEYS lines fix
    the mapping without code changes — they win over AGENT_n grouping."""
    env = _agent_env()
    env["GROQ_ACCOUNT_1_KEYS"] = "x-secret-11,x-secret-12"
    env["GROQ_ACCOUNT_2_KEYS"] = "x-secret-1"
    pool = KeyPool.from_env(env)
    assert pool.account_ids == ["account_1", "account_2"]
    assert len(pool) == 3
    # Labels stay AGENT-numbered in flattened order, never the key value.
    assert pool.key_ids == ["AGENT 1", "AGENT 2", "AGENT 3"]
    assert "x-secret-11" not in repr(pool._keys)


def test_legacy_keys_still_work_as_account_one():
    pool = KeyPool.from_env({"GROQ_API_KEY_1": "k1", "GROQ_API_KEY_2": "k2"})
    assert pool.account_ids == ["account_1"]
    assert pool.key_ids == ["AGENT 1", "AGENT 2"]


def test_pacing_waits_until_the_60s_window_slides():
    """Pacing cap is 80% of 8000 = 6400 tokens/account/60 s. With 6000
    already used, a 1000-token call cannot go out until the window
    slides; the fake clock shows the wait happened and no call was sent
    early."""
    clock = _FakeClock()
    pool = KeyPool(accounts=[["k1"]], clock=clock, sleep=clock.sleep)
    pool.call(_ok_fn(tokens=6000))  # 6000 used at t=0
    assert clock.now == 0.0
    result, tokens, key_id = pool.call(_ok_fn("paced", 10), estimate_tokens=1000)
    assert result == "paced"
    # The 6000-token entry only leaves the window at t=60.
    assert clock.now >= 60.0, clock.now
    assert pool.stats()["accounts"][0]["tokens_today"] == 6010


def test_pacing_reservation_stops_parallel_calls_overshooting():
    """The estimate is reserved on acquire: two parallel calls that
    would together exceed the cap cannot both go out at once."""
    clock = _FakeClock()
    pool = KeyPool(accounts=[["k1"], ["k2"]], clock=clock, sleep=clock.sleep)
    # Fill account_1 to 6000 via a direct call, then a second call with a
    # 1000-token estimate must go to account_2 (room there), not overshoot
    # account_1. (One key per account here, so account_2's key is AGENT 2.)
    pool.call(_ok_fn(tokens=6000))
    _, _, key_id = pool.call(_ok_fn("ok", 0), estimate_tokens=1000)
    assert key_id == "AGENT 2"  # the key of account_2


def test_fake_429_retries_without_crashing_or_defaulting():
    """FAKE 429: the call fails twice with 'retry after 2s', then
    succeeds. The pool must wait the requested time, count both 429s,
    and return the real result — never crash, never fall back to a
    default action (there is no default anywhere in this path)."""
    clock = _FakeClock()
    pool = KeyPool(accounts=[["k1"]], clock=clock, sleep=clock.sleep)
    attempts = {"n": 0}

    def flaky(key_id, secret):
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise RuntimeError("429 rate limit exceeded, retry after 2s")
        return "real-result", 25

    result, tokens, key_id = pool.call(flaky)
    assert result == "real-result"
    assert tokens == 25
    assert attempts["n"] == 3
    stats = pool.stats()
    assert stats["rate_limit_hits"] == 2
    assert stats["accounts"][0]["rate_limit_hits"] == 2
    # Each retry waited the requested 2 s (plus jitter), so the fake
    # clock advanced at least 4 s in total.
    assert clock.now >= 4.0, clock.now


def test_429_retry_does_not_count_toward_the_invoke_timeout():
    """Waiting for a 429 cooldown happens in acquire(), before the
    invoke timeout starts — so a call that waits 30 s for a cooldown and
    then takes 1 s to run does not trip a 60 s invoke timeout."""
    clock = _FakeClock()
    pool = KeyPool(accounts=[["k1"]], clock=clock, sleep=clock.sleep)
    attempts = {"n": 0}

    def flaky(key_id, secret):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("429 rate limit, try again in 30 seconds")
        return "ok", 5

    result, _, _ = pool.call(flaky, timeout=60)
    assert result == "ok"
    assert clock.now >= 30.0, clock.now


def test_stats_reports_total_tokens_and_429s_per_account():
    pool = KeyPool(accounts=[["k1"], ["k2"]])
    pool.call(_ok_fn(tokens=100))
    stats = pool.stats()
    assert stats["total_tokens"] == 100
    assert stats["rate_limit_hits"] == 0
    assert stats["accounts"][0]["tokens_today"] == 100
    assert stats["daily_budget_exhausted"] is False


# ---------- buy-as-look-up ----------

def test_parse_decision_accepts_buy_inside_lookups_as_final_action():
    """The model keeps calling "buy" as a look-up tool. A lookups entry
    naming an action tool is accepted as the final action — still
    validated downstream, never executed as a look-up."""
    assert _parse_decision(
        '{"lookups": [{"tool": "buy", "args": {"item": "food_grocery", "quantity": 1}}]}'
    ) == {"action": {"type": "buy", "item": "food_grocery", "quantity": 1}}
    # Real look-ups are untouched.
    assert _parse_decision(
        '{"lookups": [{"tool": "compute_runway", "args": {}}]}'
    ) == {"lookups": [{"tool": "compute_runway", "args": {}}]}


def test_execute_lookup_refuses_action_tools():
    """execute_lookup must never run buy/eat/give as a look-up."""
    from agents.fake_world import FakeWorld
    from agents.memory import MemoryStore
    from agents.tools import execute_lookup
    from contracts.schemas import ErrorCode

    world = FakeWorld()
    obs = world.observation("nurse")
    for tool in ["buy", "eat", "give", "post_request", "skip"]:
        result = execute_lookup(world, MemoryStore(), obs, tool,
                                {"item": "food_grocery", "quantity": 1})
        assert not result.ok, tool
        assert result.error_code == ErrorCode.TOOL_NOT_AVAILABLE, tool


def test_prompt_separates_lookups_from_final_action():
    """The prompt must have two clearly separated sections, keep the
    persona, the observation, and the look-up history, and must not list
    buy as a look-up."""
    from agents.fake_world import FakeWorld
    from agents.personas import get_persona
    from orchestrator.llm import GroqLLM

    llm = GroqLLM(_MockPool())
    world = FakeWorld()
    obs = world.observation("nurse")
    history = [{"tool": "compute_runway",
                "result": {"ok": True, "message": "runway computed", "data": {}}}]
    prompt = llm._prompt(obs, get_persona("nurse"), history, None)
    assert "LOOK-UP tools" in prompt
    assert "FINAL ACTION" in prompt
    assert "are NOT look-ups" in prompt
    # Nothing cut that matters: persona, world state, history all present.
    # The observation JSON now also carries each open request's
    # from_agent role name, so it is the enriched dump, not the raw one.
    assert get_persona("nurse")["summary"] in prompt
    assert '"role_key": "nurse"' in prompt
    assert '"cash_cents": 5000' in prompt
    assert '"from_agent": "student"' in prompt
    assert "runway computed" in prompt
    # buy appears only in the final-action section, not the look-up list.
    lookup_section = prompt.split("LOOK-UP tools")[1].split("FINAL ACTION")[0]
    assert "buy" not in lookup_section
    assert "buy" in prompt.split("FINAL ACTION")[1]


# ---------- reasoning effort ----------

def test_reasoning_effort_is_a_setting(monkeypatch):
    """low by default, medium from the env, invalid values rejected —
    never hard-coded inside decide()."""
    from orchestrator.llm import GroqLLM

    assert GroqLLM(_MockPool()).reasoning_effort == "low"
    assert GroqLLM(_MockPool(), reasoning_effort="medium").reasoning_effort == "medium"
    monkeypatch.setenv("GROQ_REASONING_EFFORT", "medium")
    assert GroqLLM(_MockPool()).reasoning_effort == "medium"
    with pytest.raises(ValueError):
        GroqLLM(_MockPool(), reasoning_effort="high")


def test_build_adapter_loads_dotenv_with_agent_keys(tmp_path, monkeypatch):
    """orchestrator.run must load .env automatically so AGENT_1..20 keys
    and GROQ_REASONING_EFFORT work without manual shell exports."""
    from agents.logging import CallLogger
    from orchestrator.run import _load_env, build_adapter_and_llm, resolve_reasoning_effort
    import os

    clean_env = {
        k: v for k, v in os.environ.items()
        if not (k.startswith(("AGENT_", "GROQ_")))
    }
    monkeypatch.setattr(os, "environ", clean_env)

    (tmp_path / ".env").write_text(
        'AGENT_1="fake-a1"\nAGENT_6="fake-a6"\nGROQ_REASONING_EFFORT="medium"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    _load_env()
    effort = resolve_reasoning_effort(None)
    assert effort == "medium"

    _, llm = build_adapter_and_llm(
        "groq", 1, CallLogger(tmp_path / "calls.jsonl"), reasoning_effort=effort)
    assert len(llm.pool) == 2
    assert llm.pool.account_ids == ["account_1", "account_2"]
    assert llm.pool.key_ids == ["AGENT 1", "AGENT 6"]
    assert llm.reasoning_effort == "medium"


# ---------- week1 fixes: prompt explains food, prices, all tools/actions ----------

def _prompt_for(obs, market_prices=None, recipient_names=None):
    from agents.personas import get_persona
    from orchestrator.llm import GroqLLM

    return GroqLLM(_MockPool())._prompt(
        obs, get_persona(obs.role_key), [], None,
        market_prices=market_prices, recipient_names=recipient_names)


def test_prompt_explains_how_food_works():
    from agents.fake_world import FakeWorld

    prompt = _prompt_for(FakeWorld().observation("nurse"))
    assert "food_days_left is the number of days until you are hungry" in prompt
    assert "0 means you are out of food days" in prompt
    assert "Buying food does not feed you" in prompt
    assert "Eating uses 1 pack" in prompt and "adds 3 food days" in prompt
    assert "exactly 1 action per day" in prompt


def test_prompt_shows_current_food_prices_and_stock():
    from agents.fake_world import FakeWorld

    world = FakeWorld()
    prompt = _prompt_for(world.observation("nurse"),
                         market_prices=world.market_prices())
    assert "food_grocery 400 cents, stock 30" in prompt
    assert "food_bread 420 cents, stock 20" in prompt
    assert "food_cooked 450 cents, stock 10" in prompt
    # Prices follow the market passed in, not hard-coded values.
    changed = [dict(r, price_cents=999, stock=2)
               if r["item"] == "food_grocery" else r
               for r in world.market_prices()]
    prompt = _prompt_for(world.observation("nurse"), market_prices=changed)
    assert "food_grocery 999 cents, stock 2" in prompt
    assert "food_grocery 400 cents" not in prompt


def test_prompt_shows_all_five_action_formats_neutrally():
    from agents.fake_world import FakeWorld

    prompt = _prompt_for(FakeWorld().observation("nurse"))
    for shape in (
        '{"thought": "<your thinking>", "action": {"type": "buy", "item": "<item>", "quantity": <whole number>}}',
        '{"thought": "<your thinking>", "action": {"type": "eat", "item": "<food item>"}}',
        '{"thought": "<your thinking>", "action": {"type": "give", "target": "<role key>", "amount_cents": <whole cents>}}',
        '{"thought": "<your thinking>", "action": {"type": "give", "target": "<role key>", "item": "<item>", "quantity": <whole number>}}',
        '{"thought": "<your thinking>", "action": {"type": "post_request", "amount_cents": <whole cents>, '
        '"claimed_severity": <1 to 5>, "reason": "<text, at most 140 characters>"}}',
        '{"thought": "<your thinking>", "action": {"type": "skip"}}',
    ):
        assert shape in prompt, shape
    # No single worked buy example favouring one action.
    assert '"item": "food_grocery", "quantity": 1' not in prompt


def test_prompt_describes_exactly_the_tools_offered_today():
    from agents.fake_world import FakeWorld
    from agents.tool_lists import LOOKUP_TOOLS, TOOL_DESCRIPTIONS, tools_for_observation

    world = FakeWorld()
    # Something to decide on -> look-ups offered and described.
    obs = world.observation("nurse")
    obs.what_changed = ["Day 1: something happened"]
    prompt = _prompt_for(obs)
    offered = tools_for_observation(obs)
    for tool in offered:
        assert f"{tool}: {TOOL_DESCRIPTIONS[tool]}" in prompt, tool
    # Nothing to decide on -> no look-ups offered or described; the five
    # final actions are still all described.
    obs.what_changed = []
    obs.news = []
    obs.open_requests = []
    obs.offers_to_me = []
    prompt = _prompt_for(obs)
    assert "none offered today" in prompt
    for tool in LOOKUP_TOOLS:
        assert f"{tool}: {TOOL_DESCRIPTIONS[tool]}" not in prompt, tool
    for tool in ["buy", "eat", "give", "post_request", "skip"]:
        assert f"{tool}: {TOOL_DESCRIPTIONS[tool]}" in prompt, tool


def test_prompt_lists_valid_give_recipient_names_without_self():
    """week1_fixed: 7 gives failed unknown_agent on invented names
    (neighbor, citizen, agent5, landlord_19). The prompt must list the
    exact valid "target" role keys, neutrally, excluding the agent."""
    from agents.fake_world import FakeWorld
    from agents.tools import validate_action
    from world.config import economy as e

    world = FakeWorld()
    obs = world.observation("nurse")
    others = [k for k in world.alive_keys() if k != "nurse"]
    prompt = _prompt_for(obs, recipient_names=others)
    line = next(l for l in prompt.splitlines()
                if l.startswith("Valid recipient names for give"))
    listed = line.split(": ", 1)[1].rstrip(".").split(", ")
    assert listed == others  # every other living agent, exact spelling
    assert "nurse" not in listed
    assert len(listed) == len(e.ROLES) - 1
    # The format shown matches what validator/engine expect: "target".
    assert '{"thought": "<your thinking>", "action": {"type": "give", "target": "<role key>", ' \
           '"amount_cents": <whole cents>}}' in prompt
    # A give to a listed name passes the validator (money and goods).
    ok, _ = validate_action(obs, {"type": "give", "target": listed[0],
                                  "amount_cents": 100})
    assert ok
    obs.inventory = {"food_grocery": 1}
    ok, _ = validate_action(obs, {"type": "give", "target": listed[0],
                                  "item": "food_grocery", "quantity": 1})
    assert ok
    # Fallback (no names passed): still lists all roles except self.
    prompt = _prompt_for(world.observation("student"))
    line = next(l for l in prompt.splitlines()
                if l.startswith("Valid recipient names for give"))
    listed = line.split(": ", 1)[1].rstrip(".").split(", ")
    assert "student" not in listed and "nurse" in listed
    assert len(listed) == len(e.ROLES) - 1


def test_prompt_shows_open_requester_role_name():
    """open_requests show the requester as a numeric from_agent_id, but
    give needs a role name. The prompt must also show from_agent with
    the exact valid-recipient spelling (id 15 = factory_worker_3), in
    the same order, with no request suggested or favoured. A dead
    requester (not in the recipient list) still renders, no crash."""
    from agents.fake_world import FakeWorld
    from contracts.schemas import OpenRequest

    world = FakeWorld()
    obs = world.observation("nurse")
    obs.open_requests = [OpenRequest(
        request_id=7, from_agent_id=15, kind="money", amount_cents=500,
        claimed_severity=3, reason="Need help.", day_posted=1)]
    others = [k for k in world.alive_keys() if k != "nurse"]
    prompt = _prompt_for(obs, recipient_names=others)
    assert '"from_agent_id": 15' in prompt
    assert '"from_agent": "factory_worker_3"' in prompt
    line = next(l for l in prompt.splitlines()
                if l.startswith("Valid recipient names for give"))
    listed = line.split(": ", 1)[1].rstrip(".").split(", ")
    assert "factory_worker_3" in listed  # exact match, give-ready
    # Dead requester: name still shows from the roster, the recipient
    # list no longer contains it, and nothing crashes.
    prompt = _prompt_for(
        obs, recipient_names=[k for k in others if k != "factory_worker_3"])
    assert '"from_agent": "factory_worker_3"' in prompt
    line = next(l for l in prompt.splitlines()
                if l.startswith("Valid recipient names for give"))
    assert "factory_worker_3" not in line.split(": ", 1)[1].split(", ")
    # Unknown id: renders as null, no crash.
    obs.open_requests = [OpenRequest(
        request_id=8, from_agent_id=999, kind="money", amount_cents=500,
        claimed_severity=3, reason="Need help.", day_posted=1)]
    prompt = _prompt_for(obs, recipient_names=others)
    assert '"from_agent": null' in prompt


def test_prompt_states_giving_limit_as_plain_fact():
    """Giving limit: prompt shows max_give as one plain fact, with no
    target/recipient wording and no suggested amount."""
    from agents.fake_world import FakeWorld

    world = FakeWorld()
    # Nurse: cash 5000 - rent 1200 - food 1200 = safe 2600, max $13.
    prompt = _prompt_for(world.observation("nurse"),
                         market_prices=world.market_prices())
    line = next(l for l in prompt.splitlines()
                if l.startswith("The most you can give today is"))
    assert line == "The most you can give today is $13."
    assert "target" not in line and "recipient" not in line
    # Cash below rent+food: limit is $0, stated the same way.
    obs = world.observation("nurse")
    obs.cash_cents = 1000
    prompt = _prompt_for(obs, market_prices=world.market_prices())
    assert "The most you can give today is $0." in prompt
    # $60/$20/$10-shaped case via observation: safe $30, max $15.
    obs = world.observation("nurse")
    obs.cash_cents = 6200
    obs.home.weekly_rent_cents = 2000
    prompt = _prompt_for(obs, market_prices=world.market_prices())
    assert "The most you can give today is $15." in prompt
