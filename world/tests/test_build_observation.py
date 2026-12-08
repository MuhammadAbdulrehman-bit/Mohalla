import pytest

from world.actions import buy, post_request
from world.observation import build_observation
from world.tick import begin_day
from world.world import World


def test_private_numbers_match_the_world():
    world = World(seed=1)
    begin_day(world)
    obs = build_observation(world, "nurse")
    agent = world.state.get("nurse")
    assert obs.day == 1
    assert obs.agent_id == agent["id"] == 10
    assert obs.role_key == "nurse"
    assert obs.cash_cents == world.ledger.balance("nurse")
    assert obs.food_days_left == agent["food_days_left"]
    assert obs.wellness == agent["wellness"]
    assert obs.patience == agent["patience"]
    assert obs.job_status == "employed"
    assert obs.home.home_type == "apartment"
    assert obs.next_payday_day == 7
    assert obs.needs_decision is True
    assert "skip" in obs.available_tools


def test_inventory_shows_what_was_bought():
    world = World(seed=1)
    begin_day(world)
    result = buy(world.ledger, world.state, world.market, "nurse", "food_grocery", 2, world.day)
    assert result.ok
    obs = build_observation(world, "nurse")
    assert obs.inventory == {"food_grocery": 2}
    assert obs.cash_cents == world.ledger.balance("nurse")


def test_requests_show_only_the_claim():
    world = World(seed=1)
    begin_day(world)
    result = post_request(world.state, world.board, world.log, "teacher", world.day, 2000, 4, "rent")
    assert result.ok
    obs = build_observation(world, "nurse")
    assert len(obs.open_requests) == 1
    request = obs.open_requests[0]
    assert request.from_agent_id == world.state.get("teacher")["id"]
    assert request.amount_cents == 2000
    assert request.claimed_severity == 4
    assert request.day_posted == 1


def test_request_from_a_dead_agent_is_hidden():
    world = World(seed=1)
    begin_day(world)
    post_request(world.state, world.board, world.log, "teacher", world.day, 2000, 4, "rent")
    world.state.set_status("teacher", "dead", "violence")
    assert build_observation(world, "nurse").open_requests == []


def test_dead_agent_gets_no_decision_and_no_tools():
    world = World(seed=1)
    begin_day(world)
    world.state.set_status("nurse", "dead", "disease")
    obs = build_observation(world, "nurse")
    assert obs.needs_decision is False
    assert obs.available_tools == []
    assert obs.open_requests == []


def test_unknown_agent_raises():
    world = World(seed=1)
    with pytest.raises(ValueError):
        build_observation(world, "nobody")


def test_building_observations_changes_nothing():
    world = World(seed=1)
    begin_day(world)
    keys = world.state.alive_keys()
    assert len(keys) == 20
    before_states = {k: world.state.get(k) for k in keys}
    before_cash = {k: world.ledger.balance(k) for k in keys}
    before_total = world.ledger.total_cents()
    for k in keys:
        build_observation(world, k)
    assert {k: world.state.get(k) for k in keys} == before_states
    assert {k: world.ledger.balance(k) for k in keys} == before_cash
    assert world.ledger.total_cents() == before_total
    assert world.day == 1