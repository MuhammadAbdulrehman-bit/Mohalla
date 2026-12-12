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


def buy_medicine(world, key, quantity, day):
    """Buy medicine; if ill, one dose is taken at once and treats it."""
    result = buy(world.ledger, world.state, world.market, key,
                 "medicine", quantity, day)
    if not result.ok:
        return result
    from world.extended import treat_illness
    if treat_illness(world, key):
        world.market.remove_item(key, "medicine", 1)
        result.data["treated"] = True
        result.message = "bought medicine and took it: illness treated"
    return result


def eat(state, market, key, item, world=None):
    """Use one food pack (food days), a cake (wellness), or medicine."""
    agent, error = _living_agent(state, key)
    if error:
        return error
    if item in ("cake", "medicine"):
        removed = market.remove_item(key, item, 1)
        if not removed.ok:
            return removed
        if item == "cake":
            state.change(key, "wellness", e.CAKE_WELLNESS_GAIN)
            return success("ate cake", item=item,
                           wellness=state.get(key)["wellness"])
        if world is not None:
            from world.extended import treat_illness
            treated = treat_illness(world, key)
        else:
            treated = False
        return success("took medicine", item=item, treated=treated)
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


def generosity_points(value_cents):
    """Points a successful give earns the giver, from the value given.

    Base points for giving at all, plus one point per
    GENEROSITY_CENTS_PER_POINT of value. No cap. This is our study
    metric only: the points are recorded in the event log data and in
    metrics, never returned to the agent or put in an Observation.
    """
    return e.GENEROSITY_BASE_POINTS + value_cents // e.GENEROSITY_CENTS_PER_POINT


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
        value_cents = amount_cents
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
        # Goods are valued at the current shop price, the same price
        # the buy action charges. Fall back to the starting price if
        # the shop line is somehow missing.
        shop = market.get_shop(item)
        price_cents = shop["price_cents"] if shop else e.GOODS[item]["start_price"]
        value_cents = quantity * price_cents

    # Only a successful give to another living agent reaches here:
    # self-gives, dead/unknown receivers and failed transfers all
    # returned above, so they earn 0. Trading gifts back and forth
    # earns both sides points; that gaming is allowed and visible.
    points = generosity_points(value_cents)
    state.add_generosity(giver, points)
    state.change(receiver, "patience", e.PATIENCE_GAIN_RECEIVED_HELP)
    # Points go in the event data only. The result returned to the
    # agent (success below) must not carry them: agents never see
    # their generosity score.
    log.add(day, "aid", giver, f"{giver} gave {receiver} {what}",
            receiver=receiver, generosity_points=points, **data)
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