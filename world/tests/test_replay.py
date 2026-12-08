"""Replay test (tracker E14): the same seed must give exactly the same week."""
from world.autopilot import run_autopilot
from world.config import economy as e
from world.world import World

TABLES = ["accounts", "transactions", "agents", "properties",
          "shops", "inventory", "requests", "events"]


def fingerprint(world):
    """Every table of the world as plain lists. If two worlds match here, they are identical."""
    return {
        table: world.db.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
        for table in TABLES
    }


def run_week(seed):
    world = World(seed=seed)
    run_autopilot(world, 7)
    return world


def assert_same(a, b):
    for table in TABLES:
        assert a[table] == b[table], f"table '{table}' differs"


def test_the_same_seed_gives_exactly_the_same_week():
    assert_same(fingerprint(run_week(11)), fingerprint(run_week(11)))


def test_a_different_seed_gives_a_different_week():
    first = fingerprint(run_week(11))
    second = fingerprint(run_week(12))
    assert first["events"] != second["events"]


def test_nothing_leaks_between_runs_in_the_same_process():
    first = fingerprint(run_week(11))
    run_week(99)                                  # a different world in between
    third = fingerprint(run_week(11))
    assert_same(first, third)


def test_the_autopilot_week_keeps_the_money_balanced():
    world = run_week(11)
    assert world.ledger.money_check().ok
    assert world.ledger.audit() == []
    assert world.ledger.total_cents() == e.SOURCE_STARTING_CENTS


def test_the_autopilot_week_runs_seven_days_and_nobody_dies():
    world = run_week(11)
    assert world.day == 7
    assert world.state.alive_count() == e.NUM_AGENTS