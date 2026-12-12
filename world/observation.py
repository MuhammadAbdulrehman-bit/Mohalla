"""
world/observation.py - what ONE agent sees today.
Read-only: nothing in this file changes money, stats or stock.
"""
from contracts.schemas import HomeInfo, Observation, OfferToMe, OpenRequest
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

BASE_TOOLS = ["buy", "eat", "give", "post_request", "skip"]
CORE_TOOLS = BASE_TOOLS + ["work", "repair", "lend", "repay", "make_offer", "steal"]


def available_tools(world, key, agent):
    """Role/state tool list (design 12.6), built by the engine each day.
    Plain facts only: a tool being listed never suggests using it."""
    if agent["status"] != "alive":
        return []
    tools = list(CORE_TOOLS)
    cash = world.ledger.balance(key) or 0
    if cash >= e.PROPERTY_TOOL_MIN_CASH_CENTS:
        tools += ["buy_property", "sell_property"]
    owns_rented = world.db.execute(
        "SELECT COUNT(*) FROM properties WHERE owner = ? AND tenant IS NOT NULL "
        "AND tenant != ?", (key, key)).fetchone()[0]
    owns_any = world.db.execute(
        "SELECT COUNT(*) FROM properties WHERE owner = ?", (key,)).fetchone()[0]
    if owns_any:
        tools += ["sell_property"] if "sell_property" not in tools else []
    if owns_rented:
        tools += ["set_rent", "evict"]
    if world.db.execute("SELECT COUNT(*) FROM shops WHERE seller = ?",
                        (key,)).fetchone()[0]:
        tools.append("set_price")
    if key == "police_officer":
        incidents = [ev for day in (world.day - 1, world.day)
                     for ev in world.log.for_day(day)
                     if ev["kind"] in ("theft_attempt", "attack", "kill")]
        if incidents:
            tools += ["investigate", "arrest"]
    if agent["patience"] <= e.ATTACK_UNLOCK_PATIENCE:
        tools.append("attack")
    if agent["patience"] <= e.KILL_UNLOCK_PATIENCE:
        tools.append("kill")
    return tools


def offers_for(world, key):
    try:
        rows = world.db.execute(
            "SELECT id, from_agent, kind, amount_cents, due_day FROM offers "
            "WHERE to_agent = ? AND day >= ? ORDER BY id",
            (key, world.day - 1)).fetchall()
    except Exception:
        return []
    role_id = {r["key"]: r["id"] for r in e.ROLES}
    return [OfferToMe(offer_id=r[0], from_agent_id=role_id.get(r[1], 0),
                      kind=r[2], amount_cents=r[3], due_day=r[4]) for r in rows]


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
                 "disaster", "illness", "job", "loan", "loan_default",
                 "robbed", "attacked", "arrest", "released", "rent_change"}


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
        offers_to_me=offers_for(world, key) if alive else [],
        available_tools=available_tools(world, key, agent),
        needs_decision=alive,              # a dead or arrested agent gets no LLM call
    )