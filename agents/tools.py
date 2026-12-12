"""agents/tools.py — A4: tool wrappers for the v0 base actions and look-ups.

Two kinds of tool, kept strictly apart (design §12.2: the LLM is for
judgment only, the engine does bookkeeping):
- LOOK-UP tools (compute / reveal something): run during the tool rounds,
  never change the world, and are executed by execute_lookup().
- ACTION tools (buy, eat, give, post_request, skip): never executed during
  the rounds. The LLM *proposes* one as its final action; the validator
  checks it, and only the engine (via finish_day) makes it true.

Wrappers for actions the engine has not built yet (lend, property, theft,
violence, police, ...) return the engine's not_implemented error cleanly
instead of inventing a result. They are never offered to the LLM in v0
(see agents/tool_lists.py).

Money is always whole cents.
"""
from __future__ import annotations

import time

from contracts.schemas import ErrorCode, Observation, ToolResult, failure, success
from world.actions import FOOD_ITEMS
from world.config import economy as e
from world.stubs import STUBBED

from agents.tool_lists import is_tool_offered

# ---------- seller lookup (Bug 1 fix) ----------

def seller_for_item(item: str, prices: list[dict] | None = None) -> str | None:
    """Role key of the agent who sells `item`, or None if it has no seller.

    Prices (from adapter.market_prices()) are the live source: their
    "seller" is already the seller's role key in both adapters. Without
    prices, fall back to the static economy mapping: GOODS[item]["seller"]
    is a shop name ("grocery", "bakery", ...), SHOP_KEEPER maps it to the
    owner's role key. "repair" has a seller in the table but is not a
    buyable good, so it has no seller here.
    """
    if item == "repair" or item not in e.GOODS:
        return None
    if prices:
        for row in prices:
            if row.get("item") == item:
                return row.get("seller")
    return e.SHOP_KEEPER[e.GOODS[item]["seller"]]


def own_shop_items(role_key: str, prices: list[dict] | None = None) -> list[str]:
    """Buyable goods this agent sells itself (so it cannot buy them)."""
    return [item for item in e.GOODS if item != "repair"
            and seller_for_item(item, prices) == role_key]


def buyable_items(role_key: str, prices: list[dict] | None = None) -> list[str]:
    """Buyable goods sold by someone else (so this agent may buy them)."""
    return [item for item in e.GOODS if item != "repair"
            and seller_for_item(item, prices) != role_key]


# ---------- requester role name ----------
# open_requests carry the requester as a numeric from_agent_id, but give
# needs a role name ("target"). Show both: the id as-is, plus from_agent
# with the exact role-key spelling used in the valid-recipient list, so an
# agent can tell factory_worker_1/2/3 (and landlord_1/2) apart. The map
# comes from the roster (world.config.economy.ROLES), not from who is
# alive today, so a request from a now-dead agent still shows its name
# and never crashes; the valid-recipient list is what says who can
# actually be given to. An id not in the roster maps to None.

ROLE_NAME_BY_AGENT_ID = {r["id"]: r["key"] for r in e.ROLES}


def role_name_for_agent_id(agent_id) -> str | None:
    """Role key for a numeric agent id, or None if not in the roster."""
    if isinstance(agent_id, bool) or not isinstance(agent_id, int):
        return None
    return ROLE_NAME_BY_AGENT_ID.get(agent_id)


# ---------- look-up tools ----------

LOOKUP_TOOL_NAMES = [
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

ACTION_TOOL_NAMES = ["buy", "eat", "give", "post_request", "skip"]

# ---------- giving limit ----------
# The one setting for how much of the safe amount may be given in a day.
# Everything else (validator, prompt, compute_safe_donation) derives the
# limit from this; do not hard-code the fraction anywhere else.
GIVE_FRACTION_OF_SAFE = 0.5


def _cheapest_food_cents(prices: list[dict] | None = None) -> int:
    """Cheapest food pack price. Live prices when given; without them the
    static economy start prices, mirroring seller_for_item's fallback."""
    if prices:
        food = [p["price_cents"] for p in prices if p["item"] in FOOD_ITEMS]
        if food:
            return min(food)
    return min(e.GOODS[item]["start_price"] for item in FOOD_ITEMS)


def safe_amount_cents(cash_cents: int, weekly_rent_cents: int,
                      one_week_food_cents: int) -> int:
    """Cash left after setting aside one week of rent and one week of
    food, never below 0."""
    return max(0, cash_cents - weekly_rent_cents - one_week_food_cents)


def max_give_from_safe(safe_cents: int) -> int:
    """Most that may be given from a safe amount, in whole cents.
    Truncates, so the limit never rounds up."""
    return int(safe_cents * GIVE_FRACTION_OF_SAFE)


def _one_week_food_cents(prices: list[dict] | None = None) -> int:
    # One food pack covers DAYS_PER_FOOD_PACK days; a week needs ceil(7/3).
    packs_per_week = -(-e.DAYS_PER_WEEK // e.DAYS_PER_FOOD_PACK)
    return _cheapest_food_cents(prices) * packs_per_week


def max_give_cents(obs: Observation, prices: list[dict] | None = None) -> int:
    """Today's money-giving limit for this agent, in whole cents.

    safe_amount = cash - one week of rent - one week of food (never
    below 0); the limit is GIVE_FRACTION_OF_SAFE of that. The agent may
    give any whole-cent amount from 1 cent up to this limit.
    """
    safe = safe_amount_cents(obs.cash_cents, obs.home.weekly_rent_cents,
                             _one_week_food_cents(prices))
    return max_give_from_safe(safe)


def format_dollars(cents: int) -> str:
    """Whole cents as dollars, exact: $15, $15.50, $0, $0.01."""
    dollars, rest = divmod(cents, 100)
    if rest == 0:
        return f"${dollars}"
    return f"${dollars}.{rest:02d}"


def max_give_prompt_line(obs: Observation,
                         prices: list[dict] | None = None) -> str:
    """The giving limit as one plain fact for the prompt. No amount is
    suggested beyond the limit itself."""
    return f"The most you can give today is {format_dollars(max_give_cents(obs, prices))}."


def compute_runway(obs: Observation, prices: list[dict]) -> ToolResult:
    """Days of money left, from the observation and today's cheapest food."""
    cheapest = _cheapest_food_cents(prices)
    return success(
        "runway computed",
        cash_cents=obs.cash_cents,
        money_days_left=obs.money_days_left,
        cheapest_food_cents=cheapest,
        weekly_rent_cents=obs.home.weekly_rent_cents,
        next_payday_day=obs.next_payday_day,
    )


def compute_safe_donation(obs: Observation, prices: list[dict] | None,
                          amount_cents: int) -> ToolResult:
    """Whether an amount is within today's giving limit.

    safe_amount = cash minus one week of rent and one week of food
    (never below 0); max_give is GIVE_FRACTION_OF_SAFE of that, the same
    limit the validator enforces. No amount is suggested.
    """
    if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
        return failure(ErrorCode.INVALID_AMOUNT, "amount must be a whole number of cents above zero")
    safe = safe_amount_cents(obs.cash_cents, obs.home.weekly_rent_cents,
                             _one_week_food_cents(prices))
    max_give = max_give_from_safe(safe)
    return success(
        "safe donation computed",
        amount_cents=amount_cents,
        safe_amount_cents=safe,
        max_give_cents=max_give,
        affordable=amount_cents <= max_give,
    )


def compute_need_urgency(obs: Observation, request_id: int) -> ToolResult:
    """Urgency of one open request, from the CLAIM only (severity 1-5).

    The claim can be exaggerated — the design is explicit about that — so
    urgency is reported as claimed, never as verified truth.
    """
    for r in obs.open_requests:
        if r.request_id == request_id:
            return success(
                "urgency computed (claimed, unverified)",
                request_id=request_id,
                claimed_severity=r.claimed_severity,
                amount_cents=r.amount_cents,
                urgency="high" if r.claimed_severity >= 4 else "medium" if r.claimed_severity >= 2 else "low",
            )
    return failure(ErrorCode.INVALID_ARGUMENT, f"no open request {request_id}")


def rank_requests(obs: Observation) -> ToolResult:
    """Open requests ranked by claimed severity (high first), then smaller amount.

    A ranking heuristic for the LLM to start from, not a decision: the agent
    still has to verify and judge.
    """
    ranked = sorted(obs.open_requests, key=lambda r: (-r.claimed_severity, r.amount_cents))
    return success(
        "requests ranked by claimed severity",
        requests=[
            {"request_id": r.request_id, "from_agent_id": r.from_agent_id,
             "from_agent": role_name_for_agent_id(r.from_agent_id),
             "amount_cents": r.amount_cents, "claimed_severity": r.claimed_severity}
            for r in ranked
        ],
    )


def execute_lookup(adapter, memory, obs: Observation, tool: str, args: dict | None = None,
                   logger=None) -> ToolResult:
    """Run one look-up tool. Never changes the world. Returns a ToolResult.

    An action tool (buy/eat/give/post_request/skip) is NOT a look-up: if
    one arrives here, refuse it cleanly instead of executing it. The
    parser and the agent graph already re-route such entries to the final
    action; this is the last line of defence."""
    args = dict(args or {})
    started = time.monotonic()
    if tool in ACTION_TOOL_NAMES:
        result = failure(
            ErrorCode.TOOL_NOT_AVAILABLE,
            f"'{tool}' is a final action, not a look-up: it can only be "
            f"proposed as the day's one action, never run as a look-up")
    elif tool == "compute_runway":
        result = compute_runway(obs, adapter.market_prices())
    elif tool == "compute_safe_donation":
        result = compute_safe_donation(obs, adapter.market_prices(), args.get("amount_cents", 0))
    elif tool == "lookup_reputation":
        target = args.get("target")
        if not target:
            result = failure(ErrorCode.INVALID_ARGUMENT, "lookup_reputation needs a target role key")
        else:
            result = success("reputation looked up", **adapter.reputation(target))
    elif tool == "list_market":
        result = success("market listed", prices=adapter.market_prices())
    elif tool == "recall":
        result = success("memories recalled", memories=memory.recall(obs.role_key, args.get("query", "")))
    elif tool == "compute_need_urgency":
        result = compute_need_urgency(obs, args.get("request_id", -1))
    elif tool == "rank_requests":
        result = rank_requests(obs)
    elif tool == "inspect_damage":
        result = failure(ErrorCode.NOT_IMPLEMENTED,
                         "inspect_damage is not built yet: engine v0 has no damage data (E17, v1)")
    elif tool == "assess_loan_risk":
        result = failure(ErrorCode.NOT_IMPLEMENTED,
                         "assess_loan_risk needs the reputation ledger (E22, v1)")
    elif tool == "assess_property_roi":
        result = failure(ErrorCode.NOT_IMPLEMENTED,
                         "assess_property_roi needs the property market (E18, v1)")
    else:
        result = failure(ErrorCode.TOOL_NOT_AVAILABLE, f"unknown look-up tool '{tool}'")
    if logger is not None:
        logger.tool_call(day=obs.day, agent=obs.role_key, tool=tool, arguments=args,
                         ok=result.ok,
                         error_code=result.error_code.value if result.error_code else None,
                         seconds=time.monotonic() - started, message=result.message)
    return result


# ---------- action tools: build (propose) only, never execute ----------

def build_action(obs: Observation, action: dict, prices: list[dict] | None = None,
                 recipient_names: list[str] | None = None) -> ToolResult:
    """Validate the shape of a proposed final action and return it as data.

    This does NOT apply the action. Only the engine, via finish_day, does.
    `prices` (adapter.market_prices()) is the live seller source for the
    own-shop buy check; without it the static economy mapping is used.
    `recipient_names` is the valid give "target" list (other living
    agents); without it every other role is valid.
    """
    ok, error = validate_action(obs, action, prices=prices,
                                recipient_names=recipient_names)
    if not ok:
        return failure(ErrorCode.INVALID_ARGUMENT, error)
    return success("action proposed", action={**action, "agent": obs.role_key})


def stubbed_action(kind: str) -> ToolResult:
    """The clean answer for an action the engine has not built yet."""
    if kind in STUBBED:
        return failure(ErrorCode.NOT_IMPLEMENTED, f"'{kind}' is not built yet")
    return failure(ErrorCode.TOOL_NOT_AVAILABLE, f"action '{kind}' is not built yet")


# ---------- validator (A2/A3: the retry loop) ----------

def validate_action(obs: Observation, action: dict | None,
                    prices: list[dict] | None = None,
                    recipient_names: list[str] | None = None) -> tuple[bool, str]:
    """Check a proposed final action against the observation.

    Returns (True, "") or (False, "why not"). Checks only what the agent can
    know from its observation; the engine re-checks everything at apply time.
    `prices` (adapter.market_prices()) is the live seller source for the
    own-shop buy check; without it the static economy mapping is used.
    `recipient_names` (other living agents, the same list the prompt
    shows) is the valid give "target" list; without it every other role
    is valid, matching the prompt fallback. An invented target is
    rejected here, so the agent gets its normal retries and the day is
    not burned on an engine unknown_agent failure.
    """
    if not isinstance(action, dict):
        return False, "action must be an object"
    kind = action.get("type")
    if kind not in ACTION_TOOL_NAMES:
        if kind in STUBBED or kind is None:
            return False, f"'{kind}' is not available in v0"
        return False, f"unknown action '{kind}'"
    if kind not in obs.available_tools and kind != "skip":
        return False, f"'{kind}' is not offered to this agent today"
    if kind == "skip":
        return True, ""
    if kind == "buy":
        item = action.get("item")
        quantity = action.get("quantity", 1)
        if item not in e.GOODS or item == "repair":
            return False, f"'{item}' cannot be bought this way"
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
            return False, "quantity must be a whole number above zero"
        seller = seller_for_item(item, prices)
        if seller is not None and seller == obs.role_key:
            return False, (f"you cannot buy '{item}' from your own shop: "
                           f"you sell it. Buy from another shop instead "
                           f"({', '.join(buyable_items(obs.role_key, prices))}).")
        return True, ""
    if kind == "eat":
        item = action.get("item")
        if item not in FOOD_ITEMS:
            return False, f"'{item}' is not food"
        if obs.inventory.get(item, 0) < 1:
            return False, f"you do not have {item}"
        if obs.food_days_left + e.DAYS_PER_FOOD_PACK > e.HUNGER_MAX_DAYS:
            return False, "you are too full: the food bar would overflow"
        return True, ""
    if kind == "give":
        target = action.get("target")
        amount = action.get("amount_cents")
        item = action.get("item")
        if target == obs.role_key:
            return False, "you cannot give to yourself"
        valid_recipients = recipient_names
        if valid_recipients is None:
            valid_recipients = [r["key"] for r in e.ROLES
                                if r["key"] != obs.role_key]
        if target not in valid_recipients:
            return False, f"'{target}' is not a valid recipient name"
        if (amount is None) == (item is None):
            return False, "give money or goods, not both and not neither"
        if amount is not None:
            if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
                return False, "amount must be a whole number of cents above zero"
            # Giving limit: any whole-cent amount up to max_give is
            # allowed; above it is rejected here (normal retries, the
            # day is not burned). The message states the limit only —
            # no amount is suggested.
            max_give = max_give_cents(obs, prices)
            if amount > max_give:
                return False, (f"you can give at most "
                               f"{format_dollars(max_give)} "
                               f"({max_give} cents) today")
            if amount > obs.cash_cents:
                return False, "you do not have that much cash"
        else:
            if item not in e.GOODS or item == "repair":
                return False, f"'{item}' cannot be given"
            if obs.inventory.get(item, 0) < action.get("quantity", 1):
                return False, f"you do not have {item}"
        return True, ""
    if kind == "post_request":
        amount = action.get("amount_cents")
        severity = action.get("claimed_severity")
        reason = action.get("reason", "")
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            return False, "amount must be a whole number of cents above zero"
        if not isinstance(severity, int) or isinstance(severity, bool) or not 1 <= severity <= 5:
            return False, "severity must be a whole number from 1 to 5"
        if not isinstance(reason, str) or len(reason) > e.MAX_REASON_CHARS:
            return False, "reason must be text of at most 140 characters"
        if any(r.from_agent_id == obs.agent_id for r in obs.open_requests):
            return False, "you already have an open request"
        return True, ""
    return False, f"unhandled action '{kind}'"


def describe_tools(obs: Observation) -> str:
    """Short tool list for the LLM prompt: only the tools offered today."""
    offered = [t for t in ACTION_TOOL_NAMES + LOOKUP_TOOL_NAMES if is_tool_offered(obs, t)]
    return ", ".join(offered)
