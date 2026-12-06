"""
world/town.py - sets up the starting town.
"""
from contracts.schemas import success
from world.config import economy as e
from world.ledger import SOURCE


def seed_town(ledger):
    """Open one account per role and give each the starting cash, paid from the source.
    Returns a ToolResult. If anything fails, it stops and returns that error."""
    for role in e.ROLES:
        name = role["key"]

        opened = ledger.open_account(name)
        if not opened.ok:
            return opened

        paid = ledger.transfer(SOURCE, name, e.STARTING_CASH, 0, "starting cash")
        if not paid.ok:
            return paid

    return success("town seeded", agents=len(e.ROLES))
