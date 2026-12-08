import random

from world.actions import FOOD_ITEMS
from world.autopilot import choose_action, run_autopilot
from world.observation import build_observation
from world.tick import begin_day
from world.world import World


def test_seven_days_play_and_money_stays_correct():
    world = World(seed=1)
    summaries = run_autopilot(world, 7)
    assert len(summaries) == 7
    assert world.day == 7
    assert all(s["money_ok"] for s in summaries)
    assert world.ledger.money_check().ok


def test_every_action_is_accepted_except_lost_stock_races():
    world = World(seed=1)
    summaries = run_autopilot(world, 7)
    bad = [r for s in summaries for r in s["results"]
           if not r["ok"] and r["error_code"] != "out_of_stock"]
    assert bad == []


def test_agents_stay_fed():
    world = World(seed=1)
    run_autopilot(world, 7)
    hungry = {ev["agent"] for d in range(1, 8)
              for ev in world.log.for_day(d) if ev["kind"] == "hungry"}
    assert len(hungry) <= 3     # a lost race for the tea stall can leave one agent hungry


def test_same_seed_gives_the_same_run():
    a, b = World(seed=5), World(seed=5)
    assert run_autopilot(a, 7) == run_autopilot(b, 7)
    keys = a.state.alive_keys()
    assert {k: a.ledger.balance(k) for k in keys} == {k: b.ledger.balance(k) for k in keys}


def test_different_seed_gives_a_different_run():
    a, b = World(seed=1), World(seed=2)
    assert run_autopilot(a, 1)[0]["order"] != run_autopilot(b, 1)[0]["order"]


def test_hungry_agent_with_food_eats():
    world = World(seed=1)
    begin_day(world)
    world.market.add_item("nurse", "food_grocery", 1)
    world.state.change("nurse", "food_days_left", -1)
    obs = build_observation(world, "nurse")
    action = choose_action(world, obs, random.Random(0))
    assert action == {"agent": "nurse", "type": "eat", "item": "food_grocery"}


def test_hungry_agent_without_food_buys_food():
    world = World(seed=1)
    begin_day(world)
    obs = build_observation(world, "nurse")
    action = choose_action(world, obs, random.Random(0))
    assert action["type"] == "buy"
    assert action["item"] in FOOD_ITEMS


def test_dead_agent_gets_no_action():
    world = World(seed=1)
    world.state.set_status("nurse", "dead", "disease")
    summaries = run_autopilot(world, 1)
    agents = [r["agent"] for r in summaries[0]["results"]]
    assert "nurse" not in agents
    assert len(agents) == 19