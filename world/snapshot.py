"""
world/snapshot.py - read-only views of the world, in the shapes from contracts/schemas.py.
Nothing in this file changes the world.
"""
from contracts.schemas import (
    AgentSnapshot, AgentStatus, MetricsSnapshot, OpenRequest,
    PriceSnapshot, TownSnapshot, WorldEvent,
)
from world.config import economy as e
from world.metrics import gini, top_share

_ROLE = {r["key"]: r for r in e.ROLES}


def _agent_id(key):
    role = _ROLE.get(key)
    return role["id"] if role else None


def agent_snapshot(world, key):
    """One agent as the dashboard sees it, or None if there is no such agent."""
    agent = world.state.get(key)
    if agent is None:
        return None
    role = _ROLE[key]
    home = world.props.home_of(key)
    owned = world.db.execute(
        "SELECT COUNT(*) FROM properties WHERE owner = ?", (key,)
    ).fetchone()[0]
    return AgentSnapshot(
        agent_id=role["id"],
        role_key=key,
        name=role["name"],
        status=AgentStatus(agent["status"]),
        cash_cents=world.ledger.balance(key),
        food_days_left=agent["food_days_left"],
        wellness=agent["wellness"],
        patience=agent["patience"],
        is_ill=bool(agent.get("illness_id")),
        job_status=agent["job_status"],
        home_type=home["kind"] if home else "homeless",
        properties_owned=owned,
        weekly_income_cents=e.weekly_from_monthly(role.get('monthly_wage', 0)),
        cause_of_exit=agent.get('cause_of_exit'),
    )


def price_snapshots(world):
    items = [row[0] for row in world.db.execute("SELECT item FROM shops ORDER BY item")]
    snaps = []
    for item in items:
        shop = world.market.get_shop(item)
        snaps.append(PriceSnapshot(
            item=item,
            seller_role_key=shop["seller"],
            wholesale_cents=shop["wholesale_cents"],
            price_cents=shop["price_cents"],
            stock=shop["stock"],
        ))
    return snaps


def ending_label(world):
    """Collapse/survival label (design 11), or None while running.
    Collapse: fewer than MIN_AGENTS_BEFORE_COLLAPSE alive, or no food
    seller left. Label = most common disappearance cause. Survived:
    reached DEFAULT_MAX_DAYS."""
    alive = world.state.alive_count()
    food_sellers = ("grocery_owner", "bakery_owner", "tea_stall_owner")
    seller_alive = any(world.state.get(k)["status"] == "alive"
                       for k in food_sellers)
    if alive < e.MIN_AGENTS_BEFORE_COLLAPSE or not seller_alive:
        causes = [r[0] for r in world.db.execute(
            "SELECT cause_of_exit FROM agents WHERE status != 'alive' "
            "AND cause_of_exit IS NOT NULL").fetchall()]
        label = max(set(causes), key=causes.count) if causes else "collapse"
        names = {"violence": "Violence and anarchy", "disease": "Outbreak",
                 "starvation": "Famine",
                 "exodus": "Exodus (economic collapse)"}
        return f"{names.get(label, label)} — town collapsed on day {world.day} " \
               f"({alive} alive)"
    import os
    max_days = int(os.environ.get("MOHALLA_MAX_DAYS", e.DEFAULT_MAX_DAYS))
    if world.day >= max_days:
        return f"Survived to day {world.day}"
    return None


def town_snapshot(world):
    return TownSnapshot(
        day=world.day,
        running=getattr(world, "running", False),
        agents=[agent_snapshot(world, r["key"]) for r in e.ROLES],
        prices=price_snapshots(world),
        money=world.ledger.money_check(),
        alive_count=world.state.alive_count(),
        ending_label=ending_label(world),
    )


def events_for(world, day):
    return [
        WorldEvent(day=ev["day"], kind=ev["kind"], agent_id=_agent_id(ev["agent"]),
                   text=ev["text"], data=ev["data"])
        for ev in (world.log.all() if day is None else world.log.for_day(day))
    ]


def open_requests(world):
    return [
        OpenRequest(
            request_id=r["request_id"], from_agent_id=_agent_id(r["from_agent"]),
            kind=r["kind"], amount_cents=r["amount_cents"],
            claimed_severity=r["claimed_severity"], reason=r["reason"],
            day_posted=r["day_posted"],
        )
        for r in world.board.open_requests()
    ]


def _count_events(world, kind):
    return world.db.execute("SELECT COUNT(*) FROM events WHERE kind = ?", (kind,)).fetchone()[0]


def metrics_snapshot(world):
    wealth = [world.ledger.balance(key) for key in world.state.alive_keys()]   # cash only for now
    aid = world.db.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM transactions WHERE reason = 'gift'"
    ).fetchone()[0]
    return MetricsSnapshot(
        day=world.day,
        gini=gini(wealth),
        top_wealth_share=top_share(wealth),
        alive_count=len(wealth),
        aid_given_cents=aid,
        theft_attempts=_count_events(world, "theft_attempt"),
        evictions=_count_events(world, "eviction"),
    )