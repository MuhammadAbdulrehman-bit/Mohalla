"""agents/tool_lists.py — A5 (shared rule): role-based and state-based tool lists.

An agent is only shown the tools that make sense for it today (design §12.6).
This module is the single place that rule lives: the agent graph and the MCP
server both call tools_for_observation(), so they can never drift apart.

V0 tool set only. What is deliberately NOT offered in v0:
- set_price, stock ordering (shopkeepers): the engine has no price setting
  in v0 (E26, v2). Shopkeepers get list_market instead, so they can see prices.
- set_rent / evict / buy_property / sell_property (landlords/property):
  engine v1 (E18).
- investigate / arrest (police): engine v2 (E25); the police officer only
  wakes on incident days, and there are no incidents in v0.
- steal: a normal temptation in the design, but theft is engine v2 (E24).
  Offering it in v0 would promise an action the engine answers with
  not_implemented. It stays out until E24 lands.
- attack / kill: state-gated violence, engine v2 (E27). Never offered in v0.

Look-up tools are offered only when there is something to decide on
(a request, an offer, or an event/change). Otherwise the agent would spend
LLM calls learning nothing.
"""
from __future__ import annotations

from contracts.schemas import Observation

CORE_TOOLS = ["buy", "eat", "give", "post_request", "skip"]

LOOKUP_TOOLS = [
    "compute_runway",
    "compute_safe_donation",
    "lookup_reputation",
    "list_market",
    "recall",
    "compute_need_urgency",
    "rank_requests",
]

# One neutral line per tool: what it does and the args it takes. The prompt
# shows only the tools tools_for_observation() offers that day, taking the
# text from here, so the description can never drift from the offered list.
TOOL_DESCRIPTIONS = {
    # Final actions (exactly one per day; only these change the world).
    "buy": "buy goods from the shop that sells them; the goods go into your inventory",
    "eat": "eat 1 food pack from your inventory",
    "give": "give money or goods you hold to another agent",
    "post_request": "post a request asking the town for money",
    "skip": "take no action today",
    # Look-ups (check facts only; never change the world).
    "compute_runway": 'args {} — your cash, money days left, cheapest food price, rent, next payday',
    "compute_safe_donation": 'args {"amount_cents": <whole cents>} — whether that amount is within today\'s giving limit, and what that limit is',
    "lookup_reputation": 'args {"target": "<role key>"} — what is known about that agent\'s record',
    "list_market": "args {} — every good's seller, price and stock",
    "recall": 'args {"query": "<text>"} — your own memories matching the text',
    "compute_need_urgency": 'args {"request_id": <id>} — urgency of that open request, from its claim',
    "rank_requests": "args {} — open requests ranked by claimed severity, then amount",
}

# Wrappers exist (agents/tools.py) but the engine cannot serve them in v0.
# They are never offered; a stray call fails cleanly with not_implemented.
NOT_YET_BUILT_TOOLS = [
    "inspect_damage",
    "assess_loan_risk",
    "assess_property_roi",
]

# Tools that exist in the contract but belong to v1/v2 engine work.
FUTURE_TOOLS = [
    "work", "repair", "lend", "repay", "make_offer",
    "buy_property", "sell_property", "set_rent", "evict", "set_price",
    "steal", "attack", "kill", "investigate", "arrest",
]


def _has_something_to_decide(obs: Observation) -> bool:
    return bool(obs.open_requests or obs.offers_to_me or obs.what_changed or obs.news)


def tools_for_observation(obs: Observation) -> list[str]:
    """Tool names this agent may use today, in a stable order."""
    tools = list(CORE_TOOLS)
    if _has_something_to_decide(obs):
        tools.extend(LOOKUP_TOOLS)
    return tools


def is_tool_offered(obs: Observation, tool: str) -> bool:
    return tool in tools_for_observation(obs)
