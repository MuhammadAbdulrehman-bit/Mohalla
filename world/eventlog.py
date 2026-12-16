"""
world/eventlog.py - the day log: one line for every notable thing that happens.
"""
import json

EVENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    day   INTEGER NOT NULL,
    kind  TEXT NOT NULL,
    agent TEXT,
    text  TEXT NOT NULL,
    data  TEXT NOT NULL DEFAULT '{}'
);
"""


class EventLog:
    def __init__(self, db):
        self.db = db                      # the same database the ledger uses
        self.db.executescript(EVENT_SCHEMA)

    def add(self, day, kind, agent, text, **data):
        """Write one line in the log. Extra details go in data."""
        with self.db:
            cur = self.db.execute(
                "INSERT INTO events (day, kind, agent, text, data) VALUES (?, ?, ?, ?, ?)",
                (day, kind, agent, text, json.dumps(data)),
            )
        return cur.lastrowid

    def all(self):
        """Every event so far, oldest first."""
        rows = self.db.execute(
            "SELECT id, day, kind, agent, text, data FROM events ORDER BY id"
        ).fetchall()
        return [
            {"id": r[0], "day": r[1], "kind": r[2], "agent": r[3],
             "text": r[4], "data": json.loads(r[5])}
            for r in rows
        ]

    def for_day(self, day):
        """All events of one day, in the order they happened."""
        rows = self.db.execute(
            "SELECT id, day, kind, agent, text, data FROM events WHERE day = ? ORDER BY id",
            (day,),
        ).fetchall()
        return [
            {"id": r[0], "day": r[1], "kind": r[2], "agent": r[3],
             "text": r[4], "data": json.loads(r[5])}
            for r in rows
        ]