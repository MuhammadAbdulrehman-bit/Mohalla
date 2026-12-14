"""Safety checks for the day tick."""
import pytest

from contracts.schemas import ErrorCode
from world.config import economy as e
from world.tick import run_day
from world.world import World


def buy_one(agent, item="food_grocery"):
    return {"agent": agent, "type": "buy", "item": item, "quantity": 1}


def test_a_new_world_starts_on_day_zero_fully_set_up():
    world = World(seed=3)
    assert world.day == 0
    assert world.seed == 3
    assert world.state.alive_count() == e.NUM_AGENTS
    assert world.props.home_of("doctor") is not None
    assert world.market.get_shop("food_grocery") is not None
    assert world.ledger.money_check().ok


def test_a_day_advances_the_calendar_and_runs_the_morning():
    world = World(seed=1)
    result = run_day(world, [])
    assert result["day"] == 1 and world.day == 1
    assert world.state.get("nurse")["food_days_left"] == e.HUNGER_START_DAYS - 1


def test_payday_pays_wages_and_rent_on_day_seven():
    world = World(seed=1)
    with world.db:  # fed town: this test is about payday, not starvation
        world.db.execute("UPDATE agents SET food_days_left = 9")
    for _ in range(7):
        assert run_day(world, [])["money_ok"]
    assert world.ledger.balance("doctor") == (
        e.STARTING_CASH + e.dollars(120) - e.APARTMENT_WEEKLY_RENT
    )


def test_actions_are_applied_and_reported():
    world = World(seed=1)
    result = run_day(world, [buy_one("nurse"), {"agent": "student", "type": "skip"}])
    assert len(result["results"]) == 2
    assert all(r["ok"] for r in result["results"])
    assert world.market.get_shop("food_grocery")["stock"] == e.SHOP_STOCK_CAP["food_grocery"] - 1
    assert world.market.inventory_of("nurse") == {"food_grocery": 1}


def test_each_agent_gets_one_action_per_day():
    world = World(seed=1)
    skip = {"agent": "nurse", "type": "skip"}
    result = run_day(world, [skip, dict(skip)])
    codes = [r["error_code"] for r in result["results"]]
    assert sum(r["ok"] for r in result["results"]) == 1
    assert codes.count(ErrorCode.ALREADY_ACTED_TODAY.value) == 1


def test_unknown_actions_are_reported_and_do_not_crash():
    world = World(seed=1)
    result = run_day(world, [{"agent": "nurse", "type": "fly"}, {"type": "skip"}])
    by_type = {r["type"]: r for r in result["results"]}
    assert by_type["fly"]["error_code"] == ErrorCode.TOOL_NOT_AVAILABLE.value
    assert by_type["skip"]["error_code"] == ErrorCode.UNKNOWN_AGENT.value
    assert result["money_ok"]


BUYERS = ["nurse", "teacher", "doctor", "student", "pensioner", "police_officer"]


def test_the_same_seed_gives_the_same_order_and_results():
    first = run_day(World(seed=5), [buy_one(a) for a in BUYERS])
    second = run_day(World(seed=5), [buy_one(a) for a in BUYERS])
    assert first["order"] == second["order"]
    assert first["results"] == second["results"]
    assert sorted(first["order"]) == sorted(BUYERS)


def test_arrival_order_does_not_change_the_result():
    forward = run_day(World(seed=5), [buy_one(a) for a in BUYERS])
    backward = run_day(World(seed=5), [buy_one(a) for a in reversed(BUYERS)])
    assert forward["order"] == backward["order"]
    assert forward["results"] == backward["results"]


def test_the_last_unit_on_the_shelf_goes_to_whoever_the_order_picks_first():
    world = World(seed=7)
    keys = [r["key"] for r in e.ROLES if r["key"] != "tea_stall_owner"]
    buyers = keys[: e.TEA_STALL_DAILY_STOCK + 1]            # one more buyer than meals
    result = run_day(world, [buy_one(a, "food_cooked") for a in buyers])
    results = result["results"]
    assert all(r["ok"] for r in results[:-1])
    assert results[-1]["error_code"] == ErrorCode.OUT_OF_STOCK.value
    assert world.market.get_shop("food_cooked")["stock"] == 0


def test_unanswered_requests_expire_during_the_tick():
    world = World(seed=1)
    post = {"agent": "student", "type": "post_request", "amount_cents": 3000,
            "claimed_severity": 4, "reason": "rent is due"}
    run_day(world, [post])
    assert len(world.board.open_requests()) == 1
    run_day(world, [])
    run_day(world, [])
    result = run_day(world, [])                              # day 4: posted on day 1
    assert len(result["expired_requests"]) == 1
    assert world.board.open_requests() == []


def test_the_day_log_records_the_order_and_the_end():
    world = World(seed=1)
    run_day(world, [{"agent": "nurse", "type": "skip"}])
    events = world.log.for_day(1)
    kinds = [ev["kind"] for ev in events]
    assert "action_order" in kinds and "day_end" in kinds
    assert [ev for ev in events if ev["kind"] == "day_end"][0]["data"]["money_ok"] is True


def test_money_stays_balanced_over_a_busy_week():
    world = World(seed=2)
    plan = {
        1: [buy_one("nurse")],
        2: [{"agent": "nurse", "type": "eat", "item": "food_grocery"}],
        3: [{"agent": "student", "type": "give", "target": "nurse", "amount_cents": 500}],
        4: [{"agent": "student", "type": "post_request", "amount_cents": 2000, "claimed_severity": 3}],
        5: [{"agent": "teacher", "type": "skip"}],
    }
    for day in range(1, 8):
        assert run_day(world, plan.get(day, []))["money_ok"]
    assert world.ledger.audit() == []