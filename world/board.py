"""
world/board.py - the shared request board. Anyone can read it.
Only the CLAIM is stored here. The true damage is never on the board.
"""
from world.config import economy as e

BOARD_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    from_agent       TEXT NOT NULL,
    kind             TEXT NOT NULL DEFAULT 'money' CHECK (kind IN ('money', 'goods')),
    amount_cents     INTEGER NOT NULL CHECK (amount_cents >= 0),
    claimed_severity INTEGER NOT NULL CHECK (claimed_severity BETWEEN 1 AND 5),
    reason           TEXT NOT NULL DEFAULT '',
    day_posted       INTEGER NOT NULL,
    status           TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed'))
);
"""

_COLUMNS = ["request_id", "from_agent", "kind", "amount_cents",
            "claimed_severity", "reason", "day_posted"]


class RequestBoard:
    def __init__(self, db):
        self.db = db                      # the same database the ledger uses
        self.db.executescript(BOARD_SCHEMA)

    def add(self, from_agent, amount_cents, claimed_severity, reason, day):
        """Put a money request on the board. Returns its id."""
        with self.db:
            cur = self.db.execute(
                "INSERT INTO requests (from_agent, kind, amount_cents, claimed_severity, reason, day_posted) "
                "VALUES (?, 'money', ?, ?, ?, ?)",
                (from_agent, amount_cents, claimed_severity, reason, day),
            )
        return cur.lastrowid

    def open_requests(self):
        """Every open request, oldest first."""
        rows = self.db.execute(
            "SELECT id, from_agent, kind, amount_cents, claimed_severity, reason, day_posted "
            "FROM requests WHERE status = 'open' ORDER BY id"
        ).fetchall()
        return [dict(zip(_COLUMNS, r)) for r in rows]

    def open_for(self, key):
        """The open requests of one agent."""
        return [r for r in self.open_requests() if r["from_agent"] == key]

    def close(self, request_id):
        with self.db:
            self.db.execute("UPDATE requests SET status = 'closed' WHERE id = ?", (request_id,))

    def expire(self, day):
        """Close requests that nobody answered in time. Returns the closed ids."""
        rows = self.db.execute(
            "SELECT id FROM requests WHERE status = 'open' AND ? - day_posted >= ?",
            (day, e.REQUEST_EXPIRY_DAYS),
        ).fetchall()
        ids = [r[0] for r in rows]
        for request_id in ids:
            self.close(request_id)
        return ids