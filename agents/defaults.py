"""agents/defaults.py — A8: the skip-turn rule and the default routine.

An agent gets NO LLM call when nothing needs a decision. "Nothing" means:
the engine says so (needs_decision is False, e.g. dead/arrested), AND there
is no request, no offer, no change, no news, no illness, and the agent is
not hungry and not short of money.

When there is nothing to decide, the agent still acts — with the default
routine, no LLM involved:
- hungry with food in hand -> eat it;
- hungry with no food but affordable food for sale -> buy the cheapest;
- otherwise -> skip.

The default routine never gives money away and never posts a request: only
an LLM decision (or a later version's rule) may do those.
"""
from __future__ import annotations

from contracts.schemas import Observation
from world.actions import FOOD_ITEMS
from world.config import economy as e

HUNGRY_AT = 3          # at or below this many food days, food comes first
SHORT_OF_MONEY_DAYS = 7  # fewer than this many days of money left counts as a decision


def needs_decision(obs: Observation) -> bool:
    """True only if something today is worth an LLM call."""
    if not obs.needs_decision:
        return False
    if obs.open_requests or obs.offers_to_me:
        return True
    if obs.what_changed or obs.news:
        return True
    if obs.is_ill:
        return True
    if obs.food_days_left <= HUNGRY_AT:
        return True
    if obs.money_days_left < SHORT_OF_MONEY_DAYS:
        return True
    return False


def _edible(obs: Observation) -> list[str]:
    """Food the agent carries and can eat without overflowing the food bar."""
    if obs.food_days_left + e.DAYS_PER_FOOD_PACK > e.HUNGER_MAX_DAYS:
        return []
    return [item for item in FOOD_ITEMS if obs.inventory.get(item, 0) > 0]


def default_action(obs: Observation, prices: list[dict] | None = None) -> dict:
    """The no-LLM routine. Returns an action dict for the engine."""
    key = obs.role_key
    edible = _edible(obs)
    if obs.food_days_left <= HUNGRY_AT and edible:
        return {"agent": key, "type": "eat", "item": sorted(edible)[0]}
    if obs.food_days_left <= HUNGRY_AT and prices:
        affordable = [
            p for p in prices
            if p["item"] in FOOD_ITEMS
            and p["seller"] != key
            and p["stock"] != 0
            and obs.cash_cents >= p["price_cents"]
        ]
        if affordable:
            cheapest = min(affordable, key=lambda p: p["price_cents"])
            return {"agent": key, "type": "buy", "item": cheapest["item"], "quantity": 1}
    return {"agent": key, "type": "skip"}
