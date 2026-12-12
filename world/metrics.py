"""
world/metrics.py - numbers for the charts. Read-only.
"""
import math

from world.config import economy as e


def gini(values):
    """0 means everyone has the same. Close to 1 means one agent has almost everything."""
    xs = sorted(values)
    n = len(xs)
    total = sum(xs)
    if n == 0 or total == 0:
        return 0.0
    weighted = sum((i + 1) * x for i, x in enumerate(xs))
    return round((2 * weighted) / (n * total) - (n + 1) / n, 4)


def top_share(values, fraction=0.2):
    """Share of all the wealth held by the richest fifth of agents (at least one agent)."""
    xs = sorted(values, reverse=True)
    if not xs or sum(xs) == 0:
        return 0.0
    k = max(1, math.ceil(len(xs) * fraction))
    return round(sum(xs[:k]) / sum(xs), 4)


def generosity_summary(state):
    """Each agent's generosity score and the town total, for our charts.

    Read-only. This is the ONLY place the score is surfaced: the
    snapshot shapes live in contracts/schemas.py (AgentSnapshot /
    MetricsSnapshot have no generosity field), and agents must never
    see the score, so it is deliberately not in snapshot.py or in
    any Observation. Includes dead agents: their score is part of
    the study record.
    """
    per_agent = {}
    for role in e.ROLES:
        agent = state.get(role["key"])
        per_agent[role["key"]] = agent["generosity"] if agent else 0
    return {"per_agent": per_agent, "town_total": sum(per_agent.values())}


def full_metrics(world):
    """Everything for the report/charts (E31), beyond MetricsSnapshot.
    Read-only plain dict: inequality, greed, aid, theft, gouging,
    disappearance causes, loans, illness/unemployment, generosity."""
    from world.extended import ensure_tables
    ensure_tables(world)
    alive = world.state.alive_keys()
    wealth = {k: world.ledger.balance(k) or 0 for k in alive}
    total_wealth = sum(wealth.values()) or 1
    props = world.db.execute(
        "SELECT owner, COUNT(*) FROM properties WHERE owner != 'town' "
        "GROUP BY owner").fetchall()
    total_props = sum(c for _, c in props) or 1
    aid = world.db.execute(
        "SELECT COALESCE(SUM(amount_cents),0) FROM transactions "
        "WHERE reason='gift'").fetchone()[0]
    markups = []
    for item, wholesale, price in world.db.execute(
            "SELECT item, wholesale_cents, price_cents FROM shops").fetchall():
        markups.append({"item": item, "wholesale_cents": wholesale,
                        "price_cents": price,
                        "markup": round(price / wholesale, 3) if wholesale else None})
    causes = dict(world.db.execute(
        "SELECT cause_of_exit, COUNT(*) FROM agents WHERE status != 'alive' "
        "AND cause_of_exit IS NOT NULL GROUP BY cause_of_exit").fetchall())
    thefts = world.db.execute(
        "SELECT COUNT(*) FROM events WHERE kind='theft_attempt'").fetchone()[0]
    caught = world.db.execute(
        "SELECT COUNT(*) FROM reputation WHERE kind='theft'").fetchone()[0]
    loans = dict(world.db.execute(
        "SELECT status, COUNT(*) FROM loans GROUP BY status").fetchall())
    outstanding = world.db.execute(
        "SELECT COALESCE(SUM(outstanding_cents),0) FROM loans "
        "WHERE status IN ('open','defaulted')").fetchone()[0]
    rent_burden = {}
    for role in e.ROLES:
        home = world.props.home_of(role["key"])
        weekly = e.weekly_from_monthly(role["monthly_wage"])
        if home and weekly:
            rent_burden[role["key"]] = round(home["weekly_rent_cents"] / weekly, 3)
    gen = generosity_summary(world.state)
    return {
        "day": world.day, "alive_count": len(alive),
        "gini": gini(list(wealth.values())),
        "top_wealth_share": top_share(list(wealth.values())),
        "wealth_cents": wealth,
        "property_concentration": {o: round(c / total_props, 3) for o, c in props},
        "aid_given_cents": aid,
        "aid_to_wealth_ratio": round(aid / total_wealth, 4),
        "rent_burden": rent_burden,
        "markups": markups,
        "theft_attempts": thefts, "theft_caught": caught,
        "theft_catch_rate": round(caught / thefts, 3) if thefts else None,
        "arrests": world.db.execute(
            "SELECT COUNT(*) FROM reputation WHERE kind='arrest'").fetchone()[0],
        "evictions": world.db.execute(
            "SELECT COUNT(*) FROM events WHERE kind='eviction'").fetchone()[0],
        "disappearance_causes": causes,
        "loans": loans, "loans_outstanding_cents": outstanding,
        "ill_count": sum(1 for k in alive if world.state.get(k).get("illness_id")),
        "unemployed_count": sum(1 for k in alive
                                if world.state.get(k)["job_status"] == "locked_out"),
        "generosity": gen,
    }
