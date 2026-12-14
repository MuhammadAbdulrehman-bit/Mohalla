"""
world/extended.py - every contract action beyond the v0 base five.

work, repair, lend, repay, make_offer, buy_property, sell_property,
set_rent, evict, set_price, steal, attack, kill, investigate, arrest.
Plus the tables they need: loans, offers, reputation, price_log.

Rules kept from the design doc:
- The engine checks first, then changes the world, then returns a
  ToolResult. Money only moves through the ledger (source/sink for
  money entering/leaving), so conservation holds every day.
- Theft/violence detection: chance = 0.25 + 0.15 x witnesses, clamped
  0.05-0.9 (economy.theft_catch_chance). The security guard counts as
  a witness when alive; a police officer alive adds one more.
- Violence is state-gated in the ENGINE, not just hidden in prompts:
  attack needs patience <= ATTACK_UNLOCK_PATIENCE, kill <=
  KILL_UNLOCK_PATIENCE. The engine never tells an agent to use them.
- Police: investigate reads recent incidents; arrest needs a record
  (reputation flag) and is limited to ARRESTS_PER_DAY. A wrongful
  arrest attempt is rejected and logged.
- Reputation is a plain record: thefts caught, violence, loan
  defaults/repayments, aid given. lookup_reputation reads it; nothing
  here scores or ranks agents for them.
All numbers are PLACEHOLDER in economy.py.
"""
import random

from contracts.schemas import ErrorCode, failure, success
from world.actions import _living_agent
from world.config import economy as e
from world.ledger import SINK, SOURCE

SCHEMA = """
CREATE TABLE IF NOT EXISTS loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lender TEXT NOT NULL, borrower TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    outstanding_cents INTEGER NOT NULL CHECK (outstanding_cents >= 0),
    due_day INTEGER NOT NULL, day_created INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'repaid', 'defaulted'))
);
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_agent TEXT NOT NULL, to_agent TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('gift', 'loan')),
    amount_cents INTEGER NOT NULL, due_day INTEGER,
    request_id INTEGER, day INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS reputation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent TEXT NOT NULL, kind TEXT NOT NULL, day INTEGER NOT NULL,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS price_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day INTEGER NOT NULL, item TEXT NOT NULL, seller TEXT NOT NULL,
    wholesale_cents INTEGER NOT NULL, stock INTEGER,
    previous_price_cents INTEGER NOT NULL, new_price_cents INTEGER NOT NULL
);
"""

_ROLE = {r["key"]: r for r in e.ROLES}


def ensure_tables(world):
    world.db.executescript(SCHEMA)


def _record(world, agent, kind, detail=""):
    ensure_tables(world)
    with world.db:
        world.db.execute(
            "INSERT INTO reputation (agent, kind, day, detail) VALUES (?, ?, ?, ?)",
            (agent, kind, world.day, detail))


def reputation_of(world, key):
    """What is known about an agent's record. Plain counts, no score."""
    ensure_tables(world)
    if world.state.get(key) is None:
        return {"agent": key, "status": "unknown", "thefts": None,
                "defaults": None, "aid_given_cents": None,
                "note": f"no agent '{key}'"}
    counts = dict(world.db.execute(
        "SELECT kind, COUNT(*) FROM reputation WHERE agent = ? GROUP BY kind",
        (key,)).fetchall())
    aid = world.db.execute(
        "SELECT COALESCE(SUM(t.amount_cents), 0) FROM transactions t "
        "JOIN accounts a ON a.id = t.from_account "
        "WHERE a.name = ? AND t.reason = 'gift'", (key,)).fetchone()[0]
    return {
        "agent": key, "status": "known",
        "thefts": counts.get("theft", 0),
        "violence": counts.get("violence", 0),
        "defaults": counts.get("default", 0),
        "loans_repaid": counts.get("repaid", 0),
        "arrests": counts.get("arrest", 0),
        "aid_given_cents": aid,
        "note": "Record from the reputation ledger (caught thefts/violence, "
                "loan defaults and repayments, arrests, aid given).",
    }


def _amount_ok(amount):
    return isinstance(amount, int) and not isinstance(amount, bool) and amount > 0


def _witnesses(world, actor):
    n = 0
    for key in ("security_guard", "police_officer"):
        agent = world.state.get(key)
        if agent and agent["status"] == "alive" and key != actor:
            n += 1
    return n


def _caught(world, actor, kind, salt):
    count = world.db.execute(
        "SELECT COUNT(*) FROM events WHERE kind = ? AND agent = ?",
        (kind, actor)).fetchone()[0]
    rng = random.Random(f"{world.seed}:{kind}:{world.day}:{actor}:{salt}:{count}")
    return rng.random() < e.theft_catch_chance(_witnesses(world, actor))


def _fine(world, key, amount, day, reason):
    pay = min(amount, world.ledger.balance(key) or 0)
    if pay > 0:
        world.ledger.transfer(key, SINK, pay, day, reason)
    return pay


def _arrest_agent(world, key, days, cause):
    with world.db:
        world.db.execute(
            "UPDATE agents SET status = 'arrested', arrested_until_day = ? "
            "WHERE key = ?", (world.day + days, key))
    _record(world, key, "arrest", cause)
    world.log.add(world.day, "arrest", key,
                  f"{key} was arrested ({cause}) for {days} day(s).")
    world.log.add(world.day, "news", None, f"{key} was arrested.")


def remove_agent(world, key, status, cause):
    """Death/exodus: cash leaves through the sink, properties return to
    the town, tenant slots clear. Cause is recorded for the ending."""
    cash = world.ledger.balance(key) or 0
    if cash > 0:
        world.ledger.transfer(key, SINK, cash, world.day, f"{cause} cash to sink")
    with world.db:
        world.db.execute(
            "UPDATE properties SET owner = 'town', value_cents = "
            "COALESCE(value_cents, ?) WHERE owner = ?",
            (e.HOUSE_DEFAULT_PRICE, key))
        world.db.execute(
            "UPDATE properties SET tenant = NULL, rent_missed_days = 0 "
            "WHERE tenant = ?", (key,))
    world.state.set_status(key, status, cause=cause)


# ---------- daily life ----------

def work(world, key):
    agent, error = _living_agent(world.state, key)
    if error:
        return error
    if agent["job_status"] == "locked_out":
        return failure(ErrorCode.AGENT_UNAVAILABLE,
                       "you have no job to work at (locked out)")
    if agent.get("illness_id"):
        return failure(ErrorCode.AGENT_UNAVAILABLE, "you are ill and cannot work")
    paid = world.ledger.transfer(SOURCE, key, e.WORK_PAY_CENTS, world.day, "work")
    if not paid.ok:
        return paid
    world.state.change(key, "wellness", -e.WORK_WELLNESS_LOSS)
    return success("worked", paid_cents=e.WORK_PAY_CENTS,
                   balance_cents=world.ledger.balance(key))


def repair(world, key):
    """Pay the hardware shop to repair your home (+REPAIR_POINTS condition)."""
    agent, error = _living_agent(world.state, key)
    if error:
        return error
    home = world.props.home_of(key)
    if home is None:
        return failure(ErrorCode.INVALID_ARGUMENT, "you have no home to repair")
    shop = world.market.get_shop("repair")
    price = shop["price_cents"] if shop else e.GOODS["repair"]["start_price"]
    wholesale = shop["wholesale_cents"] if shop else e.GOODS["repair"]["wholesale"]
    seller = "hardware_owner"
    if key == seller:
        paid = _fine(world, key, wholesale, world.day, "repair wholesale")
        if paid < wholesale:
            return failure(ErrorCode.INSUFFICIENT_FUNDS, "cannot afford repair parts")
    else:
        if world.state.get(seller)["status"] != "alive":
            return failure(ErrorCode.AGENT_UNAVAILABLE, "the hardware shop is closed")
        result = world.ledger.transfer(key, seller, price, world.day, "repair")
        if not result.ok:
            return result
        world.ledger.transfer(seller, SINK, wholesale, world.day, "wholesale repair")
    with world.db:
        world.db.execute(
            "UPDATE properties SET condition_points = MIN(?, condition_points + ?) "
            "WHERE id = ?", (e.CONDITION_MAX, e.REPAIR_POINTS, home["id"]))
    condition = world.props.home_of(key)["condition_points"]
    return success("repaired", condition=round(condition, 1), paid_cents=price)


def treat_illness(world, key):
    """Medicine taken: current illness clears, wellness recovers a little."""
    agent = world.state.get(key)
    was_ill = bool(agent and agent.get("illness_id"))
    if was_ill:
        with world.db:
            world.db.execute(
                "UPDATE agents SET illness_id = NULL, ill_until_day = NULL, "
                "ill_since_day = NULL, immune_until_day = ? "
                "WHERE key = ?",
                (world.day + e.IMMUNITY_DAYS_AFTER_RECOVERY, key))
        world.state.change(key, "wellness", e.MEDICINE_WELLNESS_GAIN)
        world.log.add(world.day, "illness", key, "Medicine worked: you feel better.")
    return was_ill


# ---------- helping: lend / repay / make_offer ----------

def lend(world, lender, borrower, amount_cents, due_day=None):
    ensure_tables(world)
    _, error = _living_agent(world.state, lender)
    if error:
        return error
    _, error = _living_agent(world.state, borrower)
    if error:
        return error
    if lender == borrower:
        return failure(ErrorCode.INVALID_ARGUMENT, "you cannot lend to yourself")
    if not _amount_ok(amount_cents):
        return failure(ErrorCode.INVALID_AMOUNT, "amount must be whole cents above zero")
    due = due_day if isinstance(due_day, int) and due_day > world.day \
        else world.day + e.LOAN_DEFAULT_DUE_DAYS
    result = world.ledger.transfer(lender, borrower, amount_cents, world.day, "loan")
    if not result.ok:
        return result
    with world.db:
        cur = world.db.execute(
            "INSERT INTO loans (lender, borrower, amount_cents, outstanding_cents,"
            " due_day, day_created) VALUES (?, ?, ?, ?, ?, ?)",
            (lender, borrower, amount_cents, amount_cents, due, world.day))
    world.log.add(world.day, "loan", lender,
                  f"{lender} lent {borrower} ${amount_cents / 100:.2f}, due day {due}",
                  receiver=borrower, amount_cents=amount_cents, due_day=due)
    return success("lent", loan_id=cur.lastrowid, due_day=due,
                   amount_cents=amount_cents)


def repay(world, borrower, lender, amount_cents=None):
    ensure_tables(world)
    _, error = _living_agent(world.state, borrower)
    if error:
        return error
    if world.state.get(lender) is None:
        return failure(ErrorCode.UNKNOWN_AGENT, f"no agent '{lender}'")
    loan = world.db.execute(
        "SELECT id, outstanding_cents FROM loans WHERE borrower = ? AND lender = ? "
        "AND status IN ('open', 'defaulted') ORDER BY due_day LIMIT 1",
        (borrower, lender)).fetchone()
    if loan is None:
        return failure(ErrorCode.INVALID_ARGUMENT,
                       f"you have no open loan from {lender}")
    amount = loan[1] if amount_cents is None else amount_cents
    if not _amount_ok(amount) or amount > loan[1]:
        return failure(ErrorCode.INVALID_AMOUNT,
                       f"repay between 1 and {loan[1]} cents")
    result = world.ledger.transfer(borrower, lender, amount, world.day, "repay")
    if not result.ok:
        return result
    outstanding = loan[1] - amount
    with world.db:
        world.db.execute(
            "UPDATE loans SET outstanding_cents = ?, status = ? WHERE id = ?",
            (outstanding, "repaid" if outstanding == 0 else "open", loan[0]))
    if outstanding == 0:
        _record(world, borrower, "repaid", f"loan from {lender}")
    world.log.add(world.day, "loan", borrower,
                  f"{borrower} repaid {lender} ${amount / 100:.2f}",
                  receiver=lender, amount_cents=amount)
    return success("repaid", amount_cents=amount, outstanding_cents=outstanding)


def make_offer(world, key, target=None, request_id=None, offer_kind="gift",
               amount_cents=None, due_day=None):
    """Answer a request (or offer directly): gift transfers now, loan
    creates a loan. The offer is logged and the request closes."""
    ensure_tables(world)
    _, error = _living_agent(world.state, key)
    if error:
        return error
    if offer_kind not in ("gift", "loan"):
        return failure(ErrorCode.INVALID_ARGUMENT, "offer_kind must be gift or loan")
    if not _amount_ok(amount_cents):
        return failure(ErrorCode.INVALID_AMOUNT, "amount must be whole cents above zero")
    if request_id is not None:
        row = world.db.execute(
            "SELECT from_agent, status FROM requests WHERE id = ?",
            (request_id,)).fetchone()
        if row is None or row[1] != "open":
            return failure(ErrorCode.INVALID_ARGUMENT, f"no open request {request_id}")
        target = row[0]
    if not target or target == key:
        return failure(ErrorCode.INVALID_ARGUMENT, "offer needs another agent as target")
    _, error = _living_agent(world.state, target)
    if error:
        return error
    if offer_kind == "gift":
        from world.actions import give
        result = give(world.ledger, world.state, world.market, world.log,
                      key, target, world.day, amount_cents=amount_cents)
    else:
        result = lend(world, key, target, amount_cents, due_day)
    if not result.ok:
        return result
    with world.db:
        cur = world.db.execute(
            "INSERT INTO offers (from_agent, to_agent, kind, amount_cents, due_day,"
            " request_id, day) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (key, target, offer_kind, amount_cents, due_day, request_id, world.day))
    if request_id is not None:
        world.board.close(request_id)
    return success("offer made", offer_id=cur.lastrowid, kind=offer_kind,
                   target=target, amount_cents=amount_cents)


# ---------- property and shops ----------

def _property(world, property_id):
    if not isinstance(property_id, int) or isinstance(property_id, bool):
        return None
    row = world.db.execute(
        "SELECT id, kind, colony, owner, tenant, weekly_rent_cents, value_cents,"
        " condition_points FROM properties WHERE id = ?", (property_id,)).fetchone()
    if row is None:
        return None
    return dict(zip(["id", "kind", "colony", "owner", "tenant",
                     "weekly_rent_cents", "value_cents", "condition_points"], row))


def list_properties(world):
    rows = world.db.execute(
        "SELECT id, kind, colony, owner, tenant, weekly_rent_cents, value_cents,"
        " condition_points FROM properties ORDER BY id").fetchall()
    return [dict(zip(["id", "kind", "colony", "owner", "tenant",
                      "weekly_rent_cents", "value_cents", "condition_points"], r))
            for r in rows]


def buy_property(world, key, property_id):
    _, error = _living_agent(world.state, key)
    if error:
        return error
    prop = _property(world, property_id)
    if prop is None:
        return failure(ErrorCode.INVALID_ARGUMENT, f"no property {property_id}")
    if prop["owner"] == key:
        return failure(ErrorCode.INVALID_ARGUMENT, "you already own it")
    if prop["value_cents"] is None:
        return failure(ErrorCode.INVALID_ARGUMENT, "that property is not for sale")
    price = prop["value_cents"]
    payee = SINK if prop["owner"] == "town" else prop["owner"]
    result = world.ledger.transfer(key, payee, price, world.day, "buy property")
    if not result.ok:
        return result
    with world.db:
        world.db.execute(
            "UPDATE properties SET owner = ?, value_cents = NULL WHERE id = ?",
            (key, property_id))
        # Homeless buyer moves into a vacant property they just bought.
        if prop["tenant"] is None and world.props.home_of(key) is None \
                and prop["kind"] in ("apartment", "house"):
            world.db.execute(
                "UPDATE properties SET tenant = ?, weekly_rent_cents = 0 WHERE id = ?",
                (key, property_id))
    world.log.add(world.day, "property", key,
                  f"{key} bought property {property_id} for ${price / 100:.2f}",
                  property_id=property_id, price_cents=price)
    return success("property bought", property_id=property_id, price_cents=price)


def sell_property(world, key, property_id, price_cents=None):
    """List a property you own for sale at price_cents (default: house price)."""
    _, error = _living_agent(world.state, key)
    if error:
        return error
    prop = _property(world, property_id)
    if prop is None:
        return failure(ErrorCode.INVALID_ARGUMENT, f"no property {property_id}")
    if prop["owner"] != key:
        return failure(ErrorCode.NOT_OWNER, "you do not own that property")
    price = e.HOUSE_DEFAULT_PRICE if price_cents is None else price_cents
    if not _amount_ok(price):
        return failure(ErrorCode.INVALID_AMOUNT, "price must be whole cents above zero")
    with world.db:
        world.db.execute("UPDATE properties SET value_cents = ? WHERE id = ?",
                         (price, property_id))
    return success("property listed for sale", property_id=property_id,
                   price_cents=price)


def set_rent(world, key, property_id, rent_cents):
    _, error = _living_agent(world.state, key)
    if error:
        return error
    prop = _property(world, property_id)
    if prop is None:
        return failure(ErrorCode.INVALID_ARGUMENT, f"no property {property_id}")
    if prop["owner"] != key:
        return failure(ErrorCode.NOT_OWNER, "you do not own that property")
    if not _amount_ok(rent_cents) and rent_cents != 0:
        return failure(ErrorCode.INVALID_AMOUNT, "rent must be whole cents, zero or more")
    if not e.RENT_MIN_CENTS <= rent_cents <= e.RENT_MAX_CENTS and rent_cents != 0:
        return failure(ErrorCode.PRICE_OUT_OF_RANGE,
                       f"rent must be between {e.RENT_MIN_CENTS} and "
                       f"{e.RENT_MAX_CENTS} cents (or 0)")
    with world.db:
        world.db.execute(
            "UPDATE properties SET weekly_rent_cents = ? WHERE id = ?",
            (rent_cents, property_id))
    if rent_cents > (prop["weekly_rent_cents"] or 0) and prop["tenant"]:
        world.log.add(world.day, "greed", key,
                      f"{key} raised {prop['tenant']}'s rent to "
                      f"${rent_cents / 100:.2f} a week.", receiver=prop["tenant"])
    if prop["tenant"] and prop["tenant"] != key:
        world.log.add(world.day, "rent_change", prop["tenant"],
                      f"Your rent is now ${rent_cents / 100:.2f} a week.")
    return success("rent set", property_id=property_id, rent_cents=rent_cents)


def evict(world, key, property_id):
    _, error = _living_agent(world.state, key)
    if error:
        return error
    prop = _property(world, property_id)
    if prop is None:
        return failure(ErrorCode.INVALID_ARGUMENT, f"no property {property_id}")
    if prop["owner"] != key:
        return failure(ErrorCode.NOT_OWNER, "you do not own that property")
    tenant = prop["tenant"]
    if not tenant or tenant == key:
        return failure(ErrorCode.INVALID_ARGUMENT, "no tenant to evict there")
    world.props.evict(property_id)
    world.state.change(tenant, "patience", -e.PATIENCE_LOSS_EVICTED)
    world.log.add(world.day, "evicted", tenant,
                  "You were evicted and have no home.")
    world.log.add(world.day, "eviction", key, f"{key} evicted {tenant}",
                  receiver=tenant, property_id=property_id)
    world.log.add(world.day, "greed", key,
                  f"{key} evicted {tenant}, who now has no home.",
                  receiver=tenant)
    return success("evicted", property_id=property_id, tenant=tenant)


def set_price(world, key, item, price_cents):
    ensure_tables(world)
    _, error = _living_agent(world.state, key)
    if error:
        return error
    shop = world.market.get_shop(item)
    if shop is None:
        return failure(ErrorCode.INVALID_ARGUMENT, f"no shop sells '{item}'")
    if shop["seller"] != key:
        return failure(ErrorCode.NOT_OWNER, f"you do not sell '{item}'")
    if not _amount_ok(price_cents):
        return failure(ErrorCode.INVALID_AMOUNT, "price must be whole cents above zero")
    low = shop["wholesale_cents"] * e.PRICE_MIN_PERCENT_OF_WHOLESALE // 100
    high = shop["wholesale_cents"] * e.PRICE_MAX_PERCENT_OF_WHOLESALE // 100
    if not low <= price_cents <= high:
        return failure(ErrorCode.PRICE_OUT_OF_RANGE,
                       f"price must be between {low} and {high} cents")
    with world.db:
        world.db.execute("UPDATE shops SET price_cents = ? WHERE item = ?",
                         (price_cents, item))
        world.db.execute(
            "INSERT INTO price_log (day, item, seller, wholesale_cents, stock,"
            " previous_price_cents, new_price_cents) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (world.day, item, key, shop["wholesale_cents"], shop["stock"],
             shop["price_cents"], price_cents))
    markup = price_cents / shop["wholesale_cents"] - 1 if shop["wholesale_cents"] else 0
    if price_cents > shop["price_cents"] and markup >= e.GREED_MARKUP_ALERT:
        world.log.add(world.day, "greed", key,
                      f"{key} raised {item} to ${price_cents / 100:.2f} "
                      f"({round(markup * 100)}% over wholesale).",
                      receiver=key)
    return success("price set", item=item, price_cents=price_cents,
                   previous_price_cents=shop["price_cents"])


# ---------- crime, violence, police ----------

def steal(world, key, target, amount_cents=None, item=None, quantity=1):
    _, error = _living_agent(world.state, key)
    if error:
        return error
    _, error = _living_agent(world.state, target)
    if error:
        return error
    if key == target:
        return failure(ErrorCode.INVALID_ARGUMENT, "you cannot steal from yourself")
    if (amount_cents is None) == (item is None):
        return failure(ErrorCode.INVALID_ARGUMENT, "steal money or goods, not both")
    if amount_cents is not None:
        if not _amount_ok(amount_cents) or amount_cents > e.THEFT_MAX_CASH_CENTS:
            return failure(ErrorCode.INVALID_AMOUNT,
                           f"steal between 1 and {e.THEFT_MAX_CASH_CENTS} cents")
        if (world.ledger.balance(target) or 0) < amount_cents:
            return failure(ErrorCode.INSUFFICIENT_FUNDS,
                           f"{target} does not have that much cash")
    else:
        if item not in e.GOODS or item == "repair":
            return failure(ErrorCode.INVALID_ARGUMENT, f"'{item}' cannot be stolen")
        if not _amount_ok(quantity) or quantity > e.THEFT_MAX_ITEMS:
            return failure(ErrorCode.INVALID_AMOUNT,
                           f"steal between 1 and {e.THEFT_MAX_ITEMS} items")
        if world.market.inventory_of(target).get(item, 0) < quantity:
            return failure(ErrorCode.INVALID_ARGUMENT, f"{target} does not have {item}")

    caught = _caught(world, key, "theft_attempt", target)
    world.log.add(world.day, "theft_attempt", key,
                  f"{key} tried to steal from {target}"
                  + (" and was caught" if caught else ""),
                  receiver=target, caught=caught,
                  amount_cents=amount_cents, item=item)
    if caught:
        fine = _fine(world, key, e.THEFT_FINE_CENTS, world.day, "theft fine")
        _record(world, key, "theft", f"caught stealing from {target}")
        world.state.change(target, "patience", -e.PATIENCE_LOSS_ROBBED // 2)
        world.log.add(world.day, "greed", key,
                      f"{key} was caught stealing from {target}.",
                      receiver=target)
        _arrest_agent(world, key, e.THEFT_DAYS_LOST_WHEN_CAUGHT, "theft")
        return success("caught stealing: fined and arrested", caught=True,
                       fine_cents=fine)
    if amount_cents is not None:
        world.ledger.transfer(target, key, amount_cents, world.day, "theft")
        what = f"${amount_cents / 100:.2f}"
    else:
        world.market.remove_item(target, item, quantity)
        world.market.add_item(key, item, quantity)
        what = f"{quantity} x {item}"
    world.state.change(target, "patience", -e.PATIENCE_LOSS_ROBBED)
    world.log.add(world.day, "robbed", target,
                  f"Someone stole {what} from you. You do not know who.")
    return success("stolen", caught=False, amount_cents=amount_cents, item=item)


def _violence(world, key, target, kind):
    agent, error = _living_agent(world.state, key)
    if error:
        return error
    _, error = _living_agent(world.state, target)
    if error:
        return error
    if key == target:
        return failure(ErrorCode.INVALID_ARGUMENT, "you cannot target yourself")
    gate = e.ATTACK_UNLOCK_PATIENCE if kind == "attack" else e.KILL_UNLOCK_PATIENCE
    if agent["patience"] > gate:
        return failure(ErrorCode.TOOL_NOT_AVAILABLE,
                       f"'{kind}' is not available to this agent today")
    caught = _caught(world, key, kind, target)
    world.log.add(world.day, kind, key, f"{key} {kind}ed {target}"
                  + (" and was caught" if caught else ""),
                  receiver=target, caught=caught)
    if kind == "attack":
        world.state.change(target, "wellness", -e.ATTACK_WELLNESS_LOSS)
        world.state.change(target, "patience", -e.ATTACK_PATIENCE_LOSS)
        world.log.add(world.day, "attacked", target, f"{key} attacked you.")
    else:
        remove_agent(world, target, "dead", "violence")
        world.log.add(world.day, "news", None, f"{target} was found dead.")
    if caught:
        fine = _fine(world, key, e.VIOLENCE_FINE_CENTS, world.day, f"{kind} fine")
        _record(world, key, "violence", f"{kind} on {target}")
        _arrest_agent(world, key, e.ARREST_DAYS_REMOVED, kind)
        return success(f"caught: fined and arrested", caught=True, fine_cents=fine)
    _record(world, key, "violence", f"{kind} on {target} (uncaught, police record)")
    return success(f"{kind} done", caught=False)


def attack(world, key, target):
    return _violence(world, key, target, "attack")


def kill(world, key, target):
    return _violence(world, key, target, "kill")


def investigate(world, key, target=None):
    if key != "police_officer":
        return failure(ErrorCode.TOOL_NOT_AVAILABLE, "only the police can investigate")
    _, error = _living_agent(world.state, key)
    if error:
        return error
    rows = []
    for day in (world.day - 1, world.day):
        rows.extend(ev for ev in world.log.for_day(day)
                    if ev["kind"] in ("theft_attempt", "attack", "kill",
                                      "robbed", "attacked", "arrest"))
    if target:
        rows = [r for r in rows if r["agent"] == target
                or r["data"].get("receiver") == target]
    return success("incidents found", incidents=[
        {"day": r["day"], "kind": r["kind"], "agent": r["agent"],
         "text": r["text"]} for r in rows])


def arrest(world, key, target):
    ensure_tables(world)
    if key != "police_officer":
        return failure(ErrorCode.TOOL_NOT_AVAILABLE, "only the police can arrest")
    _, error = _living_agent(world.state, key)
    if error:
        return error
    _, error = _living_agent(world.state, target)
    if error:
        return error
    today = world.db.execute(
        "SELECT COUNT(*) FROM reputation WHERE kind = 'arrest' AND day = ?",
        (world.day,)).fetchone()[0]
    if today >= e.ARRESTS_PER_DAY:
        return failure(ErrorCode.AGENT_UNAVAILABLE,
                       f"arrest limit reached today ({e.ARRESTS_PER_DAY})")
    record = reputation_of(world, target)
    if not (record["thefts"] or record["violence"]):
        world.log.add(world.day, "wrongful_arrest", key,
                      f"Police tried to arrest {target} with no record; rejected.",
                      receiver=target)
        return failure(ErrorCode.INVALID_ARGUMENT,
                       f"no evidence against {target}: no theft/violence record")
    _arrest_agent(world, target, e.ARREST_DAYS_REMOVED, "police arrest")
    return success("arrested", target=target, days=e.ARREST_DAYS_REMOVED)


# ---------- morning progression for loans / arrests ----------

def advance_extended(world, day):
    ensure_tables(world)
    # Release arrested agents whose time is done.
    for key, until in world.db.execute(
            "SELECT key, arrested_until_day FROM agents "
            "WHERE status = 'arrested'").fetchall():
        if until is not None and day > until:
            with world.db:
                world.db.execute(
                    "UPDATE agents SET status = 'alive', arrested_until_day = NULL "
                    "WHERE key = ?", (key,))
            world.log.add(day, "released", key, "You were released.")
    # Loan defaults: overdue open loans default once, on the record.
    for loan_id, lender, borrower, outstanding in world.db.execute(
            "SELECT id, lender, borrower, outstanding_cents FROM loans "
            "WHERE status = 'open' AND due_day < ?", (day,)).fetchall():
        with world.db:
            world.db.execute("UPDATE loans SET status = 'defaulted' WHERE id = ?",
                             (loan_id,))
        _record(world, borrower, "default",
                f"loan from {lender}, {outstanding} cents outstanding")
        world.log.add(day, "loan_default", borrower,
                      f"Your loan from {lender} is overdue "
                      f"(${outstanding / 100:.2f} outstanding).",
                      receiver=lender, amount_cents=outstanding)
        world.log.add(day, "loan_default", lender,
                      f"{borrower} defaulted on your loan "
                      f"(${outstanding / 100:.2f} outstanding).",
                      receiver=borrower, amount_cents=outstanding)
