"""orchestrator/run.py — run Mohalla days with stub or Groq agents.

Modes:
- stub (default): real engine v0 + StubLLM. No keys, no network. This is
  the A11 verification run: 20 agents, 3 days, valid actions only.
- fake: fake world + StubLLM. No engine at all; for agent-code tests.
- groq: real engine v0 + GroqLLM via the key pool. THIS IS A12 — the user
  runs it himself with his own keys. Needs .env with keys named
  AGENT_1..AGENT_20, 5 per account (see .env.example; explicit
  GROQ_ACCOUNT_1_KEYS lines or the legacy GROQ_API_KEY_1..4 format also
  work). Never commit .env.

Usage:
    python -m orchestrator.run --days 3 --seed 1 --mode stub
    python -m orchestrator.run --days 3 --seed 1 --mode groq --log logs/agent_calls.jsonl
    python -m orchestrator.run --days 3 --seed 1 --mode groq --reasoning-effort medium

Exit codes: 0 ok, 1 money check failed, 2 no Groq keys configured,
3 every Groq account exhausted its daily token budget (run stopped,
no agents were skipped or defaulted), 4 Groq authentication failed,
5 a Groq call timed out.

After every Groq run the usage summary is printed: total tokens, number
of 429s, and a per-account breakdown — including when the run stops on
daily-budget exhaustion.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from dotenv import find_dotenv, load_dotenv

from agents.fake_world import FakeWorld
from agents.logging import CallLogger
from agents.memory import MemoryStore
from agents.stub_llm import StubLLM
from orchestrator.llm import (
    REASONING_EFFORTS,
    DailyBudgetExhausted,
    GroqLLM,
    KeyPool,
    NoKeysConfigured,
    _is_auth_error,
)
from orchestrator.world_graph import run_days


def _load_env() -> None:
    """Load .env from the working directory upwards if present (never overrides shell vars)."""
    env_file = find_dotenv(usecwd=True)
    if env_file:
        load_dotenv(env_file)


def resolve_reasoning_effort(cli_value: str | None) -> str:
    """CLI wins, then GROQ_REASONING_EFFORT, then "low". Validated."""
    value = cli_value or os.environ.get("GROQ_REASONING_EFFORT", "") or "low"
    value = str(value).lower()
    if value not in REASONING_EFFORTS:
        raise ValueError(
            f"reasoning_effort must be one of {REASONING_EFFORTS}, got {value!r}")
    return value


def build_adapter_and_llm(mode: str, seed: int, logger: CallLogger,
                          reasoning_effort: str | None = None):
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

        _load_env()
        pool = KeyPool.from_env()
        if not pool:
            raise NoKeysConfigured(
                "No Groq keys configured. Copy .env.example to .env and set "
                "AGENT_1..AGENT_20 (5 per account), or GROQ_ACCOUNT_1_KEYS "
                "(up to GROQ_ACCOUNT_4_KEYS), or the legacy GROQ_API_KEY_1..4, "
                "then re-run."
            )
        return RealWorldAdapter(World(seed=seed)), GroqLLM(
            pool, reasoning_effort=reasoning_effort, logger=logger)
    raise ValueError(f"unknown mode '{mode}' (stub, fake, groq)")


def print_usage_summary(pool) -> None:
    """Total tokens, 429 count, and a per-account breakdown (see
    KeyPool.stats()). Prints a note instead when there is no Groq pool."""
    if pool is None or not hasattr(pool, "stats"):
        print("Groq usage: not a Groq run (no key pool).")
        return
    stats = pool.stats()
    print(f"Groq usage: total_tokens={stats['total_tokens']} "
          f"rate_limit_hits (429s)={stats['rate_limit_hits']}")
    for acct in stats["accounts"]:
        print(
            f"  {acct['account_id']}: keys={len(acct['key_ids'])} "
            f"tokens_today={acct['tokens_today']} "
            f"tokens_last_60s={acct['tokens_last_60s']} "
            f"429s={acct['rate_limit_hits']} "
            f"daily_budget={acct['daily_budget']} "
            f"pacing_cap={acct['pacing_cap']}/60s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Mohalla agent days.")
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--mode", choices=["stub", "fake", "groq"], default="stub")
    parser.add_argument("--log", default="logs/agent_calls.jsonl")
    parser.add_argument("--reasoning-effort", choices=list(REASONING_EFFORTS),
                        default=None,
                        help="Groq reasoning effort: low (default) or medium. "
                             "Also settable via GROQ_REASONING_EFFORT; the CLI wins.")
    args = parser.parse_args(argv)
    if args.mode == "groq":
        _load_env()

    try:
        reasoning_effort = resolve_reasoning_effort(args.reasoning_effort)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    logger = CallLogger(args.log)
    memory = MemoryStore()
    try:
        adapter, llm = build_adapter_and_llm(
            args.mode, args.seed, logger, reasoning_effort=reasoning_effort)
    except NoKeysConfigured as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    pool = getattr(llm, "pool", None)
    try:
        summaries = run_days(adapter, llm, args.days, memory=memory, logger=logger)
    except DailyBudgetExhausted as exc:
        # Every account hit its daily budget: stop, do not skip/default
        # any agent. The message and the usage summary are the whole point.
        print(f"STOPPED: {exc}", file=sys.stderr)
        print_usage_summary(pool)
        return 3
    except TimeoutError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print_usage_summary(pool)
        return 5
    except BaseException as exc:  # noqa: BLE001 - auth must fail fast, clearly
        if _is_auth_error(exc):
            print(f"ERROR: Groq authentication failed ({exc}). Check the keys "
                  f"in .env — no key value is printed here.", file=sys.stderr)
            print_usage_summary(pool)
            return 4
        raise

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
    print_usage_summary(pool)
    return 0 if all(s["money_ok"] for s in summaries) else 1


if __name__ == "__main__":
    raise SystemExit(main())
