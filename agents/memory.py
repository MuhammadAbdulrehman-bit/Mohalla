"""agents/memory.py — per-agent long-term memory (v0, in-memory).

The design calls for a LangGraph Store in v1 (A14). In v0, memory is a
small in-memory store with keyword recall: enough for the agent graph's
reflect step and the recall tool, with no database and no extra cost.
Persistence (if wanted) is a JSONL dump through agents/logging.py, not a
second database — only the engine writes to SQLite.
"""
from __future__ import annotations

import re


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


class MemoryStore:
    """One store for all agents; memories are namespaced per agent."""

    def __init__(self):
        self._notes: dict[str, list[dict]] = {}

    def add(self, role_key: str, text: str, day: int) -> dict:
        """Store one short memory. Returns the stored record."""
        note = {"day": day, "text": text}
        self._notes.setdefault(role_key, []).append(note)
        return note

    def recent(self, role_key: str, limit: int = 5) -> list[dict]:
        """Most recent memories, newest first."""
        return list(reversed(self._notes.get(role_key, [])))[:limit]

    def recall(self, role_key: str, query: str, limit: int = 3) -> list[dict]:
        """Keyword recall: memories sharing the most words with the query."""
        query_words = _words(query)
        if not query_words:
            return self.recent(role_key, limit)
        scored = []
        for note in self._notes.get(role_key, []):
            overlap = len(query_words & _words(note["text"]))
            if overlap:
                scored.append((overlap, note["day"], note))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [note for _, _, note in scored[:limit]]

    def count(self, role_key: str) -> int:
        return len(self._notes.get(role_key, []))
