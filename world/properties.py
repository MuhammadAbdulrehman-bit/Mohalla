"""
world/properties.py - apartments, houses and shop premises.
A property is one row. A colony is just a label on the row. No map.
"""
from contracts.schemas import ErrorCode, failure, success
from world.config import economy as e

PROPERTY_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS properties (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    kind              TEXT NOT NULL CHECK (kind IN ('apartment', 'house', 'shop')),
    colony            TEXT CHECK (colony IN ('colony_1', 'colony_2')),
    owner             TEXT NOT NULL,
    tenant            TEXT,
    weekly_rent_cents INTEGER NOT NULL DEFAULT 0 CHECK (weekly_rent_cents >= 0),
    value_cents       INTEGER CHECK (value_cents IS NULL OR value_cents > 0),
    condition_points  REAL NOT NULL CHECK (condition_points BETWEEN 0 AND {e.CONDITION_MAX}),
    wear_per_day      REAL NOT NULL DEFAULT 0 CHECK (wear_per_day >= 0),
    rent_missed_days  INTEGER NOT NULL DEFAULT 0 CHECK (rent_missed_days >= 0)
);
"""

_INSERT = (
    "INSERT INTO properties "
    "(kind, colony, owner, tenant, weekly_rent_cents, value_cents, condition_points, wear_per_day) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)


class Properties:
    def __init__(self, db):
        self.db = db                      # the same database the ledger uses
        self.db.executescript(PROPERTY_SCHEMA)

    def seed(self):
        """Build the starting homes and shop premises. Refuses to run twice."""
        count = self.db.execute("SELECT COUNT(*) FROM properties").fetchone()[0]
        if count > 0:
            return failure(ErrorCode.INVALID_ARGUMENT, "properties already seeded")

        landlords = set(e.COLONY_LANDLORD.values())
        tenants = [r["key"] for r in e.ROLES if r["key"] not in landlords]   # 18 agents

        with self.db:
            # Apartments: alternate the 18 tenants between the two colonies.
            for i, (colony, landlord) in enumerate(e.COLONY_LANDLORD.items()):
                residents = [landlord] + tenants[i::2]       # the landlord lives rent-free
                for n in range(e.APARTMENTS_PER_LANDLORD):
                    resident = residents[n] if n < len(residents) else None
                    rent = 0 if resident == landlord else e.APARTMENT_WEEKLY_RENT
                    self.db.execute(_INSERT, (
                        "apartment", colony, landlord, resident, rent,
                        None, e.CONDITION_START, e.APARTMENT_WEAR_PER_DAY))

            # Shop premises (the tea stall has none).
            for shop, landlord in e.SHOP_PREMISES_OWNER.items():
                if landlord is None:
                    continue
                self.db.execute(_INSERT, (
                    "shop", None, landlord, e.SHOP_TENANT[shop], e.SHOP_WEEKLY_RENT,
                    None, e.CONDITION_START, e.SHOP_WEAR_PER_DAY))

            # Houses: owned by the town, for sale at the default price.
            for _ in range(e.TOTAL_HOUSES):
                self.db.execute(_INSERT, (
                    "house", None, "town", None, 0,
                    e.HOUSE_DEFAULT_PRICE, e.CONDITION_START, e.HOUSE_WEAR_PER_DAY))

        return success("properties seeded")

    def home_of(self, key):
        """The apartment or house this agent lives in, or None if homeless."""
        row = self.db.execute(
            "SELECT id, kind, colony, owner, weekly_rent_cents, condition_points "
            "FROM properties WHERE tenant = ? AND kind IN ('apartment', 'house')",
            (key,),
        ).fetchone()
        if row is None:
            return None
        return dict(zip(["id", "kind", "colony", "owner", "weekly_rent_cents", "condition_points"], row))

    def set_missed_days(self, prop_id, days):
        """Record how many days the rent has been overdue."""
        with self.db:
            self.db.execute(
                "UPDATE properties SET rent_missed_days = ? WHERE id = ?", (days, prop_id)
            )

    def evict(self, prop_id):
        """The tenant leaves. The property becomes vacant and the debt is cleared."""
        with self.db:
            self.db.execute(
                "UPDATE properties SET tenant = NULL, rent_missed_days = 0 WHERE id = ?",
                (prop_id,),
            )