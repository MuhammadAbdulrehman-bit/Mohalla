"""orchestrator/run.py — run Mohalla days with stub or Groq agents.

Modes:
- stub (default): real engine v0 + StubLLM. No keys, no network. This is
  the A11 verification run: 20 agents, 3 days, valid actions only.
- fake: fake world + StubLLM. No engine at all; for agent-code tests.
- groq: real engine v0 + GroqLLM via the key pool. THIS IS A12 — the user
  runs it himself with his own keys. Needs .env with GROQ_API_KEY_1..4
  (copy .env.example to .env first). Never commit .env.

Usage:
    python -m orchestrator.run --days 3 --seed 1 --mode stub
    python -m orchestrator.run --days 3 --seed 1 --mode groq --log logs/agent_calls.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys

from agents.fake_world import FakeWorld
from agents.logging import CallLogger
from agents.memory import MemoryStore
from agents.stub_llm import StubLLM
from orchestrator.llm import GroqLLM, KeyPool, NoKeysConfigured
from orchestrator.world_graph import run_days


def build_adapter_and_llm(mode: str, seed: int, logger: CallLogger):
    """Return (adapter, llm) for a mode. Raises NoKeysConfigured in groq mode."""
    if mode == "fake":
        return FakeWorld(seed=seed), StubLLM()
    if mode == "stub":
        from agents.adapter import RealWorldAdapter
        from world.world import World

        return RealWorldAdapter(World(seed=seed)), StubLLM()
    if mode == "groq":
        from agents.adapter import RealWorldAdapter
        from world.world import World

        pool = KeyPool.from_env()
        if not pool:
            raise NoKeysConfigured(
                "No Groq keys configured. Copy .env.example to .env and set "
                "GROQ_API_KEY_1 (up to GROQ_API_KEY_4), then re-run."
            )
        return RealWorldAdapter(World(seed=seed)), GroqLLM(pool, logger=logger)
    raise ValueError(f"unknown mode '{mode}' (stub, fake, groq)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Mohalla agent days.")
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--mode", choices=["stub", "fake", "groq"], default="stub")
    parser.add_argument("--log", default="logs/agent_calls.jsonl")
    args = parser.parse_args(argv)

    logger = CallLogger(args.log)
    memory = MemoryStore()
    try:
        adapter, llm = build_adapter_and_llm(args.mode, args.seed, logger)
    except NoKeysConfigured as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    summaries = run_days(adapter, llm, args.days, memory=memory, logger=logger)
    for summary in summaries:
        failed = [r for r in summary["results"] if not r["ok"]]
        print(
            f"day {summary['day']}: alive={summary['alive']} "
            f"actions={len(summary['results'])} failed={len(failed)} "
            f"money_ok={summary['money_ok']}"
        )
        for result in failed:
            print(f"  FAILED {result['agent']} {result['type']}: "
                  f"{result['error_code']} — {result['message']}")
    print(json.dumps(
        {"mode": args.mode, "days": args.days, "seed": args.seed,
         "money_ok_all_days": all(s["money_ok"] for s in summaries)},
        indent=2,
    ))
    return 0 if all(s["money_ok"] for s in summaries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
