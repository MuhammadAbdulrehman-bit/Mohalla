"""Safety checks for give and skip."""
import pytest

from contracts.schemas import ErrorCode
from world.actions import give, skip
from world.config import economy as e
from world.eventlog import EventLog
from world.ledger import Ledger
from world.market import Market
from world.state import AgentState
from world.town import seed_town


@pytest.fixture
def world():
    ledger = Ledger()
    assert seed_town(ledger).ok
    state = AgentState(ledger.db)
    assert state.seed().ok
    market = Market(ledger.db)
    assert market.seed().ok
    log = EventLog(ledger.db)
    return ledger, state, market, log


def test_giving_money_moves_it_and_cheers_the_receiver(world):
    ledger, state, market, log = world
    result = give(ledger, state, market, log, "nurse", "student", 3, amount_cents=1200)
    assert result.ok
    assert ledger.balance("nurse") == e.STARTING_CASH - 1200
    assert ledger.balance("student") == e.STARTING_CASH + 1200
    assert state.get("student")["patience"] == e.PATIENCE_START + e.PATIENCE_GAIN_RECEIVED_HELP
    reason = ledger.db.execute(
        "SELECT reason FROM transactions ORDER BY id DESC LIMIT 1"
    ).fetchone()[0]
    assert reason == "gift"
    assert log.for_day(3)[0]["kind"] == "aid"
    assert ledger.money_check().ok


def test_giving_more_than_you_have_changes_nothing(world):
    ledger, state, market, log = world
    result = give(ledger, state, market, log, "nurse", "student", 3, amount_cents=999999)
    assert result.error_code == ErrorCode.INSUFFICIENT_FUNDS
    assert ledger.balance("nurse") == e.STARTING_CASH
    assert state.get("student")["patience"] == e.PATIENCE_START
    assert log.for_day(3) == []


def test_giving_goods_moves_items_not_money(world):
    ledger, state, market, log = world
    market.add_item("nurse", "food_grocery", 5)
    result = give(ledger, state, market, log, "nurse", "student", 3, item="food_grocery", quantity=3)
    assert result.ok
    assert market.inventory_of("nurse") == {"food_grocery": 2}
    assert market.inventory_of("student") == {"food_grocery": 3}
    assert ledger.balance("nurse") == e.STARTING_CASH
    assert ledger.balance("student") == e.STARTING_CASH
    assert state.get("student")["patience"] == e.PATIENCE_START + e.PATIENCE_GAIN_RECEIVED_HELP
    assert log.for_day(3)[0]["data"]["form"] == "goods"


def test_you_cannot_give_goods_you_do_not_have(world):
    ledger, state, market, log = world
    result = give(ledger, state, market, log, "nurse", "student", 3, item="food_grocery", quantity=1)
    assert result.error_code == ErrorCode.INVALID_ARGUMENT
    assert market.inventory_of("student") == {}
    assert log.for_day(3) == []


def test_you_must_give_money_or_goods_not_both_and_not_neither(world):
    ledger, state, market, log = world
    both = give(ledger, state, market, log, "nurse", "student", 3, amount_cents=100, item="food_grocery")
    neither = give(ledger, state, market, log, "nurse", "student", 3)
    assert both.error_code == ErrorCode.INVALID_ARGUMENT
    assert neither.error_code == ErrorCode.INVALID_ARGUMENT
    assert ledger.balance("nurse") == e.STARTING_CASH


def test_you_cannot_give_to_yourself(world):
    ledger, state, market, log = world
    result = give(ledger, state, market, log, "nurse", "nurse", 3, amount_cents=100)
    assert result.error_code == ErrorCode.INVALID_ARGUMENT


def test_the_dead_and_unknown_cannot_give_or_receive(world):
    ledger, state, market, log = world
    state.set_status("student", "dead", "disease")
    to_dead = give(ledger, state, market, log, "nurse", "student", 3, amount_cents=100)
    from_dead = give(ledger, state, market, log, "student", "nurse", 3, amount_cents=100)
    unknown = give(ledger, state, market, log, "nurse", "nobody", 3, amount_cents=100)
    assert to_dead.error_code == ErrorCode.AGENT_UNAVAILABLE
    assert from_dead.error_code == ErrorCode.AGENT_UNAVAILABLE
    assert unknown.error_code == ErrorCode.UNKNOWN_AGENT
    assert ledger.balance("nurse") == e.STARTING_CASH


def test_services_and_unknown_items_cannot_be_given(world):
    ledger, state, market, log = world
    assert give(ledger, state, market, log, "nurse", "student", 3, item="repair").error_code == ErrorCode.INVALID_ARGUMENT
    assert give(ledger, state, market, log, "nurse", "student", 3, item="gold").error_code == ErrorCode.INVALID_ARGUMENT


def test_bad_goods_quantities_are_refused(world):
    ledger, state, market, log = world
    market.add_item("nurse", "food_grocery", 5)
    for bad in (0, -1, 1.5, True):
        result = give(ledger, state, market, log, "nurse", "student", 3, item="food_grocery", quantity=bad)
        assert result.error_code == ErrorCode.INVALID_ARGUMENT
    assert market.inventory_of("nurse") == {"food_grocery": 5}


def test_skip_works_for_the_living_only(world):
    ledger, state, market, log = world
    assert skip(state, "nurse").ok
    state.set_status("nurse", "dead", "disease")
    assert skip(state, "nurse").error_code == ErrorCode.AGENT_UNAVAILABLE