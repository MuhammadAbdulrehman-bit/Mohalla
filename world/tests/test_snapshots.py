"""Safety checks for the read-only snapshots."""
import pytest

from contracts.schemas import AgentStatus
from world.actions import post_request
from world.autopilot import run_autopilot
from world.config import economy as e
from world.snapshot import (
    agent_snapshot, events_for, metrics_snapshot, open_requests, town_snapshot,
)
from world.world import World

ROLE_IDS = {r["id"] for r in e.ROLES}


@pytest.fixture(scope="module")
def world():
    w = World(seed=3)
    run_autopilot(w, 7)
    return w


def test_the_town_snapshot_shows_the_whole_town(world):
    snap = town_snapshot(world)
    assert snap.day == 7
    assert len(snap.agents) == e.NUM_AGENTS
    assert snap.alive_count == e.NUM_AGENTS
    assert snap.running is False
    assert snap.money.ok
    assert len(snap.prices) == len(e.GOODS)


def test_an_agent_snapshot_matches_the_engine(world):
    snap = agent_snapshot(world, "nurse")
    assert snap.agent_id == 10
    assert snap.role_key == "nurse"
    assert snap.name == "Nurse"
    assert snap.status == AgentStatus.ALIVE
    assert snap.cash_cents == world.ledger.balance("nurse")
    assert snap.home_type == "apartment"


def test_landlords_own_their_apartments_and_shop_premises(world):
    assert agent_snapshot(world, "landlord_1").properties_owned == e.APARTMENTS_PER_LANDLORD + 2


def test_an_unknown_agent_has_no_snapshot(world):
    assert agent_snapshot(world, "nobody") is None


def test_events_use_agent_ids_not_keys(world):
    seen = 0
    for day in range(1, 8):
        for event in events_for(world, day):
            seen += 1
            assert event.agent_id is None or event.agent_id in ROLE_IDS
    assert seen > 0


def test_open_requests_use_agent_ids():
    w = World(seed=1)
    assert post_request(w.state, w.board, w.log, "student", 1, 3000, 4).ok
    requests = open_requests(w)
    assert len(requests) == 1
    assert requests[0].from_agent_id == 19
    assert requests[0].amount_cents == 3000


def test_metrics_are_in_range(world):
    m = metrics_snapshot(world)
    assert 0 <= m.gini <= 1
    assert 0 < m.top_wealth_share <= 1
    assert m.alive_count == e.NUM_AGENTS
    assert m.aid_given_cents >= 0