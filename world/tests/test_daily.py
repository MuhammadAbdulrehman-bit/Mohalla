"""Safety checks for the automatic part of the day."""
import pytest

from world.config import economy as e
from world.daily import is_payday, start_of_day
from world.ledger import SOURCE, Ledger
from world.state import AgentState
from world.town import seed_town

PAYING = [r for r in e.ROLES if r["monthly_wage"] > 0]
WEEKLY_TOTAL = sum(e.weekly_from_monthly(r["monthly_wage"]) for r in PAYING)


@pytest.fixture
def world():
    ledger = Ledger()
    assert seed_town(ledger).ok
    state = AgentState(ledger.db)
    assert state.seed().ok
    return ledger, state


def test_payday_falls_on_day_7_14_21():
    for day in (7, 14, 21):
        assert is_payday(day)
    for day in (1, 6, 8, 13, 15):
        assert not is_payday(day)


def test_hunger_drops_one_day_each_day(world):
    ledger, state = world
    start_of_day(ledger, state, 1)
    for key in state.alive_keys():
        assert state.get(key)["food_days_left"] == e.HUNGER_START_DAYS - 1


def test_nothing_bad_happens_while_food_lasts(world):
    ledger, state = world
    start_of_day(ledger, state, 1)
    a = state.get("nurse")
    assert a["wellness"] == e.WELLNESS_START
    assert a["patience"] == e.PATIENCE_START


def test_zero_food_hurts_wellness_and_patience(world):
    ledger, state = world
    for day in (1, 2, 3, 4):
        start_of_day(ledger, state, day)
    a = state.get("nurse")
    assert a["food_days_left"] == 0
    assert a["wellness"] == e.WELLNESS_START - 2 * e.WELLNESS_LOSS_AT_ZERO_FOOD
    assert a["patience"] == e.PATIENCE_START - 2 * e.PATIENCE_LOSS_HUNGRY


def test_wages_are_paid_only_on_payday(world):
    ledger, state = world
    start_of_day(ledger, state, 1)
    assert ledger.balance("doctor") == e.STARTING_CASH
    start_of_day(ledger, state, 7)
    assert ledger.balance("doctor") == e.STARTING_CASH + e.dollars(120)


def test_payday_pays_everyone_with_a_wage_from_the_source(world):
    ledger, state = world
    source_before = ledger.balance(SOURCE)
    result = start_of_day(ledger, state, 7)
    wages = result.data["wages"]
    assert wages["paid"] == len(PAYING)
    assert wages["total_cents"] == WEEKLY_TOTAL
    assert wages["failed"] == []
    assert source_before - ledger.balance(SOURCE) == WEEKLY_TOTAL


def test_locked_out_worker_gets_no_wage(world):
    ledger, state = world
    state.db.execute("UPDATE agents SET job_status = 'locked_out' WHERE key = 'teacher'")
    result = start_of_day(ledger, state, 7)
    assert ledger.balance("teacher") == e.STARTING_CASH
    assert result.data["wages"]["paid"] == len(PAYING) - 1


def test_dead_agent_gets_no_wage(world):
    ledger, state = world
    state.set_status("nurse", "dead", "disease")
    result = start_of_day(ledger, state, 7)
    assert ledger.balance("nurse") == e.STARTING_CASH
    assert result.data["wages"]["paid"] == len(PAYING) - 1


def test_student_and_pensioner_are_paid_without_a_job(world):
    ledger, state = world
    start_of_day(ledger, state, 7)
    assert ledger.balance("student") == e.STARTING_CASH + e.dollars(20)
    assert ledger.balance("pensioner") == e.STARTING_CASH + e.dollars(22)


def test_owners_and_landlords_get_no_wage(world):
    ledger, state = world
    start_of_day(ledger, state, 7)
    assert ledger.balance("grocery_owner") == e.STARTING_CASH
    assert ledger.balance("landlord_1") == e.STARTING_CASH


def test_being_paid_raises_patience(world):
    ledger, state = world
    start_of_day(ledger, state, 7)
    assert state.get("doctor")["patience"] == e.PATIENCE_START + e.PATIENCE_GAIN_PAID
    assert state.get("grocery_owner")["patience"] == e.PATIENCE_START


def test_money_check_is_ok_after_a_payday(world):
    ledger, state = world
    start_of_day(ledger, state, 7)
    assert ledger.money_check().ok