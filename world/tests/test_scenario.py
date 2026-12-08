from pathlib import Path

import pytest

from world.autopilot import run_autopilot
from world.observation import build_observation
from world.scenario import ScenarioError, build_world, load_scenario
from world.tick import begin_day
from world.world import World

EXAMPLE = Path(__file__).resolve().parents[2] / "experiments" / "scenarios" / "student_broke_day_14.json"


def test_empty_scenario_is_the_normal_start():
    world = build_world({})
    normal = World(seed=0)
    keys = normal.state.alive_keys()
    assert world.day == 0
    assert {k: world.state.get(k) for k in keys} == {k: normal.state.get(k) for k in keys}
    assert {k: world.ledger.balance(k) for k in keys} == {k: normal.ledger.balance(k) for k in keys}


def test_example_file_loads_and_matches_its_description():
    world = load_scenario(EXAMPLE)
    student = world.state.get("student")
    assert world.day == 14 and world.seed == 1
    assert world.ledger.balance("student") == 0
    assert student["food_days_left"] == 1
    assert student["patience"] == 40
    assert world.market.inventory_of("student") == {"food_grocery": 1}
    assert world.state.get("nurse")["wellness"] == 60
    assert world.market.get_shop("food_grocery")["price_cents"] == 800
    assert len(world.board.open_requests()) == 1
    assert world.ledger.money_check().ok


def test_cash_can_go_up_and_down_and_money_stays_correct():
    world = build_world({"agents": {"nurse": {"cash_cents": 99_000},
                                    "teacher": {"cash_cents": 100}}})
    assert world.ledger.balance("nurse") == 99_000
    assert world.ledger.balance("teacher") == 100
    assert world.ledger.money_check().ok


def test_a_salaried_worker_can_be_locked_out():
    world = build_world({"agents": {"factory_worker_1": {"job_status": "locked_out"}}})
    assert world.state.get("factory_worker_1")["job_status"] == "locked_out"


def test_an_owner_has_no_job_to_lock_out():
    with pytest.raises(ScenarioError):
        build_world({"agents": {"grocery_owner": {"job_status": "locked_out"}}})


def test_price_and_stock_cap_are_set_and_survive_the_morning_restock():
    world = build_world({"shops": {"food_cooked": {"stock_cap": 3, "price_cents": 900}}})
    shop = world.market.get_shop("food_cooked")
    assert (shop["stock"], shop["stock_cap"], shop["price_cents"]) == (3, 3, 900)
    begin_day(world)
    assert world.market.get_shop("food_cooked")["stock"] == 3


def test_loaded_world_plays_on_from_the_next_day():
    world = load_scenario(EXAMPLE)
    begin_day(world)
    assert world.day == 15
    obs = build_observation(world, "student")
    assert obs.day == 15
    assert obs.cash_cents == 0
    assert any(r.amount_cents == 1500 for r in obs.open_requests)


def test_autopilot_runs_on_a_loaded_world():
    world = load_scenario(EXAMPLE)
    summaries = run_autopilot(world, 3)
    assert world.day == 17
    assert all(s["money_ok"] for s in summaries)


def test_same_scenario_gives_the_same_run():
    a, b = load_scenario(EXAMPLE), load_scenario(EXAMPLE)
    assert run_autopilot(a, 3) == run_autopilot(b, 3)


@pytest.mark.parametrize("spec", [
    {"colour": "red"},                                              # unknown top-level field
    {"homes": {}},                                                  # not supported yet
    ["not", "an", "object"],
    {"day": -1},
    {"day": "14"},
    {"seed": True},
    {"agents": {"nobody": {"cash_cents": 5}}},
    {"agents": {"nurse": {"money": 5}}},                            # typo in a field name
    {"agents": {"nurse": {"cash_cents": -5}}},
    {"agents": {"nurse": {"cash_cents": 1.5}}},
    {"agents": {"nurse": {"patience": 101}}},
    {"agents": {"nurse": {"food_days_left": 10}}},
    {"agents": {"nurse": {"inventory": {"repair": 1}}}},
    {"agents": {"nurse": {"inventory": {"food_grocery": -1}}}},
    {"shops": {"gold": {"price_cents": 500}}},
    {"shops": {"food_grocery": {"price_cents": 1}}},                # below the typo limit
    {"shops": {"food_grocery": {"price_cents": 999999}}},           # above the typo limit
    {"shops": {"repair": {"stock_cap": 5}}},                        # a service has no stock
    {"requests": [{"from": "student", "amount_cents": 500}]},       # missing severity
    {"requests": [{"from": "student", "amount_cents": 500, "claimed_severity": 9}]},
    {"requests": [{"from": "nobody", "amount_cents": 500, "claimed_severity": 2}]},
    {"requests": [{"from": "student", "amount_cents": 500, "claimed_severity": 2},
                  {"from": "student", "amount_cents": 700, "claimed_severity": 3}]},  # one open request each
])
def test_wrong_scenarios_are_rejected(spec):
    with pytest.raises(ScenarioError):
        build_world(spec)


def test_error_message_names_the_problem():
    with pytest.raises(ScenarioError, match="agents.nurse.patience"):
        build_world({"agents": {"nurse": {"patience": 101}}})


def test_bad_json_file_gives_a_clear_error(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(ScenarioError, match="not valid JSON"):
        load_scenario(path)