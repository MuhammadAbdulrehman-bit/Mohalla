"""Safety checks for the chart numbers."""
from world.metrics import gini, top_share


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