"""
world/market.py - what shops sell (prices, stock) and what agents carry (inventory).
Stock rule (decided): stock refills free every morning up to a cap.
The shopkeeper pays the wholesale cost only when a unit is sold.
"""
from contracts.schemas import ErrorCode, failure, success
from world.config import economy as e

MARKET_SCHEMA = """
CREATE TABLE IF NOT EXISTS shops (
    item            TEXT PRIMARY KEY,
    seller          TEXT NOT NULL,
    wholesale_cents INTEGER NOT NULL CHECK (wholesale_cents > 0),
    price_cents     INTEGER NOT NULL CHECK (price_cents > 0),
    stock           INTEGER CHECK (stock IS NULL OR stock >= 0),
    stock_cap       INTEGER CHECK (stock_cap IS NULL OR stock_cap > 0)
);

CREATE TABLE IF NOT EXISTS inventory (
    agent    TEXT NOT NULL,
    item     TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    PRIMARY KEY (agent, item)
);
"""

_SHOP_COLUMNS = ["item", "seller", "wholesale_cents", "price_cents", "stock", "stock_cap"]


class Market:
    def __init__(self, db):
        self.db = db                      # the same database the ledger uses
        self.db.executescript(MARKET_SCHEMA)

    def seed(self):
        """One shop line per good, with the starting price and a full shelf. Refuses to run twice."""
        count = self.db.execute("SELECT COUNT(*) FROM shops").fetchone()[0]
        if count > 0:
            return failure(ErrorCode.INVALID_ARGUMENT, "shops already seeded")
        with self.db:
            for item, good in e.GOODS.items():
                cap = e.SHOP_STOCK_CAP[item]
                self.db.execute(
                    "INSERT INTO shops (item, seller, wholesale_cents, price_cents, stock, stock_cap) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (item, e.SHOP_KEEPER[good["seller"]], good["wholesale"],
                     good["start_price"], cap, cap),
                )
        return success("shops seeded", items=len(e.GOODS))

    def restock(self):
        """Every morning the shelves refill to their cap, free of charge."""
        with self.db:
            self.db.execute("UPDATE shops SET stock = stock_cap WHERE stock_cap IS NOT NULL")

    def get_shop(self, item):
        """One shop line as a dictionary, or None if nobody sells that item."""
        row = self.db.execute(
            f"SELECT {', '.join(_SHOP_COLUMNS)} FROM shops WHERE item = ?", (item,)
        ).fetchone()
        return dict(zip(_SHOP_COLUMNS, row)) if row else None

    def inventory_of(self, key):
        """What one agent carries, for example {'food_grocery': 2}."""
        rows = self.db.execute(
            "SELECT item, quantity FROM inventory WHERE agent = ? AND quantity > 0", (key,)
        ).fetchall()
        return dict(rows)

    def add_item(self, key, item, quantity):
        """Put items in an agent's inventory. Quantities stack."""
        if item not in e.GOODS:
            return failure(ErrorCode.INVALID_ARGUMENT, f"unknown item '{item}'")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
            return failure(ErrorCode.INVALID_ARGUMENT, "quantity must be a whole number above zero")
        with self.db:
            self.db.execute(
                "INSERT INTO inventory (agent, item, quantity) VALUES (?, ?, ?) "
                "ON CONFLICT(agent, item) DO UPDATE SET quantity = quantity + excluded.quantity",
                (key, item, quantity),
            )
        return success("item added", item=item, quantity=self.inventory_of(key)[item])

    def take_stock(self, item, quantity):
        """A shop sold some units. Shops with no stock limit (like repair) are not changed."""
        with self.db:
            self.db.execute(
                "UPDATE shops SET stock = stock - ? WHERE item = ? AND stock IS NOT NULL",
                (quantity, item),
            )

    def remove_item(self, key, item, quantity):
        """Take items out of an agent's inventory. Fails if the agent does not have enough."""
        if self.inventory_of(key).get(item, 0) < quantity:
            return failure(ErrorCode.INVALID_ARGUMENT, f"you do not have {quantity} x {item}")
        with self.db:
            self.db.execute(
                "UPDATE inventory SET quantity = quantity - ? WHERE agent = ? AND item = ?",
                (quantity, key, item),
            )
        return success("item removed", item=item)