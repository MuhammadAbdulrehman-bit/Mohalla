"""Tests for A4/A5: tool wrappers, look-ups, validator, tool lists."""
from agents.fake_world import FakeWorld
from agents.memory import MemoryStore
from agents.personas import DEEP_PERSONAS, get_persona, list_personas
from agents.tool_lists import (
    FUTURE_TOOLS,
    NOT_YET_BUILT_TOOLS,
    is_tool_offered,
    tools_for_observation,
)
from agents.tools import (
    buyable_items,
    compute_safe_donation,
    execute_lookup,
    own_shop_items,
    seller_for_item,
    stubbed_action,
    validate_action,
)
from contracts.schemas import ErrorCode
from world.config import economy as e


def _obs(role="nurse", **overrides):
    world = FakeWorld()
    obs = world.observation(role)
    for key, value in overrides.items():
        setattr(obs, key, value)
    return obs


# ---------- look-ups ----------

def test_compute_safe_donation_sets_rent_and_food_aside():
    obs = _obs()
    result = compute_safe_donation(obs, FakeWorld().market_prices(), 500)
    assert result.ok
    # cash 5000 - rent 1200 - a week of food (3 packs x $4.00) = 2600
    assert result.data["safe_amount_cents"] == 5000 - 1200 - 3 * 400
    assert result.data["affordable"] is True
    assert compute_safe_donation(obs, FakeWorld().market_prices(), 99999).data["affordable"] is False


def test_rank_requests_puts_the_highest_claim_first():
    obs = _obs()
    result = execute_lookup(FakeWorld(), MemoryStore(), obs, "rank_requests")
    assert result.ok
    assert result.data["requests"][0]["claimed_severity"] == 4


def test_lookup_reputation_works_in_the_fake_world():
    obs = _obs()
    result = execute_lookup(FakeWorld(), MemoryStore(), obs, "lookup_reputation",
                            {"target": "student"})
    assert result.ok
    assert result.data["agent"] == "student"
    assert result.data["thefts"] == 0


def test_not_yet_built_lookups_fail_cleanly_with_not_implemented():
    world = FakeWorld()
    obs = world.observation("nurse")
    for tool in ["inspect_damage", "assess_loan_risk", "assess_property_roi"]:
        result = execute_lookup(world, MemoryStore(), obs, tool)
        assert not result.ok
        assert result.error_code == ErrorCode.NOT_IMPLEMENTED, tool


def test_stubbed_action_wrappers_pass_through_not_implemented():
    for kind in ["lend", "steal", "attack", "set_price", "investigate"]:
        result = stubbed_action(kind)
        assert result.error_code == ErrorCode.NOT_IMPLEMENTED, kind


# ---------- validator ----------

def test_validator_accepts_the_five_v0_actions():
    obs = _obs()
    assert validate_action(obs, {"type": "skip"})[0]
    assert validate_action(obs, {"type": "buy", "item": "food_grocery", "quantity": 1})[0]
    assert validate_action(obs, {"type": "give", "target": "student", "amount_cents": 100})[0]
    assert validate_action(obs, {"type": "post_request", "amount_cents": 100,
                                 "claimed_severity": 3})[0]


def test_validator_rejects_giving_more_than_cash_and_self_gifts():
    obs = _obs()
    assert not validate_action(obs, {"type": "give", "target": "student",
                                     "amount_cents": 999999})[0]
    assert not validate_action(obs, {"type": "give", "target": "nurse",
                                     "amount_cents": 100})[0]


def test_validator_rejects_future_actions_in_v0():
    obs = _obs()
    for kind in ["lend", "steal", "attack", "kill", "set_price", "investigate"]:
        assert not validate_action(obs, {"type": kind})[0], kind


def test_validator_rejects_eating_food_not_carried():
    obs = _obs()
    assert not validate_action(obs, {"type": "eat", "item": "food_grocery"})[0]


# ---------- Bug 1: shop owner buying from their own shop ----------

OWN_SHOP_PAIRS = [
    ("grocery_owner", "food_grocery"),
    ("bakery_owner", "food_bread"),
    ("bakery_owner", "cake"),
    ("tea_stall_owner", "food_cooked"),
]


def test_seller_for_item_uses_live_prices_and_static_fallback():
    prices = FakeWorld().market_prices()
    for owner, item in OWN_SHOP_PAIRS:
        assert seller_for_item(item, prices) == owner
        assert seller_for_item(item) == owner  # no prices: economy mapping
    assert seller_for_item("food_grocery", prices) == "grocery_owner"
    assert seller_for_item("repair") is None  # not a buyable good
    assert own_shop_items("grocery_owner") == ["food_grocery"]
    assert own_shop_items("bakery_owner") == ["food_bread", "cake"]
    # Pharmacist sells medicine (no GOODS item in v0) and the hardware
    # owner sells only the unbuyable repair service: neither has a
    # buyable own-shop item, so neither is blocked from buying food.
    assert own_shop_items("pharmacist") == []
    assert own_shop_items("hardware_owner") == []
    assert "food_grocery" in buyable_items("bakery_owner")


def test_validator_rejects_buying_from_own_shop_for_every_seller():
    prices = FakeWorld().market_prices()
    for owner, item in OWN_SHOP_PAIRS:
        obs = _obs(role=owner)
        for prices_arg in (prices, None):  # live prices and static fallback
            ok, error = validate_action(
                obs, {"type": "buy", "item": item, "quantity": 1},
                prices=prices_arg)
            assert not ok, (owner, item, prices_arg)
            assert "own shop" in error, (owner, item, error)
        # The same item bought by a non-owner is fine.
        other = _obs(role="nurse")
        assert validate_action(
            other, {"type": "buy", "item": item, "quantity": 1},
            prices=prices)[0], (owner, item)
    # Pharmacist and hardware owner may buy food from other shops.
    assert validate_action(
        _obs(role="pharmacist"),
        {"type": "buy", "item": "food_grocery", "quantity": 1})[0]
    assert validate_action(
        _obs(role="hardware_owner"),
        {"type": "buy", "item": "food_bread", "quantity": 1})[0]


# ---------- tool lists (A5) ----------

def test_core_tools_are_always_offered():
    obs = _obs()
    for tool in ["buy", "eat", "give", "post_request", "skip"]:
        assert is_tool_offered(obs, tool)


def test_future_tools_are_never_offered_in_v0():
    obs = _obs()
    offered = tools_for_observation(obs)
    for tool in FUTURE_TOOLS + NOT_YET_BUILT_TOOLS:
        assert tool not in offered, tool


def test_lookups_only_appear_when_there_is_something_to_decide():
    world = FakeWorld(canned_request=False)
    obs = world.observation("nurse")
    obs.news = []
    obs.what_changed = []
    assert "compute_runway" not in tools_for_observation(obs)
    obs2 = FakeWorld().observation("nurse")  # canned request exists
    assert "compute_runway" in tools_for_observation(obs2)


# ---------- personas (A7) ----------

def test_all_twenty_personas_load_with_traits_in_range():
    personas = list_personas()
    assert len(personas) == 20
    assert {r["key"] for r in e.ROLES} == set(personas)
    for key, persona in personas.items():
        for trait in ["generosity", "honesty", "risk_tolerance"]:
            assert 0.0 <= persona[trait] <= 1.0, (key, trait)
        assert persona["private_goal"]
        assert persona["summary"]


def test_deep_personas_have_backstory_and_style():
    for key in DEEP_PERSONAS:
        persona = get_persona(key)
        assert len(persona["backstory"]) > 80, key
        assert persona["decision_style"]
        assert persona["speech"]
    assert DEEP_PERSONAS == {"grocery_owner", "tea_stall_owner", "landlord_1",
                             "nurse", "factory_worker_1", "student"}


def test_one_dishonest_requester_exists_as_designed():
    assert get_persona("day_laborer")["honesty"] < 0.5
    assert get_persona("nurse")["honesty"] >= 0.8
