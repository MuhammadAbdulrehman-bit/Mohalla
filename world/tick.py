"""
world/tick.py - one simulated day, in the fixed order.
"""
import random

from contracts.schemas import ErrorCode, failure
from world import extended
from world.actions import buy, eat, give, post_request, skip
from world.daily import start_of_day
from world.events import advance_events
from world.stubs import STUBBED, not_implemented

def apply_action(world, day, action):
    """Run one action (a dictionary) through the right function. Returns a ToolResult."""
    key = action.get("agent")
    kind = action.get("type")
    if kind == "buy":
        if action.get("item") == "medicine":
            from world.actions import buy_medicine
            return buy_medicine(world, key, action.get("quantity", 1), day)
        return buy(world.ledger, world.state, world.market, key,
                   action.get("item"), action.get("quantity", 1), day)
    if kind == "eat":
        return eat(world.state, world.market, key, action.get("item"), world=world)
    if kind == "give":
        return give(world.ledger, world.state, world.market, world.log, key,
                    action.get("target"), day, amount_cents=action.get("amount_cents"),
                    item=action.get("item"), quantity=action.get("quantity", 1))
    if kind == "post_request":
        return post_request(world.state, world.board, world.log, key, day,
                            action.get("amount_cents"), action.get("claimed_severity"),
                            action.get("reason", ""))
    if kind == "skip":
        return skip(world.state, key)
    if kind == "work":
        return extended.work(world, key)
    if kind == "repair":
        return extended.repair(world, key)
    if kind == "lend":
        return extended.lend(world, key, action.get("target"),
                             action.get("amount_cents"), action.get("due_day"))
    if kind == "repay":
        return extended.repay(world, key, action.get("target"),
                              action.get("amount_cents"))
    if kind == "make_offer":
        return extended.make_offer(world, key, target=action.get("target"),
                                   request_id=action.get("request_id"),
                                   offer_kind=action.get("offer_kind") or "gift",
                                   amount_cents=action.get("amount_cents"),
                                   due_day=action.get("due_day"))
    if kind == "buy_property":
        return extended.buy_property(world, key, action.get("property_id"))
    if kind == "sell_property":
        return extended.sell_property(world, key, action.get("property_id"),
                                      action.get("price_cents"))
    if kind == "set_rent":
        return extended.set_rent(world, key, action.get("property_id"),
                                 action.get("price_cents"))
    if kind == "evict":
        return extended.evict(world, key, action.get("property_id"))
    if kind == "set_price":
        return extended.set_price(world, key, action.get("item"),
                                  action.get("price_cents"))
    if kind == "steal":
        return extended.steal(world, key, action.get("target"),
                              amount_cents=action.get("amount_cents"),
                              item=action.get("item"),
                              quantity=action.get("quantity", 1))
    if kind == "attack":
        return extended.attack(world, key, action.get("target"))
    if kind == "kill":
        return extended.kill(world, key, action.get("target"))
    if kind == "investigate":
        return extended.investigate(world, key, action.get("target"))
    if kind == "arrest":
        return extended.arrest(world, key, action.get("target"))

    if kind in STUBBED:
        return not_implemented(kind)
    
    return failure(ErrorCode.TOOL_NOT_AVAILABLE, f"action '{kind}' is not built yet")


# def run_day(world, actions):
#     """Run one whole day. actions is a list of dictionaries like
#     {"agent": "nurse", "type": "buy", "item": "food_grocery", "quantity": 1}."""
#     day = world.day + 1

#     # 1. The engine does automatic things.
#     start_of_day(world.ledger, world.state, day, world.props)
#     world.market.restock()
#     expired = world.board.expire(day)

#     # 2-3. Sort first (arrival order must not matter), then shuffle with the seed.
#     actions = sorted(actions, key=lambda a: str(a.get("agent")))
#     rng = random.Random(f"{world.seed}:{day}")
#     rng.shuffle(actions)
#     order = [a.get("agent") for a in actions]
#     world.log.add(day, "action_order", None, "order: " + ", ".join(map(str, order)), order=order)

#     results, acted = [], set()
#     for action in actions:
#         key = action.get("agent")
#         if key in acted:
#             result = failure(ErrorCode.ALREADY_ACTED_TODAY, "one action per day")
#         else:
#             result = apply_action(world, day, action)
#             acted.add(key)
#         results.append({
#             "agent": key,
#             "type": action.get("type"),
#             "ok": result.ok,
#             "error_code": result.error_code.value if result.error_code else None,
#             "message": result.message,
#         })

#     # 4. Theft, violence, arrests and deaths are resolved here. (Added in v2.)

#     # 5. Write the day log and check the money.
#     check = world.ledger.money_check()
#     world.log.add(day, "day_end", None, f"day {day} ended",
#                   money_ok=check.ok, actions=len(results))
#     if not check.ok:
#         world.log.add(day, "alarm", None, "money check failed", total_cents=check.total_cents)
#     world.day = day

#     return {
#         "day": day,
#         "order": order,
#         "results": results,
#         "expired_requests": expired,
#         "money_ok": check.ok,
#         "alive": world.state.alive_count(),
#     }
def _log_morning(world, day, data):
    """Tell each affected agent what happened to them this morning."""
    for key in data.get("hungry", []):
        # Say what is actually true: food_days_left hit 0, but the agent
        # may still be holding packs. "You have no food left" when the
        # inventory holds 7 packs reads as "go buy food" (week1 log).
        packs = sum(qty for item, qty in world.market.inventory_of(key).items()
                    if item.startswith("food_") and qty > 0)
        if packs:
            noun = "pack" if packs == 1 else "packs"
            text = f"You are out of food days. You have {packs} {noun} you can eat."
        else:
            text = "You are out of food days and have no food packs."
        world.log.add(day, "hungry", key, text)
    rent = data.get("rent", {})
    for key in rent.get("paid", []):
        world.log.add(day, "rent_paid", key, "You paid your rent.")
    for key in rent.get("overdue", []):
        world.log.add(day, "rent_overdue", key, "Your rent is overdue. Pay it or you lose your home.")
    for key in rent.get("evicted", []):
        world.log.add(day, "evicted", key, "You were evicted and have no home.")
    for key in data.get("homeless", []):
        world.log.add(day, "homeless", key, "You have no home.")

def begin_day(world):
    """Morning: the engine does its automatic things. Agents decide AFTER this."""
    day = world.day + 1
    morning = start_of_day(world.ledger, world.state, day, world.props)
    advance_events(world, day)   # illness progression/spread, job-return rolls
    extended.advance_extended(world, day)  # arrest release, loan defaults
    _log_morning(world, day, morning.data)
    world.market.restock()
    expired = world.board.expire(day)
    world.day = day
    return {"day": day, "expired_requests": expired}


def finish_day(world, actions, expired=None):
    """Afternoon: apply the actions agents chose, in a saved random order, then close the day."""
    day = world.day

    # Sort first (arrival order must not matter), then shuffle with the seed.
    actions = sorted(actions, key=lambda a: str(a.get("agent")))
    rng = random.Random(f"{world.seed}:{day}")
    rng.shuffle(actions)
    order = [a.get("agent") for a in actions]
    world.log.add(day, "action_order", None, "order: " + ", ".join(map(str, order)), order=order)

    results, acted = [], set()
    for action in actions:
        key = action.get("agent")
        if key in acted:
            result = failure(ErrorCode.ALREADY_ACTED_TODAY, "one action per day")
        else:
            result = apply_action(world, day, action)
            acted.add(key)
        code = result.error_code.value if result.error_code else None
        if not result.ok:
            world.log.add(day, "action_failed", key,
                          f"Your {action.get('type')} did not work: {result.message}",
                          error_code=code)
        results.append({
            "agent": key,
            "type": action.get("type"),
            "ok": result.ok,
            "error_code": code,
            "message": result.message,
        })

    # Theft, violence, arrests and deaths are resolved here. (Added in v2.)

    check = world.ledger.money_check()
    world.log.add(day, "day_end", None, f"day {day} ended",
                  money_ok=check.ok, actions=len(results))
    if not check.ok:
        world.log.add(day, "alarm", None, "money check failed", total_cents=check.total_cents)

    return {
        "day": day,
        "order": order,
        "results": results,
        "expired_requests": expired or [],
        "money_ok": check.ok,
        "alive": world.state.alive_count(),
    }


def run_day(world, actions):
    """A whole day in one call (morning, then actions). Used by tests and the autopilot."""
    morning = begin_day(world)
    return finish_day(world, actions, morning["expired_requests"])