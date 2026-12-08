"""
world/actions.py - things agents ask the world to do.
The engine checks first, then changes the world, then returns a ToolResult.
"""
from contracts.schemas import ErrorCode, failure, success
from world.config import economy as e
from world.ledger import SINK

FOOD_ITEMS = [item for item in e.GOODS if item.startswith("food_")]


def _living_agent(state, key):
    """Returns (agent, None) if the agent exists and is alive, otherwise (None, error)."""
    agent = state.get(key)
    if agent is None:
        return None, failure(ErrorCode.UNKNOWN_AGENT, f"no agent '{key}'")
    if agent["status"] != "alive":
        return None, failure(ErrorCode.AGENT_UNAVAILABLE, f"'{key}' is {agent['status']}")
    return agent, None


def buy(ledger, state, market, key, item, quantity, day):
    """Buy from the shop that sells this item. All checks come before any money moves."""
    agent, error = _living_agent(state, key)
    if error:
        return error
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
        return failure(ErrorCode.INVALID_ARGUMENT, "quantity must be a whole number above zero")

    shop = market.get_shop(item)
    if shop is None or item == "repair":
        return failure(ErrorCode.INVALID_ARGUMENT, f"'{item}' cannot be bought this way")
    seller = shop["seller"]
    if seller == key:
        return failure(ErrorCode.INVALID_ARGUMENT, "you cannot buy from your own shop")
    seller_agent = state.get(seller)
    if seller_agent is None or seller_agent["status"] != "alive":
        return failure(ErrorCode.AGENT_UNAVAILABLE, "the shop is closed")
    if shop["stock"] is not None and shop["stock"] < quantity:
        return failure(ErrorCode.OUT_OF_STOCK, f"only {shop['stock']} left")

    total = shop["price_cents"] * quantity
    wholesale_total = shop["wholesale_cents"] * quantity
    if ledger.balance(key) < total:
        return failure(
            ErrorCode.INSUFFICIENT_FUNDS,
            f"costs {total} cents, you have {ledger.balance(key)}",
        )
    if ledger.balance(seller) + total < wholesale_total:
        return failure(ErrorCode.INSUFFICIENT_FUNDS, "the shop cannot afford the wholesale cost at this price")

    # Everything is checked. Now the money and the goods move.
    paid = ledger.transfer(key, seller, total, day, f"buy {item}")
    if not paid.ok:
        return paid
    cost = ledger.transfer(seller, SINK, wholesale_total, day, f"wholesale {item}")
    if not cost.ok:
        return cost
    market.take_stock(item, quantity)
    market.add_item(key, item, quantity)
    return success(
        "bought", item=item, quantity=quantity,
        paid_cents=total, balance_cents=ledger.balance(key),
    )


def eat(state, market, key, item):
    """Use one food pack from the inventory to get food days back."""
    agent, error = _living_agent(state, key)
    if error:
        return error
    if item not in FOOD_ITEMS:
        return failure(ErrorCode.INVALID_ARGUMENT, f"'{item}' is not food")
    if agent["food_days_left"] + e.DAYS_PER_FOOD_PACK > e.HUNGER_MAX_DAYS:
        return failure(ErrorCode.INVALID_ARGUMENT, "you are too full: the food bar would overflow")

    removed = market.remove_item(key, item, 1)
    if not removed.ok:
        return removed
    state.change(key, "food_days_left", e.DAYS_PER_FOOD_PACK)
    state.change(key, "patience", e.PATIENCE_GAIN_ATE_WELL)
    return success("ate", item=item, food_days_left=state.get(key)["food_days_left"])


def give(ledger, state, market, log, giver, receiver, day,
         amount_cents=None, item=None, quantity=1):
    """Give money OR goods to another agent. Exactly one of amount_cents / item."""
    _, error = _living_agent(state, giver)
    if error:
        return error
    _, error = _living_agent(state, receiver)
    if error:
        return error
    if giver == receiver:
        return failure(ErrorCode.INVALID_ARGUMENT, "you cannot give to yourself")
    if (amount_cents is None) == (item is None):
        return failure(ErrorCode.INVALID_ARGUMENT, "give money or goods, not both and not neither")

    if amount_cents is not None:
        result = ledger.transfer(giver, receiver, amount_cents, day, "gift")
        if not result.ok:
            return result
        what = f"${amount_cents / 100:.2f}"
        data = {"form": "money", "amount_cents": amount_cents}
    else:
        if item not in e.GOODS or item == "repair":
            return failure(ErrorCode.INVALID_ARGUMENT, f"'{item}' cannot be given")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
            return failure(ErrorCode.INVALID_ARGUMENT, "quantity must be a whole number above zero")
        removed = market.remove_item(giver, item, quantity)
        if not removed.ok:
            return removed
        market.add_item(receiver, item, quantity)
        what = f"{quantity} x {item}"
        data = {"form": "goods", "item": item, "quantity": quantity}

    state.change(receiver, "patience", e.PATIENCE_GAIN_RECEIVED_HELP)
    log.add(day, "aid", giver, f"{giver} gave {receiver} {what}", receiver=receiver, **data)
    return success("given", **data)


def skip(state, key):
    """Do nothing today. Only a living agent can skip."""
    _, error = _living_agent(state, key)
    if error:
        return error
    return success("skipped")

def post_request(state, board, log, key, day, amount_cents, claimed_severity, reason=""):
    """Ask the town for money. Only the claim is stored. No money moves."""
    _, error = _living_agent(state, key)
    if error:
        return error
    if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
        return failure(ErrorCode.INVALID_ARGUMENT, "amount must be a whole number of cents above zero")
    if (not isinstance(claimed_severity, int) or isinstance(claimed_severity, bool)
            or not 1 <= claimed_severity <= 5):
        return failure(ErrorCode.INVALID_ARGUMENT, "severity must be a whole number from 1 to 5")
    if not isinstance(reason, str) or len(reason) > e.MAX_REASON_CHARS:
        return failure(ErrorCode.INVALID_ARGUMENT, f"reason must be text of at most {e.MAX_REASON_CHARS} characters")
    if len(board.open_for(key)) >= e.MAX_OPEN_REQUESTS_PER_AGENT:
        return failure(ErrorCode.INVALID_ARGUMENT, "you already have an open request")

    request_id = board.add(key, amount_cents, claimed_severity, reason, day)
    log.add(
        day, "request", key,
        f"{key} asked for ${amount_cents / 100:.2f} (severity {claimed_severity})",
        request_id=request_id, amount_cents=amount_cents, claimed_severity=claimed_severity,
    )
    return success("request posted", request_id=request_id)