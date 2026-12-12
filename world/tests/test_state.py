"""Safety checks for agent state."""
import pytest

from contracts.schemas import ErrorCode
from world.config import economy as e
from world.ledger import Ledger
from world.state import AgentState


@pytest.fixture
def state():
    s = AgentState(Ledger().db)
    assert s.seed().ok
    return s


def test_every_agent_starts_with_the_starting_numbers(state):
    for role in e.ROLES:
        a = state.get(role["key"])
        assert a["status"] == "alive"
        assert a["food_days_left"] == e.HUNGER_START_DAYS
        assert a["wellness"] == e.WELLNESS_START
        assert a["patience"] == e.PATIENCE_START
    assert state.alive_count() == e.NUM_AGENTS


def test_only_salaried_roles_start_employed(state):
    assert state.get("doctor")["job_status"] == "employed"
    assert state.get("grocery_owner")["job_status"] == "none"
    assert state.get("student")["job_status"] == "none"


def test_seeding_twice_is_refused(state):
    result = state.seed()
    assert not result.ok
    assert result.error_code == ErrorCode.INVALID_ARGUMENT


def test_stats_stay_inside_their_range(state):
    assert state.change("nurse", "patience", 500).data["value"] == e.PATIENCE_MAX
    assert state.change("nurse", "patience", -500).data["value"] == 0
    assert state.change("nurse", "food_days_left", 100).data["value"] == e.HUNGER_MAX_DAYS
    assert state.get("nurse")["patience"] == 0


def test_bad_changes_are_rejected(state):
    assert state.change("nurse", "cash", 5).error_code == ErrorCode.INVALID_ARGUMENT
    assert state.change("nurse", "patience", 1.5).error_code == ErrorCode.INVALID_ARGUMENT
    assert state.change("nobody", "patience", 1).error_code == ErrorCode.UNKNOWN_AGENT


def test_a_death_is_recorded_with_its_cause(state):
    assert state.set_status("teacher", "dead", "disease").ok
    assert state.get("teacher")["status"] == "dead"
    assert state.get("teacher")["cause_of_exit"] == "disease"
    assert state.alive_count() == e.NUM_AGENTS - 1


def test_unknown_status_is_rejected(state):
    result = state.set_status("teacher", "sleeping")
    assert not result.ok
    assert state.get("teacher")["status"] == "alive"

def test_alive_keys_leaves_out_the_dead(state):
    state.set_status("teacher", "dead", "disease")
    keys = state.alive_keys()
    assert "teacher" not in keys
    assert len(keys) == e.NUM_AGENTS - 1

def test_generosity_starts_at_zero_for_everyone(state):
    for role in e.ROLES:
        assert state.get(role["key"])["generosity"] == 0


def test_add_generosity_has_no_cap(state):
    assert state.add_generosity("nurse", 150).data["generosity"] == 150
    assert state.get("nurse")["generosity"] == 150          # past 100, not clamped
    result = state.add_generosity("nurse", 2_000_000)
    assert result.ok
    assert state.get("nurse")["generosity"] == 2_000_150    # past 1,000,000


def test_add_generosity_rejects_bad_points_and_unknown_agents(state):
    for bad in (-1, 1.5, True, "5"):
        assert state.add_generosity("nurse", bad).error_code == ErrorCode.INVALID_ARGUMENT
    assert state.add_generosity("nobody", 5).error_code == ErrorCode.UNKNOWN_AGENT
    assert state.get("nurse")["generosity"] == 0


def test_change_cannot_touch_generosity(state):
    # change() clamps to a maximum; generosity must never go through it.
    assert state.change("nurse", "generosity", 10).error_code == ErrorCode.INVALID_ARGUMENT
    assert state.get("nurse")["generosity"] == 0


def test_old_database_without_generosity_column_is_migrated():
    # A saved database from before generosity: old agents table, one row.
    db = Ledger().db
    db.executescript("""
        CREATE TABLE agents (
            id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'alive',
            food_days_left INTEGER NOT NULL, wellness INTEGER NOT NULL,
            patience INTEGER NOT NULL,
            job_status TEXT NOT NULL DEFAULT 'employed', cause_of_exit TEXT
        );
        INSERT INTO agents VALUES (10, 'nurse', 'alive', 3, 100, 80, 'employed', NULL);
    """)
    migrated = AgentState(db)
    assert migrated.get("nurse")["generosity"] == 0
    assert migrated.add_generosity("nurse", 7).ok
    assert migrated.get("nurse")["generosity"] == 7
