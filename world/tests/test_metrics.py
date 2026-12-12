"""Safety checks for the chart numbers."""
from world.actions import give
from world.metrics import generosity_summary, gini, top_share
from world.world import World


def test_gini_is_zero_when_everyone_has_the_same():
    assert gini([5, 5, 5, 5]) == 0.0


def test_gini_is_high_when_one_agent_has_everything():
    assert gini([0, 0, 0, 10]) == 0.75


def test_empty_or_zero_wealth_is_not_an_error():
    assert gini([]) == 0.0
    assert gini([0, 0]) == 0.0
    assert top_share([]) == 0.0


def test_top_share_is_the_share_of_the_richest_fifth():
    assert top_share([10, 10, 10, 10, 60]) == 0.6

def test_generosity_summary_shows_every_agent_and_the_town_total():
    world = World(seed=1)
    summary = generosity_summary(world.state)
    assert len(summary["per_agent"]) == 20
    assert summary["town_total"] == 0
    assert give(world.ledger, world.state, world.market, world.log,
                "nurse", "student", 1, amount_cents=1000).ok      # +6
    assert give(world.ledger, world.state, world.market, world.log,
                "doctor", "student", 1, amount_cents=50).ok       # +5
    summary = generosity_summary(world.state)
    assert summary["per_agent"]["nurse"] == 6
    assert summary["per_agent"]["doctor"] == 5
    assert summary["per_agent"]["student"] == 0
    assert summary["town_total"] == 11
    assert world.ledger.money_check().ok


def test_generosity_summary_keeps_dead_agents_scores():
    world = World(seed=1)
    world.state.add_generosity("nurse", 42)
    world.state.set_status("nurse", "dead", "disease")
    summary = generosity_summary(world.state)
    assert summary["per_agent"]["nurse"] == 42
    assert summary["town_total"] == 42
