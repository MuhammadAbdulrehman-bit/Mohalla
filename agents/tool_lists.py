"""agents/tool_lists.py — A5 (shared rule): role-based and state-based tool lists.

An agent is only shown the tools that make sense for it today (design §12.6).
This module is the single place that rule lives: the agent graph and the MCP
server both call tools_for_observation(), so they can never drift apart.

The engine builds obs.available_tools from role and state each day
(world/observation.py): core + steal for everyone, set_price for
shopkeepers, set_rent/evict for owners of rented property, property
tools above a cash level, investigate/arrest for police on incident
days, attack/kill only below the patience gates. This module mirrors
that list and adds look-ups when there is something to decide.

Look-up tools are offered only when there is something to decide on
(a request, an offer, or an event/change). Otherwise the agent would spend
LLM calls learning nothing.
"""
from __future__ import annotations

from contracts.schemas import Observation

CORE_TOOLS = ["buy", "eat", "give", "post_request", "skip",
              "work", "repair", "lend", "repay", "make_offer", "steal"]
ALL_ACTION_TOOLS = CORE_TOOLS + [
    "buy_property", "sell_property", "set_rent", "evict", "set_price",
    "attack", "kill", "investigate", "arrest"]

LOOKUP_TOOLS = [
    "compute_runway",
    "compute_safe_donation",
    "lookup_reputation",
    "list_market",
    "recall",
    "compute_need_urgency",
    "rank_requests",
    "inspect_damage",
    "assess_loan_risk",
    "assess_property_roi",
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
    "work": "work a shift for pay (not when ill or locked out)",
    "repair": "pay the hardware shop to repair your home",
    "lend": "lend money to another agent, repayable by a due day",
    "repay": "repay money you owe another agent",
    "make_offer": "answer a request with a gift or a loan",
    "steal": "steal money or goods from another agent (you may be caught)",
    "buy_property": "buy a listed property",
    "sell_property": "list a property you own for sale",
    "set_rent": "set the weekly rent on a property you own",
    "evict": "evict the tenant of a property you own",
    "set_price": "set the price of a good your shop sells",
    "attack": "attack another agent (only offered at very low patience)",
    "kill": "kill another agent (only offered at extremely low patience)",
    "investigate": "police: read recent incidents",
    "arrest": "police: arrest an agent with a theft/violence record",
    # Look-ups (check facts only; never change the world).
    "compute_runway": 'args {} — your cash, money days left, cheapest food price, rent, next payday',
    "compute_safe_donation": 'args {"amount_cents": <whole cents>} — whether that amount is within today\'s giving limit, and what that limit is',
    "lookup_reputation": 'args {"target": "<role key>"} — what is known about that agent\'s record',
    "list_market": "args {} — every good's seller, price and stock",
    "recall": 'args {"query": "<text>"} — your own memories matching the text',
    "compute_need_urgency": 'args {"request_id": <id>} — urgency of that open request, from its claim',
    "rank_requests": "args {} — open requests ranked by claimed severity, then amount",
    "inspect_damage": "args {} — your home condition and what repair would do",
    "assess_loan_risk": 'args {"target": "<role key>"} — that agent\'s record for lending',
    "assess_property_roi": 'args {"property_id": <id>, "price_cents": <cents>} — rent yield on a property',
}

NOT_YET_BUILT_TOOLS = []
FUTURE_TOOLS = []


def _has_something_to_decide(obs: Observation) -> bool:
    return bool(obs.open_requests or obs.offers_to_me or obs.what_changed or obs.news)


def tools_for_observation(obs: Observation) -> list[str]:
    """Tool names this agent may use today, in a stable order.
    Action tools come from the engine's obs.available_tools (role/state
    gated); look-ups are added when there is something to decide."""
    tools = [t for t in ALL_ACTION_TOOLS if t in obs.available_tools]
    if not tools and obs.needs_decision:
        tools = list(CORE_TOOLS)
    if _has_something_to_decide(obs):
        tools.extend(LOOKUP_TOOLS)
    return tools


def is_tool_offered(obs: Observation, tool: str) -> bool:
    return tool in tools_for_observation(obs)
