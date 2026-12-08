"""
world/metrics.py - numbers for the charts. Read-only.
"""
import math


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