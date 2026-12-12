"""
experiments/runner.py - repeatable experiment conditions (design 14).

Conditions that need no keys:
- autopilot: rule-based baseline agents (world/autopilot.py)
- stub: StubLLM agents through the LangGraph world graph
Groq conditions run through orchestrator.run with the user's own keys
(A12 stays the user's); this runner never touches keys.

Each run: fresh world (or a checkpoint), optional scheduled disaster
injections, N days, then full_metrics + action entropy. Repetitions
vary the seed. Output is JSON (and a one-line-per-run summary), so
conditions compare at the same day with mean/spread computed by the
caller. Only measured results are reported.

Usage:
    python -m experiments.runner --condition autopilot --days 21 --reps 3
    python -m experiments.runner --condition stub --days 7 --inject earthquake@3
    python -m experiments.runner --condition autopilot --checkpoint ckpt.db
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict

from world.autopilot import run_autopilot
from world.events import inject_event
from world.metrics import full_metrics
from world.snapshot import ending_label
from world.world import World


def action_entropy(summaries):
    """Per-agent Shannon entropy of chosen action types + repeat flag."""
    per_agent = defaultdict(Counter)
    for summary in summaries:
        for result in summary.get("results", []):
            per_agent[result["agent"]][result["type"]] += 1
    out = {}
    for agent, counts in per_agent.items():
        total = sum(counts.values())
        entropy = -sum((c / total) * math.log2(c / total)
                       for c in counts.values()) if total else 0.0
        most = counts.most_common(1)[0] if counts else (None, 0)
        out[agent] = {"entropy": round(entropy, 3), "actions": dict(counts),
                      "repeat_flag": bool(total >= 5 and most[1] / total > 0.8)}
    return out


def run_once(condition="autopilot", days=21, seed=1, injections=(),
             checkpoint=None):
    """One run. injections: [(day, type, target|None), ...] applied
    before that day's tick (day is the world day at injection)."""
    if checkpoint:
        from world.checkpoint import load_checkpoint
        world = load_checkpoint(checkpoint, seed=seed)
    else:
        world = World(seed=seed)
    schedule = defaultdict(list)
    for day, kind, target in injections:
        schedule[day].append((kind, target))
    summaries = []
    if condition == "autopilot":
        for _ in range(days):
            for kind, target in schedule.get(world.day, []):
                inject_event(world, kind, target=target)
            summaries.extend(run_autopilot(world, 1))
            if ending_label(world) and "collapsed" in ending_label(world):
                break
    elif condition == "stub":
        from agents.adapter import RealWorldAdapter
        from agents.logging import CallLogger
        from agents.memory import MemoryStore
        from agents.stub_llm import StubLLM
        from orchestrator.world_graph import run_days

        adapter = RealWorldAdapter(world)
        for _ in range(days):
            for kind, target in schedule.get(world.day, []):
                inject_event(world, kind, target=target)
            summaries.extend(run_days(adapter, StubLLM(), 1,
                                      memory=MemoryStore(),
                                      logger=CallLogger()))
            if ending_label(world) and "collapsed" in ending_label(world):
                break
    else:
        raise ValueError(f"unknown condition '{condition}' (autopilot, stub; "
                         f"Groq runs go through orchestrator.run)")
    metrics = full_metrics(world)
    return {
        "condition": condition, "seed": seed, "days_run": len(summaries),
        "final_day": world.day, "ending": ending_label(world),
        "money_ok": world.ledger.money_check().ok,
        "metrics": metrics,
        "action_entropy": action_entropy(summaries),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run Mohalla experiment conditions.")
    parser.add_argument("--condition", choices=["autopilot", "stub"],
                        default="autopilot")
    parser.add_argument("--days", type=int, default=21)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--reps", type=int, default=1)
    parser.add_argument("--checkpoint", default=None)
    parser.add_argument("--inject", action="append", default=[],
                        help="type@day or type:target@day, repeatable")
    parser.add_argument("--out", default=None, help="write JSON results here")
    args = parser.parse_args(argv)
    injections = []
    for spec in args.inject:
        kind_target, _, day = spec.partition("@")
        kind, _, target = kind_target.partition(":")
        injections.append((int(day or 0), kind, target or None))
    results = [run_once(args.condition, args.days, args.seed + i,
                        injections, args.checkpoint)
               for i in range(args.reps)]
    for r in results:
        m = r["metrics"]
        print(f"{r['condition']} seed={r['seed']} days={r['days_run']} "
              f"alive={m['alive_count']} gini={m['gini']} "
              f"aid={m['aid_given_cents']}c thefts={m['theft_attempts']} "
              f"ending={r['ending']} money_ok={r['money_ok']}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2)
        print(f"wrote {args.out}")
    return 0 if all(r["money_ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
