from world.ledger import SINK, SOURCE
from world.observation import home_info, money_days_left, next_payday
from world.world import World


def test_next_payday():
    assert next_payday(0) == 7
    assert next_payday(6) == 7
    assert next_payday(7) == 14     # today is payday, so the NEXT one
    assert next_payday(13) == 14
    assert next_payday(14) == 21


def test_home_info_for_a_tenant_and_a_landlord():
    world = World(seed=1)
    nurse = home_info(world, "nurse")
    assert nurse.home_type == "apartment"
    assert nurse.weekly_rent_cents == 1200
    landlord = home_info(world, "landlord_1")
    assert landlord.weekly_rent_cents == 0


def test_home_info_when_homeless():
    world = World(seed=1)
    world.props.evict(world.props.home_of("nurse")["id"])
    home = home_info(world, "nurse")
    assert home.home_type == "homeless"
    assert home.weekly_rent_cents == 0


def test_money_days_left_matches_the_formula():
    world = World(seed=1)
    home = home_info(world, "nurse")
    cash = world.ledger.balance("nurse")
    assert cash > 1200
    expected = round((cash - 1200) / (400 / 3), 1)
    assert money_days_left(world, "nurse", home) == expected


def test_money_days_left_is_capped_and_never_negative():
    world = World(seed=1)
    home = home_info(world, "nurse")
    world.ledger.transfer(SOURCE, "nurse", 500_000, 1, "test")
    assert money_days_left(world, "nurse", home) == 60.0
    world.ledger.transfer("nurse", SINK, world.ledger.balance("nurse"), 1, "test")
    assert money_days_left(world, "nurse", home) == 0.0