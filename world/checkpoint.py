"""
world/checkpoint.py - save/load a whole world (E32).

A checkpoint is a SQLite backup of the world database: replay the same
town with one thing changed (a disaster, a clean vs bad record) and
compare. Save before injecting, load to rewind.
"""
import sqlite3

from world.world import World


def save_checkpoint(world, path):
    """Write the world's database to `path`. Returns the path."""
    dest = sqlite3.connect(path)
    try:
        with world.lock:
            world.db.backup(dest)
    finally:
        dest.close()
    return str(path)


def load_checkpoint(path, seed=None):
    """Build a World from a checkpoint file. The day, seed and every
    table come from the file; `seed` overrides only if given."""
    world = World.__new__(World)
    import threading

    from world.board import RequestBoard
    from world.eventlog import EventLog
    from world.ledger import Ledger
    from world.market import Market
    from world.properties import Properties
    from world.state import AgentState

    ledger = Ledger.__new__(Ledger)
    ledger.db = sqlite3.connect(":memory:", check_same_thread=False)
    ledger.db.execute("PRAGMA foreign_keys = ON")
    src = sqlite3.connect(path)
    try:
        src.backup(ledger.db)
    finally:
        src.close()
    world.ledger = ledger
    world.db = ledger.db
    world.state = AgentState(world.db)
    world.props = Properties(world.db)
    world.market = Market(world.db)
    world.board = RequestBoard(world.db)
    world.log = EventLog(world.db)
    world.lock = threading.RLock()
    world.running = False
    world.seed = seed if seed is not None else int(world._get_meta("seed") or 0)
    return world
