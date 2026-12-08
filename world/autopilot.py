"""
world/autopilot.py - scripted agents for engine tests. No LLM, no cost.
Each agent reads its Observation and picks a random action the engine should accept.
The same world seed always gives the same run.
These settings belong to the test script, not to the world, so they live here and not in economy.py.
"""
import random

from world.actions import FOOD_ITEMS
from world.config import economy as e
from world.observation import build_observation
from world.tick import begin_day, finish_day

HUNGRY_AT = 3                                    # at or below this many food days, food comes first
GIFT_CENTS = [e.dollars(1), e.dollars(2), e.dollars(5)]
REQUEST_CENTS = [e.dollars(5), e.dollars(10), e.dollars(20)]


def _edible(obs):
    """Food packs the agent carries and can eat without overflowing the food bar."""
    if obs.food_days_left + e.DAYS_PER_FOOD_PACK > e.HUNGER_MAX_DAYS:
        return []
    return [item for item in FOOD_ITEMS if obs.inventory.get(item, 0) > 0]


def _buyable_food(world, obs):
    """Food items this agent could buy one unit of right now. Mirrors the checks in buy()."""
    options = []
    for item in FOOD_ITEMS:
        shop = world.market.get_shop(item)
        if shop is None or shop["seller"] == obs.role_key:
            continue
        seller = world.state.get(shop["seller"])
        if seller is None or seller["status"] != "alive":
            continue
        if shop["stock"] is not None and shop["stock"] < 1:
            continue
        if obs.cash_cents < shop["price_cents"]:
            continue
        if world.ledger.balance(shop["seller"]) + shop["price_cents"] < shop["wholesale_cents"]:
            continue
        options.append(item)
    return options


def _gift(world, obs, rng):
    """A small gift of money to a random living neighbour, never more than half the cash."""
    amounts = [a for a in GIFT_CENTS if a <= obs.cash_cents // 2]
    others = [k for k in world.state.alive_keys() if k != obs.role_key]
    if not amounts or not others:
        return None
    return {"agent": obs.role_key, "type": "give",
            "target": rng.choice(others), "amount_cents": rng.choice(amounts)}


def _request(obs, rng):
    """A help request, unless this agent already has one open."""
    if any(r.from_agent_id == obs.agent_id for r in obs.open_requests):
        return None
    return {"agent": obs.role_key, "type": "post_request",
            "amount_cents": rng.choice(REQUEST_CENTS),
            "claimed_severity": rng.randint(1, 5), "reason": "autopilot"}


def choose_action(world, obs, rng):
    """One action (a dictionary for apply_action), or None if the agent has no decision today.
    A hungry agent looks after its food first. Otherwise the choice is random."""
    if not obs.needs_decision:
        return None
    key = obs.role_key
    edible = _edible(obs)
    food = _buyable_food(world, obs)

    if obs.food_days_left <= HUNGRY_AT:
        if edible:
            return {"agent": key, "type": "eat", "item": rng.choice(edible)}
        if food:
            return {"agent": key, "type": "buy", "item": rng.choice(food), "quantity": 1}

    options = [{"agent": key, "type": "skip"}]
    if edible:
        options.append({"agent": key, "type": "eat", "item": rng.choice(edible)})
    if food:
        options.append({"agent": key, "type": "buy", "item": rng.choice(food), "quantity": 1})
    for extra in (_gift(world, obs, rng), _request(obs, rng)):
        if extra:
            options.append(extra)
    return rng.choice(options)


def run_autopilot(world, days):
    """Play several days with scripted agents. Returns one summary per day."""
    summaries = []
    for _ in range(days):
        morning = begin_day(world)
        rng = random.Random(f"{world.seed}:autopilot:{world.day}")
        actions = []
        for key in world.state.alive_keys():
            action = choose_action(world, build_observation(world, key), rng)
            if action is not None:
                actions.append(action)
        summaries.append(finish_day(world, actions, morning["expired_requests"]))
    return summaries