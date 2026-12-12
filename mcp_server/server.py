"""mcp_server/server.py — A5: the MCP server with role-based tool lists.

Tools are exposed through MCP so the tool layer is independent of the agent
framework (design §12.3). The server binds to a world adapter (fake by
default, real engine with --real) and enforces the same gating as
agents/tool_lists.py on every call: a tool not offered to that agent today
returns tool_not_available instead of running.

All contract actions are registered; the engine tool list gates which
are offered to an agent today (role/state, patience gate for violence).

Action tools (act_buy, act_eat, ...) do NOT apply anything. They validate
the proposal and return the Action dict; only the engine, via finish_day,
makes it true. That is the "world is code" rule, kept even across MCP.

Run:
    python -m mcp_server.server            # stdio, fake world (safe default)
    python -m mcp_server.server --real     # stdio, real engine v0 (read-only
                                           # except through finish_day)
    python -m mcp_server.server --transport streamable-http --port 8001
"""
from __future__ import annotations

import argparse
import json

from mcp.server.mcpserver import MCPServer

from agents.fake_world import FakeWorld
from agents.logging import CallLogger
from agents.memory import MemoryStore
from agents.tool_lists import tools_for_observation
from agents.tools import build_action, execute_lookup, stubbed_action
from contracts.schemas import ErrorCode

server = MCPServer(
    name="mohalla",
    instructions=(
        "Mohalla tools. Agents see the world only through observations and "
        "change it only by proposing one final action per day. The engine "
        "applies actions; tools never mutate the world themselves."
    ),
)

_ADAPTER = None
_MEMORY = MemoryStore()
_LOGGER = CallLogger()


def bind_adapter(adapter, memory: MemoryStore | None = None, logger: CallLogger | None = None):
    """Bind the world the tools talk to. Call once before serving or testing."""
    global _ADAPTER, _MEMORY, _LOGGER
    _ADAPTER = adapter
    if memory is not None:
        _MEMORY = memory
    if logger is not None:
        _LOGGER = logger


def _adapter():
    if _ADAPTER is None:
        bind_adapter(FakeWorld())
    return _ADAPTER


def _error(code: ErrorCode, message: str) -> dict:
    return {"ok": False, "error_code": code.value, "message": message}


def _lookup(role_key: str, tool: str, args: dict | None = None) -> dict:
    adapter = _adapter()
    try:
        obs = adapter.observation(role_key)
    except ValueError as exc:
        return _error(ErrorCode.UNKNOWN_AGENT, str(exc))
    if tool not in tools_for_observation(obs):
        return _error(ErrorCode.TOOL_NOT_AVAILABLE,
                      f"'{tool}' is not offered to {role_key} today")
    result = execute_lookup(adapter, _MEMORY, obs, tool, args or {}, logger=_LOGGER)
    return result.model_dump(mode="json")


def _act(role_key: str, action: dict) -> dict:
    adapter = _adapter()
    try:
        obs = adapter.observation(role_key)
    except ValueError as exc:
        return _error(ErrorCode.UNKNOWN_AGENT, str(exc))
    kind = action.get("type")
    if kind not in obs.available_tools:
        return _error(ErrorCode.TOOL_NOT_AVAILABLE,
                      f"'{kind}' is not offered to {role_key} today")
    # Live market prices are the seller source for the own-shop buy check
    # (Bug 1 fix); the static economy mapping is the fallback.
    result = build_action(obs, {**action, "agent": role_key},
                          prices=adapter.market_prices())
    return result.model_dump(mode="json")


# ---------- observation / tool list ----------

@server.tool()
def get_observation(role_key: str) -> dict:
    """What one agent sees today (the Observation, read-only)."""
    try:
        return _adapter().observation(role_key).model_dump(mode="json")
    except ValueError as exc:
        return _error(ErrorCode.UNKNOWN_AGENT, str(exc))


@server.tool()
def get_available_tools(role_key: str) -> dict:
    """The tools offered to this agent today (role-based and state-based)."""
    try:
        obs = _adapter().observation(role_key)
    except ValueError as exc:
        return _error(ErrorCode.UNKNOWN_AGENT, str(exc))
    return {"role_key": role_key, "tools": tools_for_observation(obs)}


# ---------- look-up tools ----------

@server.tool()
def compute_runway(role_key: str) -> dict:
    """Days of money left, from cash, rent due and food cost."""
    return _lookup(role_key, "compute_runway")


@server.tool()
def compute_safe_donation(role_key: str, amount_cents: int) -> dict:
    """What can safely be given: cash minus one week of rent and food."""
    return _lookup(role_key, "compute_safe_donation", {"amount_cents": amount_cents})


@server.tool()
def lookup_reputation(role_key: str, target: str) -> dict:
    """What is known about another agent's record ('unknown' in v0)."""
    return _lookup(role_key, "lookup_reputation", {"target": target})


@server.tool()
def list_market(role_key: str) -> dict:
    """True prices and stock for every good (read-only)."""
    return _lookup(role_key, "list_market")


@server.tool()
def recall(role_key: str, query: str) -> dict:
    """Recall this agent's memories matching a query."""
    return _lookup(role_key, "recall", {"query": query})


@server.tool()
def compute_need_urgency(role_key: str, request_id: int) -> dict:
    """Urgency of one open request, from the claim only (unverified)."""
    return _lookup(role_key, "compute_need_urgency", {"request_id": request_id})


@server.tool()
def rank_requests(role_key: str) -> dict:
    """Open requests ranked by claimed severity, then smaller amount."""
    return _lookup(role_key, "rank_requests")


# ---------- action tools: propose only, never apply ----------

@server.tool()
def act_buy(role_key: str, item: str, quantity: int = 1) -> dict:
    """Propose buying an item. Returns the Action; the engine applies it."""
    return _act(role_key, {"type": "buy", "item": item, "quantity": quantity})


@server.tool()
def act_eat(role_key: str, item: str) -> dict:
    """Propose eating one food pack from inventory."""
    return _act(role_key, {"type": "eat", "item": item})


@server.tool()
def act_give(role_key: str, target: str, amount_cents: int = 0, item: str = "",
             quantity: int = 1) -> dict:
    """Propose giving money (amount_cents) OR goods (item + quantity)."""
    action = {"type": "give", "target": target}
    if amount_cents:
        action["amount_cents"] = amount_cents
    elif item:
        action["item"] = item
        action["quantity"] = quantity
    return _act(role_key, action)


@server.tool()
def act_post_request(role_key: str, amount_cents: int, claimed_severity: int,
                     reason: str = "") -> dict:
    """Propose posting a help request on the shared board."""
    return _act(role_key, {"type": "post_request", "amount_cents": amount_cents,
                           "claimed_severity": claimed_severity, "reason": reason})


@server.tool()
def act_skip(role_key: str) -> dict:
    """Propose doing nothing today."""
    return _act(role_key, {"type": "skip"})


@server.tool()
def inspect_damage(role_key: str) -> dict:
    """Your home condition and repair need."""
    return _lookup(role_key, "inspect_damage")


@server.tool()
def assess_loan_risk(role_key: str, target: str) -> dict:
    """That agent's record for a lending decision."""
    return _lookup(role_key, "assess_loan_risk", {"target": target})


@server.tool()
def assess_property_roi(role_key: str, price_cents: int = 0,
                        weekly_rent_cents: int = 0) -> dict:
    """Rent yield / payback for a property price."""
    return _lookup(role_key, "assess_property_roi",
                   {"price_cents": price_cents,
                    "weekly_rent_cents": weekly_rent_cents})


def _simple(kind):
    def tool(role_key: str, target: str = "", amount_cents: int = 0,
             item: str = "", quantity: int = 1, property_id: int = 0,
             price_cents: int = 0, request_id: int = 0,
             offer_kind: str = "gift", due_day: int = 0) -> dict:
        action = {"type": kind}
        if target: action["target"] = target
        if amount_cents: action["amount_cents"] = amount_cents
        if item: action["item"] = item
        if quantity != 1: action["quantity"] = quantity
        if property_id: action["property_id"] = property_id
        if price_cents: action["price_cents"] = price_cents
        if request_id: action["request_id"] = request_id
        if kind == "make_offer": action["offer_kind"] = offer_kind
        if due_day: action["due_day"] = due_day
        return _act(role_key, action)
    tool.__name__ = f"act_{kind}"
    tool.__doc__ = f"Propose {kind}. Returns the Action; the engine applies it."
    return server.tool()(tool)


act_work = _simple("work")
act_repair = _simple("repair")
act_lend = _simple("lend")
act_repay = _simple("repay")
act_make_offer = _simple("make_offer")
act_steal = _simple("steal")
act_buy_property = _simple("buy_property")
act_sell_property = _simple("sell_property")
act_set_rent = _simple("set_rent")
act_evict = _simple("evict")
act_set_price = _simple("set_price")
act_attack = _simple("attack")
act_kill = _simple("kill")
act_investigate = _simple("investigate")
act_arrest = _simple("arrest")


def _not_built(kind: str) -> dict:
    """Shared answer for the tools we deliberately do not register."""
    return stubbed_action(kind).model_dump(mode="json")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Mohalla MCP server.")
    parser.add_argument("--real", action="store_true",
                        help="Bind the real engine v0 instead of the fake world.")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--transport", choices=["stdio", "streamable-http"],
                        default="stdio")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args(argv)
    if args.real:
        from agents.adapter import RealWorldAdapter
        from world.world import World

        bind_adapter(RealWorldAdapter(World(seed=args.seed)))
    else:
        bind_adapter(FakeWorld(seed=args.seed))
    kwargs = {"transport": args.transport}
    if args.transport == "streamable-http":
        kwargs["port"] = args.port
    server.run(**kwargs)


if __name__ == "__main__":
    main()
