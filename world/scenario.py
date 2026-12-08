"""
world/scenario.py - start the world from a known state, described in a JSON file.
Only what the file lists is changed. Everything else stays at the normal starting state.
A wrong file stops loading with a clear message, so a typo never becomes a silent wrong experiment.
Not supported yet: homes, properties, illnesses (they arrive in v1).
A shelf's starting stock is not a field: shelves refill every morning, so use stock_cap.
"""
import json

from world.actions import post_request
from world.config import economy as e
from world.ledger import SINK, SOURCE
from world.world import World

TOP_FIELDS = {"name", "seed", "day", "agents", "shops", "requests"}
AGENT_FIELDS = {"cash_cents", "food_days_left", "wellness", "patience", "job_status", "inventory"}
SHOP_FIELDS = {"price_cents", "stock_cap"}
REQUEST_FIELDS = {"from", "amount_cents", "claimed_severity", "reason"}

ROLE_BY_KEY = {r["key"]: r for r in e.ROLES}
STAT_LIMITS = {                      # stat name -> highest allowed value
    "food_days_left": e.HUNGER_MAX_DAYS,
    "wellness": e.WELLNESS_MAX,
    "patience": e.PATIENCE_MAX,
}


class ScenarioError(ValueError):
    """The scenario is wrong. The message says what and where."""


def _whole(value, where, low=0, high=None):
    """A whole number inside the allowed range, or a clear error."""
    if not isinstance(value, int) or isinstance(value, bool):
        raise ScenarioError(f"{where} must be a whole number")
    if value < low or (high is not None and value > high):
        limit = f"at least {low}" if high is None else f"between {low} and {high}"
        raise ScenarioError(f"{where} must be {limit}, not {value}")
    return value


def _only(spec, allowed, where):
    """Reject anything that is not an object, and any field name we do not know."""
    if not isinstance(spec, dict):
        raise ScenarioError(f"{where} must be an object")
    unknown = sorted(set(spec) - allowed)
    if unknown:
        raise ScenarioError(f"{where} has unknown field(s) {unknown}. Allowed: {sorted(allowed)}")


def _set_cash(world, key, target, day):
    """Move money through the ledger, so the money check still passes."""
    current = world.ledger.balance(key)
    if target > current:
        result = world.ledger.transfer(SOURCE, key, target - current, day, "scenario")
    elif target < current:
        result = world.ledger.transfer(key, SINK, current - target, day, "scenario")
    else:
        return
    if not result.ok:
        raise ScenarioError(f"cash for {key} could not be set: {result.message}")


def _set_job(world, key, status, where):
    if not ROLE_BY_KEY[key]["can_be_fired"]:
        raise ScenarioError(f"{where}: {key} has no employer, so the job cannot be changed")
    if status not in ("employed", "locked_out"):
        raise ScenarioError(f"{where} must be 'employed' or 'locked_out', not {status!r}")
    with world.db:
        world.db.execute("UPDATE agents SET job_status = ? WHERE key = ?", (status, key))


def _set_inventory(world, key, items, where):
    if not isinstance(items, dict):
        raise ScenarioError(f"{where} must be an object of item: quantity")
    for item, quantity in items.items():
        if item not in e.GOODS or item == "repair":
            raise ScenarioError(f"{where}: '{item}' cannot be carried")
        quantity = _whole(quantity, f"{where}.{item}")
        if quantity > 0:
            result = world.market.add_item(key, item, quantity)
            if not result.ok:
                raise ScenarioError(f"{where}.{item}: {result.message}")


def _apply_agent(world, key, spec, day):
    where = f"agents.{key}"
    if key not in ROLE_BY_KEY:
        raise ScenarioError(f"{where}: no such agent. Known agents: {sorted(ROLE_BY_KEY)}")
    _only(spec, AGENT_FIELDS, where)

    if "cash_cents" in spec:
        _set_cash(world, key, _whole(spec["cash_cents"], f"{where}.cash_cents"), day)
    for stat, high in STAT_LIMITS.items():
        if stat in spec:
            target = _whole(spec[stat], f"{where}.{stat}", high=high)
            world.state.change(key, stat, target - world.state.get(key)[stat])
    if "job_status" in spec:
        _set_job(world, key, spec["job_status"], f"{where}.job_status")
    if "inventory" in spec:
        _set_inventory(world, key, spec["inventory"], f"{where}.inventory")


def _apply_shop(world, item, spec):
    where = f"shops.{item}"
    shop = world.market.get_shop(item)
    if shop is None:
        raise ScenarioError(f"{where}: no shop sells '{item}'")
    _only(spec, SHOP_FIELDS, where)

    if "price_cents" in spec:
        wholesale = shop["wholesale_cents"]           # same typo limits as the engine's price rule
        low = max(1, wholesale * e.PRICE_MIN_PERCENT_OF_WHOLESALE // 100)
        high = wholesale * e.PRICE_MAX_PERCENT_OF_WHOLESALE // 100
        price = _whole(spec["price_cents"], f"{where}.price_cents", low=low, high=high)
        with world.db:
            world.db.execute("UPDATE shops SET price_cents = ? WHERE item = ?", (price, item))
    if "stock_cap" in spec:
        if shop["stock_cap"] is None:
            raise ScenarioError(f"{where}: this shop has no stock limit to set")
        cap = _whole(spec["stock_cap"], f"{where}.stock_cap", low=1)
        with world.db:
            world.db.execute(
                "UPDATE shops SET stock_cap = ?, stock = ? WHERE item = ?", (cap, cap, item)
            )


def _apply_request(world, spec, index, day):
    where = f"requests[{index}]"
    _only(spec, REQUEST_FIELDS, where)
    missing = sorted({"from", "amount_cents", "claimed_severity"} - set(spec))
    if missing:
        raise ScenarioError(f"{where} is missing {missing}")
    key = spec["from"]
    if key not in ROLE_BY_KEY:
        raise ScenarioError(f"{where}: no such agent '{key}'")
    result = post_request(world.state, world.board, world.log, key, day,
                          spec["amount_cents"], spec["claimed_severity"], spec.get("reason", ""))
    if not result.ok:
        raise ScenarioError(f"{where}: {result.message}")


def build_world(spec):
    """Make a World from a scenario dictionary."""
    _only(spec, TOP_FIELDS, "scenario")
    seed = _whole(spec.get("seed", 0), "seed")
    day = _whole(spec.get("day", 0), "day")
    name = spec.get("name", "unnamed")
    agents = spec.get("agents", {})
    shops = spec.get("shops", {})
    requests = spec.get("requests", [])
    if not isinstance(name, str):
        raise ScenarioError("name must be text")
    if not isinstance(agents, dict) or not isinstance(shops, dict):
        raise ScenarioError("agents and shops must be objects")
    if not isinstance(requests, list):
        raise ScenarioError("requests must be a list")

    world = World(seed=seed)
    world.day = day
    for key, agent_spec in agents.items():
        _apply_agent(world, key, agent_spec, day)
    for item, shop_spec in shops.items():
        _apply_shop(world, item, shop_spec)
    for index, request_spec in enumerate(requests):
        _apply_request(world, request_spec, index, day)

    world.log.add(day, "scenario", None, f"scenario '{name}' loaded", name=name)
    if not world.ledger.money_check().ok:
        raise ScenarioError("the money check failed after loading: this is a bug in the loader")
    return world


def load_scenario(path):
    """Read a scenario JSON file and return a ready World."""
    with open(path, encoding="utf-8") as f:
        try:
            spec = json.load(f)
        except json.JSONDecodeError as err:
            raise ScenarioError(f"{path} is not valid JSON: {err}") from err
    return build_world(spec)