"""
world/ledger.py - the record of every money movement in Mohalla.
Only the engine writes here. Money is always whole cents.
"""
import sqlite3

from contracts.schemas import ErrorCode, MoneyCheck, ToolResult, failure, success
from world.config import economy as e

SOURCE = "source"   # wages, allowances, pensions come from here
SINK = "sink"       # money leaving the town goes here

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL UNIQUE,
    kind          TEXT    NOT NULL CHECK (kind IN ('agent', 'source', 'sink')),
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transactions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    day           INTEGER NOT NULL,
    from_account  INTEGER NOT NULL REFERENCES accounts(id),
    to_account    INTEGER NOT NULL REFERENCES accounts(id),
    amount_cents  INTEGER NOT NULL CHECK (amount_cents > 0),
    reason        TEXT    NOT NULL
);
"""


class Ledger:
    def __init__(self, db_path=":memory:"):
        # ":memory:" = a temporary database, perfect for tests.
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self._ensure_special_accounts()

    # ---------- setup ----------
    def _ensure_special_accounts(self):
        if self._find(SOURCE) is None:
            self.db.execute(
                "INSERT INTO accounts (name, kind, balance_cents) VALUES (?, 'source', ?)",
                (SOURCE, e.SOURCE_STARTING_CENTS),
            )
        if self._find(SINK) is None:
            self.db.execute(
                "INSERT INTO accounts (name, kind, balance_cents) VALUES (?, 'sink', 0)",
                (SINK,),
            )
        self.db.commit()

    def _find(self, name):
        row = self.db.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()
        return row[0] if row else None

    # ---------- accounts ----------
    def open_account(self, name) -> ToolResult:
        """Open an account for an agent (a shop is just an agent). Starts at zero."""
        if self._find(name) is not None:
            return failure(ErrorCode.INVALID_ARGUMENT, f"account '{name}' already exists")
        cur = self.db.execute(
            "INSERT INTO accounts (name, kind, balance_cents) VALUES (?, 'agent', 0)",
            (name,),
        )
        self.db.commit()
        return success("account opened", account_id=cur.lastrowid)

    def balance(self, name):
        """Balance in cents, or None if the account does not exist."""
        row = self.db.execute(
            "SELECT balance_cents FROM accounts WHERE name = ?", (name,)
        ).fetchone()
        return row[0] if row else None

    def total_cents(self):
        """Sum of ALL accounts, including source and sink. This must never change."""
        return self.db.execute("SELECT SUM(balance_cents) FROM accounts").fetchone()[0]

    # ---------- moving money ----------
    def transfer(self, from_name, to_name, amount_cents, day, reason) -> ToolResult:
        """Move money from one account to another. Fully works, or changes nothing."""
        # Check 1: whole cents, above zero. (bool is excluded: True would count as 1.)
        if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
            return failure(ErrorCode.INVALID_AMOUNT, "amount must be a whole number of cents above zero")

        # Check 2: both accounts exist
        src = self.db.execute(
            "SELECT id, balance_cents FROM accounts WHERE name = ?", (from_name,)
        ).fetchone()
        dst = self.db.execute(
            "SELECT id, balance_cents FROM accounts WHERE name = ?", (to_name,)
        ).fetchone()
        if src is None or dst is None:
            return failure(ErrorCode.UNKNOWN_AGENT, "one of the accounts does not exist")

        # Check 3: not to yourself
        if src[0] == dst[0]:
            return failure(ErrorCode.INVALID_ARGUMENT, "cannot pay the same account")

        # Check 4: enough money
        if src[1] < amount_cents:
            return failure(
                ErrorCode.INSUFFICIENT_FUNDS,
                f"only {src[1]} cents available, {amount_cents} needed",
            )

        # All three steps together. "with self.db" commits if all work, rolls back if any fails.
        with self.db:
            self.db.execute(
                "UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ?",
                (amount_cents, src[0]),
            )
            self.db.execute(
                "UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?",
                (amount_cents, dst[0]),
            )
            cur = self.db.execute(
                "INSERT INTO transactions (day, from_account, to_account, amount_cents, reason) "
                "VALUES (?, ?, ?, ?, ?)",
                (day, src[0], dst[0], amount_cents, reason),
            )

        return success(
            "transfer done",
            transaction_id=cur.lastrowid,
            from_balance_cents=src[1] - amount_cents,
            to_balance_cents=dst[1] + amount_cents,
        )

        # ---------- checking ----------
    def audit(self):
        """Rebuild every balance from the transaction lines and compare with the stored balance.
        Returns the names of accounts that do NOT agree. An empty list means all is well."""
        rows = self.db.execute(
            """
            SELECT a.name, a.kind, a.balance_cents,
                   COALESCE((SELECT SUM(amount_cents) FROM transactions WHERE to_account = a.id), 0),
                   COALESCE((SELECT SUM(amount_cents) FROM transactions WHERE from_account = a.id), 0)
            FROM accounts a
            """
        ).fetchall()
        problems = []
        for name, kind, balance, received, paid in rows:
            start = e.SOURCE_STARTING_CENTS if kind == "source" else 0
            if start + received - paid != balance:
                problems.append(name)
        return problems

    def money_check(self):
        """The daily alarm. Returns a MoneyCheck for the dashboard.
        ok is False if total money changed, or if any balance disagrees with the notebook."""
        total = self.total_cents()
        ok = (total == e.SOURCE_STARTING_CENTS) and (self.audit() == [])
        return MoneyCheck(
            total_cents=total,
            source_cents=self.balance(SOURCE),
            sink_cents=self.balance(SINK),
            ok=ok,
        )