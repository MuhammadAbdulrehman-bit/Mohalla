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
    format_dollars,
    max_give_cents,
    max_give_from_safe,
    max_give_prompt_line,
    own_shop_items,
    role_name_for_agent_id,
    safe_amount_cents,
    seller_for_item,
    stubbed_action,
    validate_action,
)
from contracts.schemas import ErrorCode, OpenRequest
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
    # Giving limit is half the safe amount; lookup agrees with validator.
    assert result.data["max_give_cents"] == 1300
    assert result.data["affordable"] is True
    at_limit = compute_safe_donation(obs, FakeWorld().market_prices(), 1300)
    assert at_limit.data["affordable"] is True
    over = compute_safe_donation(obs, FakeWorld().market_prices(), 1301)
    assert over.data["affordable"] is False
    assert compute_safe_donation(obs, FakeWorld().market_prices(), 99999).data["affordable"] is False


# ---------- giving limit ----------

def test_giving_limit_example_60_cash_20_rent_10_food_gives_max_15():
    # $60 cash, $20 one week of rent, $10 one week of food:
    # safe = $30, max_give = half of safe = $15.
    safe = safe_amount_cents(6000, 2000, 1000)
    assert safe == 3000
    assert max_give_from_safe(safe) == 1500
    assert format_dollars(1500) == "$15"
    # Same limit reached through an observation: cash $62, rent $20,
    # a week of food 3 x $4 = $12, safe $30, max $15 in the prompt line.
    obs = _obs(cash_cents=6200)
    obs.home.weekly_rent_cents = 2000
    assert max_give_cents(obs, FakeWorld().market_prices()) == 1500
    assert max_give_prompt_line(obs, FakeWorld().market_prices()) == \
        "The most you can give today is $15."


def test_giving_limit_zero_when_cash_below_rent_plus_food():
    obs = _obs(cash_cents=1000)  # rent 1200 + food 1200 > cash
    assert max_give_cents(obs, FakeWorld().market_prices()) == 0
    assert max_give_prompt_line(obs, FakeWorld().market_prices()) == \
        "The most you can give today is $0."
    ok, error = validate_action(
        obs, {"type": "give", "target": "student", "amount_cents": 1},
        prices=FakeWorld().market_prices())
    assert not ok
    assert "$0" in error and "0 cents" in error


def test_giving_limit_exactly_at_and_over_the_limit():
    obs = _obs()  # safe 2600, max_give 1300
    prices = FakeWorld().market_prices()
    assert max_give_cents(obs, prices) == 1300
    # Exactly at the limit passes; 1 cent passes too (any amount in range).
    assert validate_action(
        obs, {"type": "give", "target": "student", "amount_cents": 1300},
        prices=prices)[0]
    assert validate_action(
        obs, {"type": "give", "target": "student", "amount_cents": 1},
        prices=prices)[0]
    # One cent over is rejected, stating the limit.
    ok, error = validate_action(
        obs, {"type": "give", "target": "student", "amount_cents": 1301},
        prices=prices)
    assert not ok
    assert "$13" in error and "1300 cents" in error
    # No prices passed: static economy food prices give the same limit.
    assert max_give_cents(obs) == 1300
    assert not validate_action(
        obs, {"type": "give", "target": "student", "amount_cents": 1301})[0]
    # Live cheaper food raises the limit: cheapest pack 100 -> food 300,
    # safe 3500, max 1750.
    cheap = [dict(r, price_cents=100) if r["item"] == "food_grocery" else r
             for r in prices]
    assert max_give_cents(obs, cheap) == 1750
    assert validate_action(
        obs, {"type": "give", "target": "student", "amount_cents": 1750},
        prices=cheap)[0]


def test_giving_limit_money_only_goods_give_unchanged():
    obs = _obs(cash_cents=1000)  # max_give 0 for money
    obs.inventory = {"food_grocery": 1}
    assert validate_action(
        obs, {"type": "give", "target": "student",
              "item": "food_grocery", "quantity": 1})[0]


def test_format_dollars_exact_cents():
    assert format_dollars(0) == "$0"
    assert format_dollars(1) == "$0.01"
    assert format_dollars(1500) == "$15"
    assert format_dollars(1550) == "$15.50"
    assert format_dollars(1555) == "$15.55"


# ---------- recipient validator guard ----------

def test_validator_rejects_invented_give_target_money_and_goods():
    obs = _obs()
    obs.inventory = {"food_grocery": 1}
    for target in ("neighbor", "agent5", "landlord_19", "citizen"):
        ok, error = validate_action(
            obs, {"type": "give", "target": target, "amount_cents": 100})
        assert not ok, target
        assert "not a valid recipient name" in error, error
        ok, error = validate_action(
            obs, {"type": "give", "target": target,
                  "item": "food_grocery", "quantity": 1})
        assert not ok, target
        assert "not a valid recipient name" in error, error


def test_validator_accepts_listed_give_target_and_rejects_absent_one():
    obs = _obs()
    obs.inventory = {"food_grocery": 1}
    living = [k for k in FakeWorld().alive_keys() if k != "nurse"]
    # Listed target passes, money and goods.
    assert validate_action(
        obs, {"type": "give", "target": "student", "amount_cents": 100},
        recipient_names=living)[0]
    assert validate_action(
        obs, {"type": "give", "target": "student",
              "item": "food_grocery", "quantity": 1},
        recipient_names=living)[0]
    # Dead/absent target (real role, not in the living list) is rejected.
    without_student = [k for k in living if k != "student"]
    ok, error = validate_action(
        obs, {"type": "give", "target": "student", "amount_cents": 100},
        recipient_names=without_student)
    assert not ok
    assert "not a valid recipient name" in error
    # Self-give message unchanged, with and without a recipient list.
    for names in (living, None):
        ok, error = validate_action(
            obs, {"type": "give", "target": "nurse", "amount_cents": 100},
            recipient_names=names)
        assert not ok
        assert error == "you cannot give to yourself"


def test_rank_requests_puts_the_highest_claim_first():
    obs = _obs()
    result = execute_lookup(FakeWorld(), MemoryStore(), obs, "rank_requests")
    assert result.ok
    assert result.data["requests"][0]["claimed_severity"] == 4


def test_role_name_for_agent_id_all_20():
    expected = [
        "grocery_owner", "bakery_owner", "hardware_owner", "pharmacist",
        "tea_stall_owner", "landlord_1", "landlord_2", "police_officer",
        "doctor", "nurse", "teacher", "accountant", "factory_worker_1",
        "factory_worker_2", "factory_worker_3", "day_laborer",
        "domestic_helper", "security_guard", "student", "pensioner",
    ]
    assert [role_name_for_agent_id(i) for i in range(1, 21)] == expected
    # Same spelling as the roster / valid-recipient list, in roster order.
    assert expected == [r["key"] for r in e.ROLES]
    assert role_name_for_agent_id(15) == "factory_worker_3"
    # Unknown ids do not crash.
    assert role_name_for_agent_id(0) is None
    assert role_name_for_agent_id(21) is None
    assert role_name_for_agent_id(999) is None
    assert role_name_for_agent_id(None) is None


def test_rank_requests_shows_requester_role_name():
    obs = _obs()
    obs.open_requests = [OpenRequest(
        request_id=7, from_agent_id=15, kind="money", amount_cents=500,
        claimed_severity=3, reason="Need help.", day_posted=1)]
    result = execute_lookup(FakeWorld(), MemoryStore(), obs, "rank_requests")
    assert result.ok
    request = result.data["requests"][0]
    assert request["from_agent_id"] == 15
    assert request["from_agent"] == "factory_worker_3"
    # The name matches a valid recipient exactly (give target spelling).
    valid = [r["key"] for r in e.ROLES if r["key"] != obs.role_key]
    assert request["from_agent"] in valid
    ok, _ = validate_action(
        obs, {"type": "give", "target": request["from_agent"],
              "amount_cents": 500}, recipient_names=valid)
    assert ok
    # A dead/unknown requester is handled without a crash: the roster
    # name still shows for id 15, an unknown id shows None.
    obs.open_requests = [OpenRequest(
        request_id=8, from_agent_id=999, kind="money", amount_cents=500,
        claimed_severity=3, reason="Need help.", day_posted=1)]
    result = execute_lookup(FakeWorld(), MemoryStore(), obs, "rank_requests")
    assert result.ok
    assert result.data["requests"][0]["from_agent"] is None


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
