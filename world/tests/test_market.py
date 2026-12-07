"""Safety checks for shops and inventory."""
import pytest

from contracts.schemas import ErrorCode
from world.config import economy as e
from world.ledger import Ledger
from world.market import Market


@pytest.fixture
def market():
    m = Market(Ledger().db)
    assert m.seed().ok
    return m


def test_every_good_has_a_shop_line_with_the_economy_prices(market):
    for item, good in e.GOODS.items():
        shop = market.get_shop(item)
        assert shop["wholesale_cents"] == good["wholesale"]
        assert shop["price_cents"] == good["start_price"]


def test_each_good_is_sold_by_the_right_shopkeeper(market):
    assert market.get_shop("food_grocery")["seller"] == "grocery_owner"
    assert market.get_shop("food_cooked")["seller"] == "tea_stall_owner"
    assert market.get_shop("cake")["seller"] == "bakery_owner"
    assert market.get_shop("repair")["seller"] == "hardware_owner"


def test_stock_starts_full_and_repairs_are_unlimited(market):
    for item, cap in e.SHOP_STOCK_CAP.items():
        shop = market.get_shop(item)
        assert shop["stock"] == cap
        assert shop["stock_cap"] == cap
    assert market.get_shop("repair")["stock"] is None


def test_the_tea_stall_sells_only_its_daily_stock(market):
    assert market.get_shop("food_cooked")["stock"] == e.TEA_STALL_DAILY_STOCK


def test_restock_refills_the_shelves(market):
    market.db.execute("UPDATE shops SET stock = 0 WHERE item IN ('food_cooked', 'food_grocery')")
    market.restock()
    assert market.get_shop("food_cooked")["stock"] == e.TEA_STALL_DAILY_STOCK
    assert market.get_shop("food_grocery")["stock"] == e.SHOP_STOCK_CAP["food_grocery"]
    assert market.get_shop("repair")["stock"] is None


def test_seeding_twice_is_refused(market):
    result = market.seed()
    assert not result.ok
    assert result.error_code == ErrorCode.INVALID_ARGUMENT


def test_inventory_starts_empty_and_items_stack(market):
    assert market.inventory_of("nurse") == {}
    assert market.add_item("nurse", "food_grocery", 2).ok
    result = market.add_item("nurse", "food_grocery", 1)
    assert result.ok
    assert market.inventory_of("nurse") == {"food_grocery": 3}


def test_bad_inventory_changes_are_rejected(market):
    assert market.add_item("nurse", "gold", 1).error_code == ErrorCode.INVALID_ARGUMENT
    for bad in (0, -1, 1.5, True):
        assert market.add_item("nurse", "food_grocery", bad).error_code == ErrorCode.INVALID_ARGUMENT
    assert market.inventory_of("nurse") == {}


def test_an_unknown_item_has_no_shop(market):
    assert market.get_shop("gold") is None