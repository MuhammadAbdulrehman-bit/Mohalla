"""Tests for A1: the fake world (agents/fake_world.py)."""
import pytest

from agents.fake_world import FakeWorld
from contracts.schemas import ErrorCode
from world.config import economy as e


def test_canned_observation_matches_the_contracts():
    world = FakeWorld()
    obs = world.observation("nurse")
    assert obs.agent_id == 10
    assert obs.role_key == "nurse"
    assert obs.cash_cents == 5000
    assert obs.food_days_left == 3
    assert obs.available_tools == ["buy", "eat", "give", "post_request", "skip"]
    assert obs.needs_decision is True
    # The one canned decision: the student asks for help.
    assert len(obs.open_requests) == 1
    assert obs.open_requests[0].claimed_severity == 4


def test_all_twenty_roles_exist():
    world = FakeWorld()
    assert world.alive_keys() == [r["key"] for r in e.ROLES]
    assert len(world.alive_keys()) == 20


def test_buy_eat_give_post_request_skip_work():
    world = FakeWorld()
    assert world.apply_action({"agent": "nurse", "type": "buy",
                               "item": "food_grocery", "quantity": 1}).ok
    assert world.apply_action({"agent": "nurse", "type": "eat",
                               "item": "food_grocery"}).ok
    assert world.apply_action({"agent": "nurse", "type": "give",
                               "target": "student", "amount_cents": 500}).ok
    assert world.apply_action({"agent": "teacher", "type": "post_request",
                               "amount_cents": 1000, "claimed_severity": 2,
                               "reason": "test"}).ok
    assert world.apply_action({"agent": "nurse", "type": "skip"}).ok
    assert world.money_ok()


def test_buy_from_own_shop_is_rejected():
    world = FakeWorld()
    result = world.apply_action({"agent": "grocery_owner", "type": "buy",
                                 "item": "food_grocery", "quantity": 1})
    assert not result.ok
    assert result.error_code == ErrorCode.INVALID_ARGUMENT


def test_stubbed_actions_return_not_implemented():
    world = FakeWorld()
    for kind in ["lend", "repair", "buy_property", "set_price", "steal",
                 "attack", "kill", "investigate", "arrest", "work"]:
        result = world.apply_action({"agent": "nurse", "type": kind})
        assert not result.ok, kind
        assert result.error_code == ErrorCode.NOT_IMPLEMENTED, kind


def test_money_is_conserved_over_a_fake_day():
    world = FakeWorld(seed=1)
    world.begin_day()
    summary = world.finish_day([
        {"agent": "nurse", "type": "buy", "item": "food_grocery", "quantity": 1},
        {"agent": "teacher", "type": "give", "target": "student", "amount_cents": 500},
        {"agent": "student", "type": "skip"},
    ])
    assert summary["money_ok"] is True
    assert world.money_ok()


def test_fake_world_without_a_canned_request():
    world = FakeWorld(canned_request=False)
    assert world.observation("nurse").open_requests == []
