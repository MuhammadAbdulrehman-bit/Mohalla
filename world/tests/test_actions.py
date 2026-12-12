"""Safety checks for buy and eat."""
import pytest

from contracts.schemas import ErrorCode
from world.actions import buy, eat
from world.config import economy as e
from world.ledger import SINK, Ledger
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
    return ledger, state, market


def test_buying_moves_money_stock_and_items(world):
    ledger, state, market = world
    result = buy(ledger, state, market, "nurse", "food_grocery", 2, 1)
    assert result.ok
    shop = market.get_shop("food_grocery")
    assert ledger.balance("nurse") == e.STARTING_CASH - 2 * shop["price_cents"]
    assert ledger.balance("grocery_owner") == (
        e.STARTING_CASH + 2 * shop["price_cents"] - 2 * shop["wholesale_cents"]
    )
    assert ledger.balance(SINK) == 2 * shop["wholesale_cents"]
    assert shop["stock"] == e.SHOP_STOCK_CAP["food_grocery"] - 2
    assert market.inventory_of("nurse") == {"food_grocery": 2}
    assert ledger.money_check().ok


def test_buying_without_enough_money_changes_nothing(world):
    ledger, state, market = world
    ledger.transfer("nurse", SINK, 4700, 0, "test: leave 300 cents")
    result = buy(ledger, state, market, "nurse", "food_grocery", 1, 1)
    assert result.error_code == ErrorCode.INSUFFICIENT_FUNDS
    assert ledger.balance("nurse") == 300
    assert market.get_shop("food_grocery")["stock"] == e.SHOP_STOCK_CAP["food_grocery"]
    assert market.inventory_of("nurse") == {}


def test_buying_more_than_the_stock_is_refused(world):
    ledger, state, market = world
    market.db.execute("UPDATE shops SET stock = 1 WHERE item = 'food_cooked'")
    result = buy(ledger, state, market, "nurse", "food_cooked", 2, 1)
    assert result.error_code == ErrorCode.OUT_OF_STOCK
    assert market.get_shop("food_cooked")["stock"] == 1
    assert ledger.balance("nurse") == e.STARTING_CASH


def test_nobody_can_buy_from_their_own_shop(world):
    ledger, state, market = world
    result = buy(ledger, state, market, "grocery_owner", "food_grocery", 1, 1)
    assert result.error_code == ErrorCode.INVALID_ARGUMENT


def test_a_dead_shopkeepers_shop_is_closed(world):
    ledger, state, market = world
    state.set_status("grocery_owner", "dead", "disease")
    result = buy(ledger, state, market, "nurse", "food_grocery", 1, 1)
    assert result.error_code == ErrorCode.AGENT_UNAVAILABLE
    assert ledger.balance("nurse") == e.STARTING_CASH


def test_dead_and_unknown_buyers_are_refused(world):
    ledger, state, market = world
    state.set_status("nurse", "dead", "disease")
    assert buy(ledger, state, market, "nurse", "food_grocery", 1, 1).error_code == ErrorCode.AGENT_UNAVAILABLE
    assert buy(ledger, state, market, "nobody", "food_grocery", 1, 1).error_code == ErrorCode.UNKNOWN_AGENT


def test_bad_quantities_and_items_are_refused(world):
    ledger, state, market = world
    for bad in (0, -1, 1.5, True):
        result = buy(ledger, state, market, "nurse", "food_grocery", bad, 1)
        assert result.error_code == ErrorCode.INVALID_ARGUMENT
    assert buy(ledger, state, market, "nurse", "gold", 1, 1).error_code == ErrorCode.INVALID_ARGUMENT
    assert buy(ledger, state, market, "nurse", "repair", 1, 1).error_code == ErrorCode.INVALID_ARGUMENT
    assert ledger.balance("nurse") == e.STARTING_CASH


def test_a_shop_that_cannot_afford_the_wholesale_cost_does_not_sell(world):
    ledger, state, market = world
    market.db.execute("UPDATE shops SET price_cents = 1 WHERE item = 'food_grocery'")
    ledger.transfer("grocery_owner", SINK, ledger.balance("grocery_owner"), 0, "test: make broke")
    result = buy(ledger, state, market, "nurse", "food_grocery", 1, 1)
    assert result.error_code == ErrorCode.INSUFFICIENT_FUNDS
    assert ledger.balance("nurse") == e.STARTING_CASH
    assert market.inventory_of("nurse") == {}


def test_eating_a_pack_gives_three_food_days(world):
    ledger, state, market = world
    market.add_item("nurse", "food_grocery", 1)
    result = eat(state, market, "nurse", "food_grocery")
    assert result.ok
    assert result.data["food_days_left"] == e.HUNGER_START_DAYS + e.DAYS_PER_FOOD_PACK
    assert market.inventory_of("nurse") == {}
    assert state.get("nurse")["patience"] == e.PATIENCE_START + e.PATIENCE_GAIN_ATE_WELL


def test_eating_without_food_fails(world):
    ledger, state, market = world
    result = eat(state, market, "nurse", "food_grocery")
    assert result.error_code == ErrorCode.INVALID_ARGUMENT
    assert state.get("nurse")["food_days_left"] == e.HUNGER_START_DAYS


def test_you_cannot_eat_when_the_food_bar_would_overflow(world):
    ledger, state, market = world
    state.change("nurse", "food_days_left", 4)          # now 7 days
    market.add_item("nurse", "food_grocery", 1)
    result = eat(state, market, "nurse", "food_grocery")
    assert result.error_code == ErrorCode.INVALID_ARGUMENT
    assert market.inventory_of("nurse") == {"food_grocery": 1}


def test_cake_is_a_treat_not_food(world):
    ledger, state, market = world
    market.add_item("nurse", "cake", 1)
    before = state.get("nurse")["wellness"]
    result = eat(state, market, "nurse", "cake")
    assert result.ok
    assert state.get("nurse")["wellness"] == min(100, before + e.CAKE_WELLNESS_GAIN)
    assert market.inventory_of("nurse") == {}


def test_a_dead_agent_cannot_eat(world):
    ledger, state, market = world
    market.add_item("nurse", "food_grocery", 1)
    state.set_status("nurse", "dead", "disease")
    assert eat(state, market, "nurse", "food_grocery").error_code == ErrorCode.AGENT_UNAVAILABLE


def test_buy_then_eat_end_to_end(world):
    ledger, state, market = world
    assert buy(ledger, state, market, "nurse", "food_grocery", 1, 1).ok
    assert eat(state, market, "nurse", "food_grocery").ok
    assert state.get("nurse")["food_days_left"] == e.HUNGER_START_DAYS + e.DAYS_PER_FOOD_PACK
    assert ledger.money_check().ok