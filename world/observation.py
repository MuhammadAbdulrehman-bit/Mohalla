"""
world/observation.py - what ONE agent sees today.
Read-only: nothing in this file changes money, stats or stock.
"""
from contracts.schemas import HomeInfo, Observation, OpenRequest
from world.actions import FOOD_ITEMS
from world.config import economy as e
from world.daily import is_payday


def home_info(world, key):
    """Where the agent lives, in the shape the Observation needs."""
    home = world.props.home_of(key)
    if home is None:
        return HomeInfo(home_type="homeless", weekly_rent_cents=0, condition=0.0)
    return HomeInfo(
        home_type=home["kind"],
        weekly_rent_cents=home["weekly_rent_cents"],
        condition=round(home["condition_points"], 1),
    )


def next_payday(day):
    """The first payday AFTER today. If today is payday, wages were already paid this morning."""
    for later in range(day + 1, day + e.DAYS_PER_WEEK + 1):
        if is_payday(later):
            return later
    raise RuntimeError("no payday found: check PAYDAY in economy.py")


def cheapest_food_cents_per_day(world):
    """What one day of food costs at today's cheapest food price."""
    prices = []
    for item in FOOD_ITEMS:
        shop = world.market.get_shop(item)
        if shop is not None:
            prices.append(shop["price_cents"])
    return min(prices) * e.HUNGER_DROP_PER_DAY / e.DAYS_PER_FOOD_PACK


def money_days_left(world, key, home):
    """Days the agent can eat after setting aside one week of rent.
    Wages are NOT counted, because they are not guaranteed today."""
    free_cash = max(0, world.ledger.balance(key) - home.weekly_rent_cents)
    days = free_cash / cheapest_food_cents_per_day(world)
    return round(min(days, e.MONEY_DAYS_LEFT_CAP), 1)

BASE_TOOLS = ["buy", "eat", "give", "post_request", "skip"]   # v0: the five base actions


def visible_requests(world):
    """Open help requests from living agents. Only the CLAIM is shown, never the true need."""
    shown = []
    for r in world.board.open_requests():
        requester = world.state.get(r["from_agent"])
        if requester is None or requester["status"] != "alive":
            continue
        shown.append(OpenRequest(
            request_id=r["request_id"],
            from_agent_id=requester["id"],
            kind=r["kind"],
            amount_cents=r["amount_cents"],
            claimed_severity=r["claimed_severity"],
            reason=r["reason"],
            day_posted=r["day_posted"],
        ))
    return shown


PRIVATE_KINDS = {"aid", "request", "hungry", "rent_paid", "rent_overdue",
                 "evicted", "homeless", "action_failed",
                 "disaster", "illness", "job"}


def _recent_events(world):
    """Events from yesterday and from this morning: the two days an agent should know about."""
    events = []
    for day in (world.day - 1, world.day):
        events.extend(world.log.for_day(day))
    return events


def public_news(world):
    """Town-wide news. The same text for every agent."""
    return [f"Day {ev['day']}: {ev['text']}"
            for ev in _recent_events(world) if ev["kind"] == "news"]


def changes_for(world, key):
    """What happened to THIS agent. Other agents' private events are never included."""
    lines = []
    for ev in _recent_events(world):
        if ev["kind"] not in PRIVATE_KINDS:
            continue
        # A hunger warning is about THIS morning's food_days_left and the
        # packs held right now. Yesterday's warning (with yesterday's pack
        # count) must not sit next to today's and look current, so only
        # today's hungry event is shown. Other events keep the
        # yesterday+today window (e.g. a failed action reported next day).
        if ev["kind"] == "hungry" and ev["day"] != world.day:
            continue
        if ev["agent"] == key or ev["data"].get("receiver") == key:
            lines.append(f"Day {ev['day']}: {ev['text']}")
    return lines

def build_observation(world, key):
    """Everything one agent may see today. Reads only, changes nothing."""
    agent = world.state.get(key)
    if agent is None:
        raise ValueError(f"no agent '{key}'")
    alive = agent["status"] == "alive"
    home = home_info(world, key)

    return Observation(
        day=world.day,
        agent_id=agent["id"],
        role_key=key,
        cash_cents=world.ledger.balance(key),
        inventory=world.market.inventory_of(key),
        food_days_left=agent["food_days_left"],
        wellness=agent["wellness"],
        patience=agent["patience"],
        money_days_left=money_days_left(world, key, home),
        is_ill=bool(agent.get("illness_id")),
        job_status=agent["job_status"],
        home=home,
        next_payday_day=next_payday(world.day),
        news=public_news(world) if alive else [],
        what_changed=changes_for(world, key) if alive else [],
        open_requests=visible_requests(world) if alive else [],
        available_tools=list(BASE_TOOLS) if alive else [],
        needs_decision=alive,              # a dead or arrested agent gets no LLM call
    )