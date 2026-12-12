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
