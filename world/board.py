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

    def close_covered(self, day, log):
        """Close money requests that have received at least what they asked.

        Called each morning. Only gifts from the day AFTER posting up to
        yesterday count (nobody could see the request on its posting day,
        and today's gifts have not happened yet). Gifts are never blocked
        or trimmed: if more arrived than asked, the extra is only recorded.
        Returns the closed request ids."""
        closed = []
        for r in self.open_requests():
            if r["kind"] != "money" or r["amount_cents"] <= 0:
                continue
            received = log.money_received(r["from_agent"], r["day_posted"], day - 1)
            if received >= r["amount_cents"]:
                self.close(r["request_id"])
                log.add(
                    day, "request_covered", None,
                    f"request {r['request_id']} was covered",
                    request_id=r["request_id"], requester=r["from_agent"],
                    asked_cents=r["amount_cents"], received_cents=received,
                    oversupply_cents=received - r["amount_cents"],
                )
                closed.append(r["request_id"])
        return closed