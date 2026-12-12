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

    def money_received(self, agent, after_day, through_day):
        """Total cents of MONEY gifts given to this agent on days
        after_day+1 up to and including through_day.
        after_day itself is not counted: a request posted that day
        could not be seen yet, so a gift that day is not an answer to it."""
        rows = self.db.execute(
            "SELECT data FROM events WHERE kind = 'aid' AND day > ? AND day <= ?",
            (after_day, through_day),
        ).fetchall()
        total = 0
        for (raw,) in rows:
            d = json.loads(raw)
            if d.get("receiver") == agent and d.get("form") == "money":
                total += d["amount_cents"]
        return total