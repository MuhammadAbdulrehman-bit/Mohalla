"""Safety checks for economy.py. If one fails, a number or rule is broken."""
from world.config import economy as e


def test_one_role_per_agent():
    assert len(e.ROLES) == e.NUM_AGENTS
    assert len({r["id"] for r in e.ROLES}) == e.NUM_AGENTS      # ids are unique
    assert len({r["key"] for r in e.ROLES}) == e.NUM_AGENTS     # keys are unique


def test_money_is_whole_cents():
    assert isinstance(e.STARTING_CASH, int)
    assert isinstance(e.HOUSE_DEFAULT_PRICE, int)
    assert isinstance(e.APARTMENT_WEEKLY_RENT, int)
    for role in e.ROLES:
        assert isinstance(role["monthly_wage"], int)
    for name, good in e.GOODS.items():
        assert isinstance(good["wholesale"], int), name
        assert isinstance(good["start_price"], int), name


def test_only_salaried_roles_have_wages_and_can_be_fired():
    for role in e.ROLES:
        if role["income_type"] in ("business", "rent"):
            assert role["monthly_wage"] == 0, role["key"]
            assert role["can_be_fired"] is False, role["key"]
        if role["income_type"] == "salary":
            assert role["monthly_wage"] > 0, role["key"]
            assert role["can_be_fired"] is True, role["key"]


def test_weekly_pay_is_one_quarter_of_monthly():
    doctor = next(r for r in e.ROLES if r["key"] == "doctor")
    assert e.weekly_from_monthly(doctor["monthly_wage"]) == e.dollars(120)


def test_every_wage_covers_the_apartment_rent():
    for role in e.ROLES:
        if role["monthly_wage"] > 0:
            assert e.weekly_from_monthly(role["monthly_wage"]) >= e.APARTMENT_WEEKLY_RENT, role["key"]


def test_there_are_enough_apartments_and_houses():
    assert e.TOTAL_APARTMENTS >= e.NUM_AGENTS
    assert e.TOTAL_HOUSES > 0


def test_start_prices_have_a_margin_and_are_inside_the_limits():
    for name, good in e.GOODS.items():
        assert good["start_price"] > good["wholesale"], name
        low = good["wholesale"] * e.PRICE_MIN_PERCENT_OF_WHOLESALE / 100
        high = good["wholesale"] * e.PRICE_MAX_PERCENT_OF_WHOLESALE / 100
        assert low <= good["start_price"] <= high, name


def test_hunger_numbers_make_sense():
    assert 0 < e.HUNGER_START_DAYS <= e.HUNGER_MAX_DAYS
    assert e.DAYS_PER_FOOD_PACK > 0


def test_house_price_range_is_225_to_900_dollars():
    low = e.HOUSE_DEFAULT_PRICE * e.HOUSE_PRICE_MIN_PERCENT // 100
    high = e.HOUSE_DEFAULT_PRICE * e.HOUSE_PRICE_MAX_PERCENT // 100
    assert low == e.dollars(225)
    assert high == e.dollars(900)


def test_shop_premises_belong_to_a_landlord_or_nobody():
    for shop, owner in e.SHOP_PREMISES_OWNER.items():
        assert owner in ("landlord_1", "landlord_2", None), shop
    assert e.SHOP_PREMISES_OWNER["tea_stall"] is None


def test_theft_catch_chance_stays_between_5_and_90_percent():
    for witnesses in range(0, 20):
        assert 0.05 <= e.theft_catch_chance(witnesses) <= 0.90


def test_violence_gates_are_in_the_right_order():
    assert 0 < e.KILL_UNLOCK_PATIENCE < e.ATTACK_UNLOCK_PATIENCE < e.PATIENCE_MAX


def test_illnesses_loaded_and_tiered():
    assert len(e.ILLNESSES) >= 3
    assert {i["tier"] for i in e.ILLNESSES} == {"mild", "serious", "severe"}

def test_the_rent_grace_period_ends_before_the_next_payday():
    assert e.RENT_GRACE_DAYS + 1 < e.DAYS_PER_WEEK