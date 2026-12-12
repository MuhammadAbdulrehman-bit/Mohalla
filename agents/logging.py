"""agents/logging.py — A9: logging of every call, as JSONL.

One line per call: day, agent, kind (llm_call / tool_call / action / commit),
tool, arguments, result (ok / error_code), tokens, seconds, key used.

Rules:
- Key identity is logged as the AGENT name ("AGENT 3") only. A key VALUE is never
  logged, never written to a file, and never printed.
- Log files live under logs/ (gitignored except .gitkeep) and are never
  committed. Tests pass their own tmp path.
- Logging never raises: if the log file cannot be written, the call still
  happened — the error is swallowed, not the simulation.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_LOG_PATH = Path("logs") / "agent_calls.jsonl"


class CallLogger:
    """Append-only JSONL logger for agent calls.

    Thread-safe: agents run in parallel and share one logger, so every
    line is built as one whole string first and written in a single
    write() under a lock. Without this, two threads' writes interleave
    and the file gets broken lines (seen in tests as a line ending
    "ll}"). All entry points (log/llm_call/tool_call/action) funnel
    through log(), so the lock there covers every write.
    """

    def __init__(self, path: str | Path = DEFAULT_LOG_PATH):
        self.path = Path(path)
        self._lock = threading.Lock()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    def log(self, entry: dict[str, Any]) -> None:
        record = {"timestamp": time.time(), **entry}
        line = json.dumps(record, default=str) + "\n"
        try:
            with self._lock:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line)
        except OSError:
            pass  # logging must never break a run

    def llm_call(self, *, day: int, agent: str, seconds: float, tokens: int = 0,
                 key_id: str | None = None, model: str | None = None,
                 ok: bool = True, error: str | None = None) -> None:
        self.log({
            "kind": "llm_call", "day": day, "agent": agent,
            "tool": None, "arguments": {}, "result": {"ok": ok, "error": error},
            "tokens": tokens, "seconds": round(seconds, 3),
            "key_used": key_id, "model": model,
        })

    def tool_call(self, *, day: int, agent: str, tool: str, arguments: dict,
                  ok: bool, error_code: str | None = None, seconds: float = 0.0,
                  message: str = "") -> None:
        self.log({
            "kind": "tool_call", "day": day, "agent": agent,
            "tool": tool, "arguments": arguments,
            "result": {"ok": ok, "error_code": error_code, "message": message},
            "tokens": 0, "seconds": round(seconds, 3), "key_used": None,
        })

    def action(self, *, day: int, agent: str, action: dict, ok: bool | None = None,
               error_code: str | None = None, message: str = "",
               hunger: int | None = None, cash_cents: int | None = None,
               food_owned: dict | None = None,
               decision_source: str | None = None,
               decision_source_reason: str | None = None,
               max_give_cents: int | None = None) -> None:
        """One action line, written AFTER the engine runs the action.

        ok is True/False from the engine result — never None in a finished
        line. Callers must not log an action before the engine runs it:
        orchestrator/world_graph.py engine_resolve is the only place that
        logs kind="action", joining each engine result with the original
        action dict (Bug 3 fix).

        hunger (food_days_left, 0-9), cash_cents and food_owned
        ({food_item: packs}) are the agent's state AFTER the engine ran
        the action, so a buy shows the pack owned and an eat shows the
        pack gone and hunger raised. None means the state could not be
        read (e.g. the agent died); logging must never break a run.
        decision_source is "llm" or "default" (skip-turn and every
        default fallback); decision_source_reason says which default
        path, or None for an LLM decision.
        max_give_cents is the giving limit that applied to this agent
        that morning (pre-action state), set on give lines only and
        None on every other action line, so a give can be read against
        the limit it was chosen under.
        """
        food_owned = dict(food_owned) if food_owned else {}
        self.log({
            "kind": "action", "day": day, "agent": agent,
            "tool": action.get("type"), "arguments": action,
            "result": {"ok": ok, "error_code": error_code, "message": message},
            "hunger": hunger, "cash_cents": cash_cents,
            "food_owned": food_owned,
            "food_owned_total": sum(food_owned.values()),
            "decision_source": decision_source,
            "decision_source_reason": decision_source_reason,
            "max_give_cents": max_give_cents,
            "tokens": 0, "seconds": 0.0, "key_used": None,
        })
