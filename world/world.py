"""
world/world.py - the whole town in one object.
"""
from world.board import RequestBoard
from world.eventlog import EventLog
from world.ledger import Ledger
from world.market import Market
from world.properties import Properties
from world.state import AgentState
from world.town import seed_town
import threading

META_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _must(result):
    """Setting up the town must work. If it does not, stop loudly."""
    if not result.ok:
        raise RuntimeError(f"world setup failed: {result.error_code} {result.message}")


class World:
    def __init__(self, seed=0):
        self.ledger = Ledger()
        self.db = self.ledger.db
        self.db.executescript(META_SCHEMA)
        self.state = AgentState(self.db)
        self.props = Properties(self.db)
        self.market = Market(self.db)
        self.board = RequestBoard(self.db)
        self.log = EventLog(self.db)
        self.seed = seed
        self.lock = threading.RLock()   # one thing at a time touches the database
        self.running = False            # the runner sets this while days are being played

        _must(seed_town(self.ledger))
        _must(self.state.seed())
        _must(self.props.seed())
        _must(self.market.seed())
        self._set_meta("seed", seed)
        self._set_meta("day", 0)

    def _set_meta(self, key, value):
        with self.db:
            self.db.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def _get_meta(self, key):
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    @property
    def day(self):
        return int(self._get_meta("day"))

    @day.setter
    def day(self, value):
        self._set_meta("day", value)