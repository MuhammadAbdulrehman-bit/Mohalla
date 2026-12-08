"""
world/observation.py - what ONE agent sees today.
Read-only: nothing in this file changes money, stats or stock.
"""
from contracts.schemas import HomeInfo
from world.actions import FOOD_ITEMS
from world.config import economy as e
from world.daily import is_payday


def home_info(world, key):
    """Where the agent lives, in the shape the Observation needs."""
    home = world.props.home_of(key)
    if home is None:
        return HomeInfo(home_type="homeless", weekly_rent_cents=0, condition=0.0)
    return HomeInfo(
        home_type=home["kind"],
        weekly_rent_cents=home["weekly_rent_cents"],
        condition=round(home["condition_points"], 1),
    )


def next_payday(day):
    """The first payday AFTER today. If today is payday, wages were already paid this morning."""
    for later in range(day + 1, day + e.DAYS_PER_WEEK + 1):
        if is_payday(later):
            return later
    raise RuntimeError("no payday found: check PAYDAY in economy.py")


def cheapest_food_cents_per_day(world):
    """What one day of food costs at today's cheapest food price."""
    prices = []
    for item in FOOD_ITEMS:
        shop = world.market.get_shop(item)
        if shop is not None:
            prices.append(shop["price_cents"])
    return min(prices) * e.HUNGER_DROP_PER_DAY / e.DAYS_PER_FOOD_PACK


def money_days_left(world, key, home):
    """Days the agent can eat after setting aside one week of rent.
    Wages are NOT counted, because they are not guaranteed today."""
    free_cash = max(0, world.ledger.balance(key) - home.weekly_rent_cents)
    days = free_cash / cheapest_food_cents_per_day(world)
    return round(min(days, e.MONEY_DAYS_LEFT_CAP), 1)