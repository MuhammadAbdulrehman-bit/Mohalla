"""Safety checks for homes and shop premises."""
import pytest

from contracts.schemas import ErrorCode
from world.config import economy as e
from world.ledger import Ledger
from world.properties import Properties


@pytest.fixture
def props():
    p = Properties(Ledger().db)
    assert p.seed().ok
    return p


def count(props, where):
    return props.db.execute(f"SELECT COUNT(*) FROM properties WHERE {where}").fetchone()[0]


def test_the_right_number_of_properties_exist(props):
    assert count(props, "kind = 'apartment'") == e.TOTAL_APARTMENTS
    assert count(props, "kind = 'apartment' AND colony = 'colony_1'") == e.APARTMENTS_PER_LANDLORD
    assert count(props, "kind = 'apartment' AND colony = 'colony_2'") == e.APARTMENTS_PER_LANDLORD
    assert count(props, "kind = 'house'") == e.TOTAL_HOUSES
    assert count(props, "kind = 'shop'") == 4


def test_every_agent_has_exactly_one_home(props):
    for role in e.ROLES:
        assert props.home_of(role["key"]) is not None, role["key"]
    homes = count(props, "kind IN ('apartment', 'house') AND tenant IS NOT NULL")
    assert homes == e.NUM_AGENTS


def test_landlords_live_rent_free_in_their_own_colony(props):
    a = props.home_of("landlord_1")
    b = props.home_of("landlord_2")
    assert a["colony"] == "colony_1" and a["weekly_rent_cents"] == 0
    assert b["colony"] == "colony_2" and b["weekly_rent_cents"] == 0


def test_each_colony_has_nine_paying_tenants_and_one_vacancy(props):
    for colony in e.COLONY_LANDLORD:
        assert count(props, f"colony = '{colony}' AND tenant IS NOT NULL AND weekly_rent_cents > 0") == 9
        assert count(props, f"colony = '{colony}' AND tenant IS NULL") == 1


def test_each_landlord_earns_120_dollars_a_week(props):
    for landlord in e.COLONY_LANDLORD.values():
        total = props.db.execute(
            "SELECT SUM(weekly_rent_cents) FROM properties WHERE owner = ? AND tenant IS NOT NULL",
            (landlord,),
        ).fetchone()[0]
        assert total == e.dollars(120)


def test_houses_belong_to_the_town_at_the_default_price(props):
    assert count(props, f"kind = 'house' AND owner = 'town' AND value_cents = {e.HOUSE_DEFAULT_PRICE}") == e.TOTAL_HOUSES


def test_the_tea_stall_has_no_premises(props):
    assert count(props, "kind = 'shop' AND tenant = 'tea_stall_owner'") == 0


def test_seeding_twice_is_refused(props):
    result = props.seed()
    assert not result.ok
    assert result.error_code == ErrorCode.INVALID_ARGUMENT


def test_an_unknown_agent_has_no_home(props):
    assert props.home_of("nobody") is None