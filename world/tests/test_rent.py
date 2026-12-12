"""Safety checks for rent, the grace period, and eviction."""
import pytest

from world.config import economy as e
from world.daily import start_of_day
from world.ledger import SINK, SOURCE, Ledger
from world.properties import Properties
from world.rent import apply_homeless, collect_rent
from world.state import AgentState
from world.town import seed_town


@pytest.fixture
def world():
    ledger = Ledger()
    assert seed_town(ledger).ok
    state = AgentState(ledger.db)
    assert state.seed().ok
    props = Properties(ledger.db)
    assert props.seed().ok
    return ledger, state, props


def make_broke(ledger, key):
    ledger.transfer(key, SINK, ledger.balance(key), 0, "test: make broke")


def test_rent_moves_from_tenants_to_the_landlord_on_payday(world):
    ledger, state, props = world
    result = collect_rent(ledger, state, props, 7, payday=True)
    assert len(result["paid"]) == 22  # 18 tenants + 4 shop premises
    landlord = props.home_of("student")["owner"]
    assert ledger.balance("student") == e.STARTING_CASH - e.APARTMENT_WEEKLY_RENT
    assert ledger.balance(landlord) == (e.STARTING_CASH + 9 * e.APARTMENT_WEEKLY_RENT
                                        + 2 * e.SHOP_WEEKLY_RENT)  # + 2 shops


def test_nothing_is_collected_on_a_normal_day(world):
    ledger, state, props = world
    result = collect_rent(ledger, state, props, 3, payday=False)
    assert result["paid"] == []
    assert ledger.balance("student") == e.STARTING_CASH


def test_landlords_pay_no_rent(world):
    ledger, state, props = world
    result = collect_rent(ledger, state, props, 7, payday=True)
    assert "landlord_1" not in result["paid"]
    assert "landlord_2" not in result["paid"]


def test_a_broke_tenant_starts_the_grace_period(world):
    ledger, state, props = world
    make_broke(ledger, "student")
    result = collect_rent(ledger, state, props, 7, payday=True)
    assert result["overdue"] == ["student"]
    assert "student" not in result["paid"]
    home = props.home_of("student")
    missed = props.db.execute(
        "SELECT rent_missed_days FROM properties WHERE id = ?", (home["id"],)
    ).fetchone()[0]
    assert missed == 1
    assert state.get("student")["patience"] == e.PATIENCE_START - e.PATIENCE_LOSS_MISSED_RENT


def test_the_tenant_is_evicted_after_the_grace_period(world):
    ledger, state, props = world
    make_broke(ledger, "student")
    collect_rent(ledger, state, props, 7, payday=True)
    for day in range(8, 7 + e.RENT_GRACE_DAYS):          # still inside the grace period
        collect_rent(ledger, state, props, day, payday=False)
        assert props.home_of("student") is not None
    result = collect_rent(ledger, state, props, 7 + e.RENT_GRACE_DAYS, payday=False)
    assert result["evicted"] == ["student"]
    assert props.home_of("student") is None
    expected = e.PATIENCE_START - e.PATIENCE_LOSS_MISSED_RENT - e.PATIENCE_LOSS_EVICTED
    assert state.get("student")["patience"] == expected


def test_a_tenant_who_gets_help_in_time_keeps_the_home(world):
    ledger, state, props = world
    make_broke(ledger, "student")
    collect_rent(ledger, state, props, 7, payday=True)
    ledger.transfer(SOURCE, "student", e.dollars(20), 8, "help from a neighbour")
    result = collect_rent(ledger, state, props, 8, payday=False)
    assert result["paid"] == ["student"]
    assert props.home_of("student") is not None
    missed = props.db.execute(
        "SELECT rent_missed_days FROM properties WHERE tenant = 'student'"
    ).fetchone()[0]
    assert missed == 0


def test_dead_tenants_are_not_charged(world):
    ledger, state, props = world
    state.set_status("doctor", "dead", "disease")
    result = collect_rent(ledger, state, props, 7, payday=True)
    assert "doctor" not in result["paid"]
    assert ledger.balance("doctor") == e.STARTING_CASH


def test_homeless_agents_lose_patience_every_day(world):
    ledger, state, props = world
    props.evict(props.home_of("student")["id"])
    homeless = apply_homeless(state, props)
    assert homeless == ["student"]
    assert state.get("student")["patience"] == e.PATIENCE_START - e.HOMELESS_PATIENCE_LOSS_PER_DAY
    assert state.get("doctor")["patience"] == e.PATIENCE_START


def test_money_check_is_ok_after_rent(world):
    ledger, state, props = world
    collect_rent(ledger, state, props, 7, payday=True)
    assert ledger.money_check().ok


def test_payday_pays_wages_first_and_then_rent(world):
    ledger, state, props = world
    result = start_of_day(ledger, state, 7, props)
    assert ledger.balance("student") == e.STARTING_CASH + e.dollars(20) - e.APARTMENT_WEEKLY_RENT
    assert len(result.data["rent"]["paid"]) == 22
    assert ledger.money_check().ok