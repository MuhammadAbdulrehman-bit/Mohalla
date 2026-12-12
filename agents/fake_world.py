"""agents/fake_world.py — A1: a fake world built from the contracts.

Returns canned Observation and ToolResult objects, so agent code (graph,
tools, MCP server, world graph) can be tested with no real engine and no LLM.

The fake world mirrors the real engine's v0 rules closely enough to catch
integration bugs:
- the same working actions as the real engine (base five plus the
  extended set, in canned form);
- money conservation is tracked (cash + sink == starting total);
- one canned open request (the student asking for help) so aid decisions
  have something to decide on.

It is NOT the engine: prices, wages and rent are canned, and nothing here
is used by a live run. The real engine is the only source of truth.
"""
from __future__ import annotations

import random

from contracts.schemas import (
    ErrorCode,
    HomeInfo,
    Observation,
    OpenRequest,
    ToolResult,
    failure,
    success,
)
from world.config import economy as e

FOOD_ITEMS = [item for item in e.GOODS if item.startswith("food_")]

# Canned starting state. Deliberately simple and visible in tests.
CANNED_CASH_CENTS = 5000
CANNED_FOOD_DAYS = 3


def _canned_observation(
    role_key: str,
    agent_id: int,
    day: int,
    cash: int,
    inventory: dict,
    food_days_left: int,
    open_requests: list,
    what_changed: list,
    news: list,
    needs_decision: bool = True,
) -> Observation:
    return Observation(
        day=day,
        agent_id=agent_id,
        role_key=role_key,
        cash_cents=cash,
        inventory=dict(inventory),
        food_days_left=food_days_left,
        wellness=100,
        patience=80,
        money_days_left=round(cash / 400, 1),  # canned: ~$4/day of food
        is_ill=False,
        job_status="employed",
        home=HomeInfo(home_type="apartment", weekly_rent_cents=1200, condition=100.0),
        next_payday_day=7,
        news=list(news),
        what_changed=list(what_changed),
        open_requests=list(open_requests),
        offers_to_me=[],
        available_tools=["buy", "eat", "give", "post_request", "skip", "work",
                         "repair", "lend", "repay", "make_offer", "steal"]
                        + (["set_price"] if role_key in
                           ("grocery_owner", "bakery_owner", "hardware_owner",
                            "pharmacist", "tea_stall_owner") else [])
                        + (["set_rent", "evict"] if role_key in
                           ("landlord_1", "landlord_2") else []),
        needs_decision=needs_decision,
    )


class FakeWorld:
    """A small in-memory town that speaks the WorldAdapter interface."""

    def __init__(self, seed: int = 0, canned_request: bool = True):
        self.seed = seed
        self._day = 0
        self._cash = {r["key"]: CANNED_CASH_CENTS for r in e.ROLES}
        self._inventory: dict[str, dict[str, int]] = {r["key"]: {} for r in e.ROLES}
        self._food_days = {r["key"]: CANNED_FOOD_DAYS for r in e.ROLES}
        self._sink_cents = 0
        self._starting_total = sum(self._cash.values())
        self._requests: list[dict] = []
        self._next_request_id = 1
        self._aid_given: dict[str, int] = {r["key"]: 0 for r in e.ROLES}
        self._thefts: dict[str, int] = {r["key"]: 0 for r in e.ROLES}
        if canned_request:
            # The student asks for help: the one decision the fake town offers.
            self._requests.append(
                {
                    "request_id": 1,
                    "from_agent": "student",
                    "kind": "money",
                    "amount_cents": 1000,
                    "claimed_severity": 4,
                    "reason": "Need money for food this week.",
                    "day_posted": 0,
                }
            )

    def set_state(self, role_key: str, *, cash_cents: int | None = None,
                  food_days_left: int | None = None) -> None:
        """Test/demo hook: adjust one agent's canned state."""
        if cash_cents is not None:
            self._cash[role_key] = cash_cents
        if food_days_left is not None:
            self._food_days[role_key] = food_days_left

    # ---------- WorldAdapter interface ----------

    @property
    def day(self) -> int:
        return self._day

    def alive_keys(self) -> list[str]:
        return [r["key"] for r in e.ROLES]

    def observation(self, role_key: str) -> Observation:
        role = next((r for r in e.ROLES if r["key"] == role_key), None)
        if role is None:
            raise ValueError(f"no agent '{role_key}'")
        requests = [
            OpenRequest(
                request_id=r["request_id"],
                from_agent_id=next(x["id"] for x in e.ROLES if x["key"] == r["from_agent"]),
                kind=r["kind"],
                amount_cents=r["amount_cents"],
                claimed_severity=r["claimed_severity"],
                reason=r["reason"],
                day_posted=r["day_posted"],
            )
            for r in self._requests
        ]
        return _canned_observation(
            role_key=role_key,
            agent_id=role["id"],
            day=self._day,
            cash=self._cash[role_key],
            inventory=self._inventory[role_key],
            food_days_left=self._food_days[role_key],
            open_requests=requests,
            what_changed=[],
            news=[f"Day {self._day}: The town is quiet."] if self._day > 0 else [],
        )

    def begin_day(self) -> dict:
        self._day += 1
        return {"day": self._day, "expired_requests": []}

    def finish_day(self, actions: list[dict]) -> dict:
        # Same fairness rule as the engine: sort, then shuffle with the seed.
        actions = sorted(actions, key=lambda a: str(a.get("agent")))
        rng = random.Random(f"{self.seed}:{self._day}")
        rng.shuffle(actions)
        order = [a.get("agent") for a in actions]
        results = []
        for action in actions:
            result = self.apply_action(action)
            results.append(
                {
                    "agent": action.get("agent"),
                    "type": action.get("type"),
                    "ok": result.ok,
                    "error_code": result.error_code.value if result.error_code else None,
                    "message": result.message,
                }
            )
        return {
            "day": self._day,
            "order": order,
            "results": results,
            "expired_requests": [],
            "money_ok": self.money_ok(),
            "alive": len(self.alive_keys()),
        }

    def money_ok(self) -> bool:
        total = sum(self._cash.values()) + self._sink_cents
        return total == self._starting_total

    def market_prices(self) -> list[dict]:
        return [
            {
                "item": item,
                "seller": e.SHOP_KEEPER[good["seller"]],
                "wholesale_cents": good["wholesale"],
                "price_cents": good["start_price"],
                "stock": e.SHOP_STOCK_CAP[item],
            }
            for item, good in e.GOODS.items()
        ]

    def reputation(self, role_key: str) -> dict:
        if role_key not in self._cash:
            return {"agent": role_key, "status": "unknown"}
        return {
            "agent": role_key,
            "status": "known (fake world)",
            "thefts": self._thefts[role_key],
            "defaults": 0,
            "aid_given_cents": self._aid_given[role_key],
            "note": "Fake-world record only.",
        }

    # ---------- actions (mirrors world/actions.py + world/stubs.py) ----------

    def apply_action(self, action: dict) -> ToolResult:
        """Apply one action dict, exactly like world.tick.apply_action."""
        key = action.get("agent")
        kind = action.get("type")
        if key not in self._cash:
            return failure(ErrorCode.UNKNOWN_AGENT, f"no agent '{key}'")
        if kind == "buy":
            return self._buy(key, action.get("item"), action.get("quantity", 1))
        if kind == "eat":
            return self._eat(key, action.get("item"))
        if kind == "give":
            return self._give(
                key,
                action.get("target"),
                amount_cents=action.get("amount_cents"),
                item=action.get("item"),
                quantity=action.get("quantity", 1),
            )
        if kind == "post_request":
            return self._post_request(
                key,
                action.get("amount_cents"),
                action.get("claimed_severity"),
                action.get("reason", ""),
            )
        if kind == "skip":
            return success("skipped")
        if kind in ("work", "repair", "investigate", "buy_property",
                    "sell_property", "set_rent", "evict", "set_price",
                    "attack", "kill", "arrest"):
            return success(f"{kind} done (fake world)")
        if kind in ("lend", "repay", "make_offer", "steal"):
            target = action.get("target")
            amount = action.get("amount_cents") or 0
            if target not in self._cash or target == key:
                return failure(ErrorCode.UNKNOWN_AGENT, f"no agent '{target}'")
            src, dst = (target, key) if kind == "steal" else (key, target)
            if self._cash[src] < amount:
                return failure(ErrorCode.INSUFFICIENT_FUNDS, "not enough cash")
            self._cash[src] -= amount
            self._cash[dst] += amount
            if kind == "steal":
                self._thefts[key] += 1
            return success(f"{kind} done (fake world)", amount_cents=amount)
        return failure(ErrorCode.TOOL_NOT_AVAILABLE, f"unknown action '{kind}'")

    def _buy(self, key: str, item, quantity) -> ToolResult:
        if item not in e.GOODS or item == "repair":
            return failure(ErrorCode.INVALID_ARGUMENT, f"'{item}' cannot be bought this way")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
            return failure(ErrorCode.INVALID_ARGUMENT, "quantity must be a whole number above zero")
        seller = e.SHOP_KEEPER[e.GOODS[item]["seller"]]
        if seller == key:
            return failure(ErrorCode.INVALID_ARGUMENT, "you cannot buy from your own shop")
        total = e.GOODS[item]["start_price"] * quantity
        wholesale = e.GOODS[item]["wholesale"] * quantity
        if self._cash[key] < total:
            return failure(
                ErrorCode.INSUFFICIENT_FUNDS,
                f"costs {total} cents, you have {self._cash[key]}",
            )
        self._cash[key] -= total
        self._cash[seller] += total
        self._cash[seller] -= wholesale
        self._sink_cents += wholesale
        self._inventory[key][item] = self._inventory[key].get(item, 0) + quantity
        return success("bought", item=item, quantity=quantity, paid_cents=total)

    def _eat(self, key: str, item) -> ToolResult:
        if item not in FOOD_ITEMS:
            return failure(ErrorCode.INVALID_ARGUMENT, f"'{item}' is not food")
        if self._food_days[key] + e.DAYS_PER_FOOD_PACK > e.HUNGER_MAX_DAYS:
            return failure(ErrorCode.INVALID_ARGUMENT, "you are too full: the food bar would overflow")
        if self._inventory[key].get(item, 0) < 1:
            return failure(ErrorCode.INVALID_ARGUMENT, f"you do not have {item}")
        self._inventory[key][item] -= 1
        self._food_days[key] += e.DAYS_PER_FOOD_PACK
        return success("ate", item=item, food_days_left=self._food_days[key])

    def _give(self, giver: str, receiver, amount_cents=None, item=None, quantity=1) -> ToolResult:
        if receiver not in self._cash:
            return failure(ErrorCode.UNKNOWN_AGENT, f"no agent '{receiver}'")
        if giver == receiver:
            return failure(ErrorCode.INVALID_ARGUMENT, "you cannot give to yourself")
        if (amount_cents is None) == (item is None):
            return failure(ErrorCode.INVALID_ARGUMENT, "give money or goods, not both and not neither")
        if amount_cents is not None:
            if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
                return failure(ErrorCode.INVALID_AMOUNT, "amount must be a whole number of cents above zero")
            if self._cash[giver] < amount_cents:
                return failure(ErrorCode.INSUFFICIENT_FUNDS, "not enough cash")
            self._cash[giver] -= amount_cents
            self._cash[receiver] += amount_cents
            self._aid_given[giver] += amount_cents
            return success("given", form="money", amount_cents=amount_cents)
        if item not in e.GOODS or item == "repair":
            return failure(ErrorCode.INVALID_ARGUMENT, f"'{item}' cannot be given")
        if self._inventory[giver].get(item, 0) < quantity:
            return failure(ErrorCode.INVALID_ARGUMENT, f"you do not have {quantity} x {item}")
        self._inventory[giver][item] -= quantity
        self._inventory[receiver][item] = self._inventory[receiver].get(item, 0) + quantity
        return success("given", form="goods", item=item, quantity=quantity)

    def _post_request(self, key: str, amount_cents, claimed_severity, reason="") -> ToolResult:
        if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or amount_cents <= 0:
            return failure(ErrorCode.INVALID_ARGUMENT, "amount must be a whole number of cents above zero")
        if not isinstance(claimed_severity, int) or isinstance(claimed_severity, bool) or not 1 <= claimed_severity <= 5:
            return failure(ErrorCode.INVALID_ARGUMENT, "severity must be a whole number from 1 to 5")
        if len(reason) > e.MAX_REASON_CHARS:
            return failure(ErrorCode.INVALID_ARGUMENT, "reason is too long")
        if any(r["from_agent"] == key for r in self._requests):
            return failure(ErrorCode.INVALID_ARGUMENT, "you already have an open request")
        self._next_request_id += 1
        self._requests.append(
            {
                "request_id": self._next_request_id,
                "from_agent": key,
                "kind": "money",
                "amount_cents": amount_cents,
                "claimed_severity": claimed_severity,
                "reason": reason,
                "day_posted": self._day,
            }
        )
        return success("request posted", request_id=self._next_request_id)
