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