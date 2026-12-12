"""Tests for A5: the MCP server (mcp_server/server.py).

Calls go through server.call_tool (the real MCP path), against a bound
fake world. No engine, no LLM, no network.
"""
import asyncio
import json

import pytest

from agents.fake_world import FakeWorld
from mcp_server import server as mcp_module


def _call(name, args):
    result = asyncio.run(mcp_module.server.call_tool(name, args))
    assert result.content, name
    return json.loads(result.content[0].text)


@pytest.fixture(autouse=True)
def bound_fake_world():
    mcp_module.bind_adapter(FakeWorld())
    yield
    mcp_module.bind_adapter(FakeWorld())


def test_server_lists_all_tools():
    tools = asyncio.run(mcp_module.server.list_tools())
    names = sorted(t.name for t in tools)
    assert names == sorted([
        "get_observation", "get_available_tools",
        "compute_runway", "compute_safe_donation", "lookup_reputation",
        "list_market", "recall", "compute_need_urgency", "rank_requests",
        "inspect_damage", "assess_loan_risk", "assess_property_roi",
        "act_buy", "act_eat", "act_give", "act_post_request", "act_skip",
        "act_work", "act_repair", "act_lend", "act_repay", "act_make_offer",
        "act_steal", "act_buy_property", "act_sell_property", "act_set_rent",
        "act_evict", "act_set_price", "act_attack", "act_kill",
        "act_investigate", "act_arrest",
    ])


def test_get_observation_and_available_tools():
    obs = _call("get_observation", {"role_key": "nurse"})
    assert obs["role_key"] == "nurse"
    assert obs["cash_cents"] == 5000
    tools = _call("get_available_tools", {"role_key": "nurse"})
    assert "buy" in tools["tools"]
    assert "compute_runway" in tools["tools"]
    assert "attack" not in tools["tools"]


def test_lookup_tools_return_computed_results():
    runway = _call("compute_runway", {"role_key": "nurse"})
    assert runway["ok"] is True
    assert runway["data"]["cash_cents"] == 5000
    market = _call("list_market", {"role_key": "nurse"})
    assert market["ok"] is True
    assert {row["item"] for row in market["data"]["prices"]} >= {
        "food_grocery", "food_bread", "food_cooked"}


def test_action_tools_propose_but_do_not_apply():
    world = FakeWorld()
    mcp_module.bind_adapter(world)
    result = _call("act_buy", {"role_key": "nurse", "item": "food_grocery",
                               "quantity": 1})
    assert result["ok"] is True
    assert result["data"]["action"] == {"type": "buy", "item": "food_grocery",
                                        "quantity": 1, "agent": "nurse"}
    # Nothing changed in the world: proposing is not doing.
    assert world.observation("nurse").cash_cents == 5000
    assert world.observation("nurse").inventory == {}


def test_action_tool_rejects_an_invalid_proposal():
    result = _call("act_give", {"role_key": "nurse", "target": "student",
                                "amount_cents": 999999})
    assert result["ok"] is False
    assert result["error_code"] == "invalid_argument"


def test_act_buy_rejects_own_shop_for_every_seller():
    """Bug 1 (MCP path): _act uses the same seller check as the validator,
    so a shopkeeper cannot propose buying from their own shop via MCP."""
    for owner, item in [("grocery_owner", "food_grocery"),
                        ("bakery_owner", "food_bread"),
                        ("bakery_owner", "cake"),
                        ("tea_stall_owner", "food_cooked")]:
        result = _call("act_buy", {"role_key": owner, "item": item, "quantity": 1})
        assert result["ok"] is False, (owner, item, result)
        assert result["error_code"] == "invalid_argument"
        assert "own shop" in result["message"], (owner, item, result)
    # A non-owner buying the same item is fine.
    result = _call("act_buy", {"role_key": "nurse", "item": "food_grocery",
                               "quantity": 1})
    assert result["ok"] is True


def test_unknown_agent_is_reported():
    result = _call("get_observation", {"role_key": "no_such_agent"})
    assert result["ok"] is False
    assert result["error_code"] == "unknown_agent"
