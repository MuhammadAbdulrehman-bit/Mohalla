"""
experiments/stats.py - distribution-shape statistics for the
probability/statistics presentation: how wealth inequality emerges.

Runs the no-key conditions (autopilot = rule-based baseline, stub =
StubLLM through the agent graph) repeatedly for N days (default 45),
NO disasters injected, and appends one CSV row per run per day
(day 0 included) with the wealth distribution's shape:

    skewness, excess kurtosis, Gini, mean/median/std/min/max wealth,
    top wealth share, alive count, aid given, ill/unemployed counts.

Rows are flushed to the CSV as each day finishes, so the script can
run in the background and be stopped safely; finished days are kept.
A second CSV (<out stem>_summary.csv) holds mean +/- std across runs
per condition per day - the "average result" for charts.

The dashboard writes the same row shape to logs/stats_dashboard.csv
on every Next day click (api/main.py), so a live Groq run is directly
comparable with these baselines.

Each run also appends every agent's final wealth by role to
final_wealth_by_role.csv (next to --out).

Economy overrides for one invocation, without editing economy.py
(applied in memory, restored afterwards); --label names the
condition in every CSV row:
    --give-fraction 1.0 --label more_giving
    --rent-multiplier 0.5 --label half_rent
    --equal-wages --label equal_wages
    --wage-multiplier 2 --label double_wages

Usage (from repo root):
    python -m experiments.stats --days 45 --reps 30
    python -m experiments.stats --days 45 --reps 30 --conditions autopilot
    python -m experiments.stats --days 45 --reps 10 --out logs/my.csv

Background on Windows PowerShell:
    Start-Process python -ArgumentList "-m","experiments.stats","--days","45","--reps","30" -NoNewWindow
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import statistics
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

from world.autopilot import run_autopilot
from world.metrics import full_metrics
from world.snapshot import ending_label
from world.world import World

FIELDS = [
    "run_id", "condition", "seed", "day", "alive", "gini", "skewness",
    "excess_kurtosis", "mean_wealth_cents", "median_wealth_cents",
    "std_wealth_cents", "min_wealth_cents", "max_wealth_cents",
    "top_wealth_share", "aid_given_cents", "ill_count",
    "unemployed_count", "evictions", "theft_attempts", "ending",
]

FINAL_WEALTH_FIELDS = ["run_id", "condition", "seed", "day", "role",
                       "status", "wealth_cents"]

SUMMARY_FIELDS = ["condition", "day", "runs"] + [
    f"{m}_{s}" for m in ("gini", "skewness", "excess_kurtosis", "alive",
                          "top_wealth_share", "aid_given_cents")
    for s in ("mean", "std")]


def skewness(values):
    """Population skewness: >0 means a long right tail (a few rich)."""
    if len(values) < 2:
        return 0.0
    mean = statistics.mean(values)
    sd = statistics.pstdev(values)
    if sd == 0:
        return 0.0
    return sum(((v - mean) / sd) ** 3 for v in values) / len(values)


def excess_kurtosis(values):
    """Excess kurtosis: >0 means heavier tails than a normal curve."""
    if len(values) < 2:
        return 0.0
    mean = statistics.mean(values)
    sd = statistics.pstdev(values)
    if sd == 0:
        return 0.0
    return sum(((v - mean) / sd) ** 4 for v in values) / len(values) - 3


def day_row(world, condition, run_id, seed, final_day=None):
    """One CSV row describing the town's wealth distribution today."""
    fm = full_metrics(world)
    wealth = list(fm["wealth_cents"].values())
    return {
        "run_id": run_id, "condition": condition, "seed": seed,
        "day": world.day, "alive": fm["alive_count"],
        "gini": round(fm["gini"], 4),
        "skewness": round(skewness(wealth), 4),
        "excess_kurtosis": round(excess_kurtosis(wealth), 4),
        "mean_wealth_cents": round(statistics.mean(wealth), 1),
        "median_wealth_cents": statistics.median(wealth),
        "std_wealth_cents": round(statistics.pstdev(wealth), 1),
        "min_wealth_cents": min(wealth), "max_wealth_cents": max(wealth),
        "top_wealth_share": fm["top_wealth_share"],
        "aid_given_cents": fm["aid_given_cents"],
        "ill_count": fm["ill_count"],
        "unemployed_count": fm["unemployed_count"],
        "evictions": fm["evictions"],
        "theft_attempts": fm["theft_attempts"],
        # Only collapse (or reaching the planned final day) is an
        # ending here; the default day-21 "survived" label would
        # otherwise mark every row from day 21 on.
        "ending": (ending_label(world) or "")
        if ("collapsed" in (ending_label(world) or "")
            or (final_day is not None and world.day >= final_day)) else "",
    }


def append_row(path, row):
    """Append one row, writing the header first if the file is new."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            writer.writeheader()
        writer.writerow(row)
        fh.flush()
        os.fsync(fh.fileno())


def append_rows(path, rows, fields):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        if new:
            writer.writeheader()
        writer.writerows(rows)
        fh.flush()
        os.fsync(fh.fileno())


def final_wealth_rows(world, condition, run_id, seed):
    """Every agent's final cash by role (dead/left agents included)."""
    from world.config import economy as e
    rows = []
    for role in e.ROLES:
        agent = world.state.get(role["key"])
        rows.append({
            "run_id": run_id, "condition": condition, "seed": seed,
            "day": world.day, "role": role["key"],
            "status": agent["status"] if agent else "unknown",
            "wealth_cents": world.ledger.balance(role["key"]) or 0,
        })
    return rows


@contextmanager
def economy_overrides(give_fraction=None, wage_multiplier=1.0,
                      rent_multiplier=1.0, equal_wages=False):
    """Override economy numbers in memory for one run; restore after.
    economy.py and engine logic are untouched. Wages: monthly_wage of
    paid roles scaled (or equalised to their mean with equal_wages);
    rent: apartment + shop weekly rent scaled (seeded into properties
    when the world is created, so apply before World()); giving:
    agents.tools.GIVE_FRACTION_OF_SAFE."""
    from agents import tools as agent_tools
    from world.config import economy as e
    saved_wages = {r["key"]: r["monthly_wage"] for r in e.ROLES}
    saved = (e.APARTMENT_WEEKLY_RENT, e.SHOP_WEEKLY_RENT,
             agent_tools.GIVE_FRACTION_OF_SAFE)
    try:
        paid = [r for r in e.ROLES if r["monthly_wage"] > 0]
        if equal_wages and paid:
            mean_wage = round(statistics.mean(
                r["monthly_wage"] for r in paid))
            for role in paid:
                role["monthly_wage"] = mean_wage
        if wage_multiplier != 1.0:
            for role in paid:
                role["monthly_wage"] = round(
                    role["monthly_wage"] * wage_multiplier)
        e.APARTMENT_WEEKLY_RENT = round(
            e.APARTMENT_WEEKLY_RENT * rent_multiplier)
        e.SHOP_WEEKLY_RENT = round(e.SHOP_WEEKLY_RENT * rent_multiplier)
        if give_fraction is not None:
            agent_tools.GIVE_FRACTION_OF_SAFE = give_fraction
        yield
    finally:
        for role in e.ROLES:
            role["monthly_wage"] = saved_wages[role["key"]]
        (e.APARTMENT_WEEKLY_RENT, e.SHOP_WEEKLY_RENT,
         agent_tools.GIVE_FRACTION_OF_SAFE) = saved


def _collapsed(world):
    label = ending_label(world) or ""
    return "collapsed" in label


def run_one(condition, days, seed, out, run_id=None, label=None,
            give_fraction=None, wage_multiplier=1.0,
            rent_multiplier=1.0, equal_wages=False,
            final_wealth_out=None):
    """One full run, recording day 0..days (stops early on collapse).
    No disasters are ever injected. `label` names the condition in
    the CSVs (default: the condition itself). Returns rows written."""
    label = label or condition
    run_id = run_id or f"{label}-seed{seed}"
    with economy_overrides(give_fraction, wage_multiplier,
                           rent_multiplier, equal_wages):
        return _run_one(condition, label, days, seed, out, run_id,
                        final_wealth_out)


def _run_one(condition, label, days, seed, out, run_id,
             final_wealth_out=None):
    world = World(seed=seed)
    rows = [day_row(world, label, run_id, seed, days)]
    append_row(out, rows[-1])

    if condition == "autopilot":
        step = lambda: run_autopilot(world, 1)  # noqa: E731
    elif condition == "stub":
        from agents.adapter import RealWorldAdapter
        from agents.logging import CallLogger
        from agents.memory import MemoryStore
        from agents.stub_llm import StubLLM
        from orchestrator.world_graph import run_days

        adapter, memory = RealWorldAdapter(world), MemoryStore()
        logger = CallLogger("logs/agent_calls.jsonl")
        step = lambda: run_days(adapter, StubLLM(), 1,  # noqa: E731
                                memory=memory, logger=logger)
    else:
        raise ValueError(f"unknown condition {condition!r} "
                         "(autopilot or stub; Groq runs via dashboard)")

    for _ in range(days):
        if _collapsed(world):
            break
        step()
        rows.append(day_row(world, label, run_id, seed, days))
        append_row(out, rows[-1])
    final_path = final_wealth_out or (
        Path(out).parent / "final_wealth_by_role.csv")
    append_rows(final_path,
                final_wealth_rows(world, label, run_id, seed),
                FINAL_WEALTH_FIELDS)
    return rows


def write_summary(rows, path):
    """Mean +/- std across runs, per condition per day."""
    groups = defaultdict(list)
    for row in rows:
        groups[(row["condition"], row["day"])].append(row)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for (condition, day), group in sorted(groups.items()):
            out = {"condition": condition, "day": day, "runs": len(group)}
            for metric in ("gini", "skewness", "excess_kurtosis", "alive",
                           "top_wealth_share", "aid_given_cents"):
                values = [float(r[metric]) for r in group]
                out[f"{metric}_mean"] = round(statistics.mean(values), 4)
                out[f"{metric}_std"] = round(
                    statistics.pstdev(values) if len(values) > 1 else 0.0, 4)
            writer.writerow(out)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--days", type=int, default=45)
    parser.add_argument("--reps", type=int, default=30,
                        help="runs per condition (seeds seed-start..)")
    parser.add_argument("--seed-start", type=int, default=1)
    parser.add_argument("--conditions", nargs="+",
                        default=["autopilot", "stub"],
                        choices=["autopilot", "stub"])
    parser.add_argument("--out", default="logs/stats_runs.csv")
    parser.add_argument("--label", default=None,
                        help="condition name written to the CSVs "
                             "(e.g. more_giving, half_rent, equal_wages)")
    parser.add_argument("--give-fraction", type=float, default=None,
                        help="override GIVE_FRACTION_OF_SAFE (default 0.5)")
    parser.add_argument("--wage-multiplier", type=float, default=1.0)
    parser.add_argument("--rent-multiplier", type=float, default=1.0)
    parser.add_argument("--equal-wages", action="store_true",
                        help="set every paid role's wage to the mean wage")
    args = parser.parse_args(argv)

    all_rows = []
    for condition in args.conditions:
        for rep in range(args.reps):
            seed = args.seed_start + rep
            rows = run_one(condition, args.days, seed, args.out,
                           label=args.label,
                           give_fraction=args.give_fraction,
                           wage_multiplier=args.wage_multiplier,
                           rent_multiplier=args.rent_multiplier,
                           equal_wages=args.equal_wages)
            all_rows.extend(rows)
            last = rows[-1]
            print(f"{args.label or condition} seed {seed}: day {last['day']} "
                  f"alive {last['alive']} gini {last['gini']} "
                  f"skew {last['skewness']} kurt {last['excess_kurtosis']}"
                  f"{' [' + last['ending'] + ']' if last['ending'] else ''}",
                  flush=True)
    summary = Path(args.out).with_name(
        Path(args.out).stem + "_summary.csv")
    write_summary(all_rows, summary)
    print(f"Wrote {len(all_rows)} rows to {args.out} and averages to "
          f"{summary}")


if __name__ == "__main__":
    main()
