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
import time
from pathlib import Path
from typing import Any

DEFAULT_LOG_PATH = Path("logs") / "agent_calls.jsonl"


class CallLogger:
    """Append-only JSONL logger for agent calls."""

    def __init__(self, path: str | Path = DEFAULT_LOG_PATH):
        self.path = Path(path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    def log(self, entry: dict[str, Any]) -> None:
        record = {"timestamp": time.time(), **entry}
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, default=str) + "\n")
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
               error_code: str | None = None, message: str = "") -> None:
        """One action line, written AFTER the engine runs the action.

        ok is True/False from the engine result — never None in a finished
        line. Callers must not log an action before the engine runs it:
        orchestrator/world_graph.py engine_resolve is the only place that
        logs kind="action", joining each engine result with the original
        action dict (Bug 3 fix).
        """
        self.log({
            "kind": "action", "day": day, "agent": agent,
            "tool": action.get("type"), "arguments": action,
            "result": {"ok": ok, "error_code": error_code, "message": message},
            "tokens": 0, "seconds": 0.0, "key_used": None,
        })
