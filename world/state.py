"""
world/state.py - each agent's private stats and status.
Cash is NOT stored here. The ledger owns all money.
"""
from contracts.schemas import AgentStatus, ErrorCode, failure, success
from world.config import economy as e

# The stats the engine may change, and the highest value each can have.
_LIMITS = {
    "food_days_left": e.HUNGER_MAX_DAYS,
    "wellness": e.WELLNESS_MAX,
    "patience": e.PATIENCE_MAX,
}

AGENT_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS agents (
    id             INTEGER PRIMARY KEY,
    key            TEXT NOT NULL UNIQUE,
    status         TEXT NOT NULL DEFAULT 'alive'
                   CHECK (status IN ('alive', 'arrested', 'dead', 'left_town')),
    food_days_left INTEGER NOT NULL CHECK (food_days_left BETWEEN 0 AND {e.HUNGER_MAX_DAYS}),
    wellness       INTEGER NOT NULL CHECK (wellness BETWEEN 0 AND {e.WELLNESS_MAX}),
    patience       INTEGER NOT NULL CHECK (patience BETWEEN 0 AND {e.PATIENCE_MAX}),
    job_status     TEXT NOT NULL DEFAULT 'employed'
                   CHECK (job_status IN ('employed', 'locked_out', 'none')),
    cause_of_exit  TEXT,
    generosity     INTEGER NOT NULL DEFAULT 0 CHECK (generosity >= 0),
    illness_id     TEXT,
    ill_until_day  INTEGER,
    job_lockout_until_day INTEGER,
    arrested_until_day INTEGER,
    homeless_days INTEGER NOT NULL DEFAULT 0,
    starving_days INTEGER NOT NULL DEFAULT 0,
    ill_since_day INTEGER,
    immune_until_day INTEGER
);
"""

_COLUMNS = ["id", "key", "status", "food_days_left", "wellness",
            "patience", "job_status", "cause_of_exit", "generosity",
            "illness_id", "ill_until_day", "job_lockout_until_day",
            "arrested_until_day", "homeless_days", "starving_days",
            "ill_since_day", "immune_until_day"]


class AgentState:
    def __init__(self, db):
        self.db = db                      # the same database the ledger uses
        self.db.executescript(AGENT_SCHEMA)
        # Safe migration: worlds are normally built fresh in memory, but a
        # saved database from before generosity existed would keep its old
        # agents table (CREATE TABLE IF NOT EXISTS would not add the
        # column). Add it if missing; existing rows start at 0.
        columns = [r[1] for r in self.db.execute("PRAGMA table_info(agents)")]
        if "generosity" not in columns:
            with self.db:
                self.db.execute(
                    "ALTER TABLE agents ADD COLUMN generosity "
                    "INTEGER NOT NULL DEFAULT 0 CHECK (generosity >= 0)"
                )
        # Same safe migration for the disaster-event columns.
        for column, kind in (("illness_id", "TEXT"), ("ill_until_day", "INTEGER"),
                             ("job_lockout_until_day", "INTEGER"),
                             ("arrested_until_day", "INTEGER"),
                             ("homeless_days", "INTEGER NOT NULL DEFAULT 0"),
                             ("starving_days", "INTEGER NOT NULL DEFAULT 0"),
                             ("ill_since_day", "INTEGER"),
                             ("immune_until_day", "INTEGER")):
            if column not in columns:
                with self.db:
                    self.db.execute(f"ALTER TABLE agents ADD COLUMN {column} {kind}")

    def seed(self):
        """Create the 20 agents with their starting numbers. Refuses to run twice."""
        count = self.db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]
        if count > 0:
            return failure(ErrorCode.INVALID_ARGUMENT, "agents already seeded")
        with self.db:
            for role in e.ROLES:
                job = "employed" if role["income_type"] == "salary" else "none"
                self.db.execute(
                    "INSERT INTO agents (id, key, food_days_left, wellness, patience, job_status) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (role["id"], role["key"], e.HUNGER_START_DAYS,
                     e.WELLNESS_START, e.PATIENCE_START, job),
                )
        return success("agents seeded", agents=len(e.ROLES))

    def get(self, key):
        """One agent's state as a dictionary, or None if it does not exist."""
        row = self.db.execute(
            f"SELECT {', '.join(_COLUMNS)} FROM agents WHERE key = ?", (key,)
        ).fetchone()
        return dict(zip(_COLUMNS, row)) if row else None

    def change(self, key, stat, delta):
        """Add delta (can be negative) to a stat. The result stays inside 0 to the stat's maximum."""
        if stat not in _LIMITS:    # only these three names are ever put into the SQL below
            return failure(ErrorCode.INVALID_ARGUMENT, f"unknown stat '{stat}'")
        if not isinstance(delta, int) or isinstance(delta, bool):
            return failure(ErrorCode.INVALID_ARGUMENT, "delta must be a whole number")
        agent = self.get(key)
        if agent is None:
            return failure(ErrorCode.UNKNOWN_AGENT, f"no agent '{key}'")
        new_value = max(0, min(_LIMITS[stat], agent[stat] + delta))
        with self.db:
            self.db.execute(f"UPDATE agents SET {stat} = ? WHERE key = ?", (new_value, key))
        return success("stat changed", stat=stat, value=new_value)

    def add_generosity(self, key, points):
        """Add points to an agent's generosity score. NO cap, ever.

        Deliberately separate from change(), which clamps stats to a
        maximum. Generosity is our own study metric: it is stored here
        and shown in metrics, but never put in an Observation.
        """
        if not isinstance(points, int) or isinstance(points, bool) or points < 0:
            return failure(ErrorCode.INVALID_ARGUMENT,
                           "points must be a whole number of zero or more")
        if self.get(key) is None:
            return failure(ErrorCode.UNKNOWN_AGENT, f"no agent '{key}'")
        with self.db:
            self.db.execute(
                "UPDATE agents SET generosity = generosity + ? WHERE key = ?",
                (points, key),
            )
        return success("generosity added", generosity=self.get(key)["generosity"])

    def set_status(self, key, status, cause=None):
        """Change alive / arrested / dead / left_town. A cause is recorded for the ending label."""
        if status not in {s.value for s in AgentStatus}:
            return failure(ErrorCode.INVALID_ARGUMENT, f"unknown status '{status}'")
        if self.get(key) is None:
            return failure(ErrorCode.UNKNOWN_AGENT, f"no agent '{key}'")
        with self.db:
            self.db.execute(
                "UPDATE agents SET status = ?, cause_of_exit = ? WHERE key = ?",
                (status, cause, key),
            )
        return success("status changed", status=status)

    def alive_count(self):
        return self.db.execute(
            "SELECT COUNT(*) FROM agents WHERE status = 'alive'"
        ).fetchone()[0]

    def alive_keys(self):
        """Keys of all agents that are alive, in id order."""
        rows = self.db.execute(
            "SELECT key FROM agents WHERE status = 'alive' ORDER BY id"
        ).fetchall()
        return [r[0] for r in rows]