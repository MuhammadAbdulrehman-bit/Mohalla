"""
contracts/schemas.py - the shared data shapes for Mohalla.
DRAFT: all three teammates must agree before changing anything here.
Money is always whole cents (int).
"""
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class ErrorCode(str, Enum):
    """Why an action failed. Agents read this to understand what went wrong."""
    INSUFFICIENT_FUNDS = "insufficient_funds"
    INVALID_AMOUNT = "invalid_amount"          # zero, negative, or not whole cents
    UNKNOWN_AGENT = "unknown_agent"
    AGENT_UNAVAILABLE = "agent_unavailable"    # dead, arrested, or left town
    TOOL_NOT_AVAILABLE = "tool_not_available"  # not offered to this agent today
    NOT_OWNER = "not_owner"                    # acting on something you do not own
    OUT_OF_STOCK = "out_of_stock"
    PRICE_OUT_OF_RANGE = "price_out_of_range"  # outside the typo limits
    ALREADY_ACTED_TODAY = "already_acted_today"
    INVALID_ARGUMENT = "invalid_argument"      # anything else malformed
    NOT_IMPLEMENTED = "not_implemented"        # the action exists in the contract but is not built yet


class ToolResult(BaseModel):
    """What EVERY engine function returns."""
    ok: bool
    error_code: Optional[ErrorCode] = None
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


def success(message: str = "", **data: Any) -> ToolResult:
    return ToolResult(ok=True, message=message, data=data)


def failure(code: ErrorCode, message: str = "") -> ToolResult:
    return ToolResult(ok=False, error_code=code, message=message)

    # ---------- Observation: what ONE agent sees today ----------

class OpenRequest(BaseModel):
    """A request for help on the shared board. Anyone can read these."""
    request_id: int
    from_agent_id: int
    kind: str                       # "money" or "goods"
    amount_cents: int = 0           # for money requests
    claimed_severity: int = 1       # 1 to 5. CLAIMED, so it can be exaggerated
    reason: str = ""                # short text, for logging only
    day_posted: int


class OfferToMe(BaseModel):
    """An offer made directly to this agent (a gift or a loan)."""
    offer_id: int
    from_agent_id: int
    kind: str                       # "gift" or "loan"
    amount_cents: int
    due_day: Optional[int] = None   # only for loans


class HomeInfo(BaseModel):
    home_type: str                  # "apartment", "house", or "homeless"
    weekly_rent_cents: int = 0
    condition: float = 100.0


class Observation(BaseModel):
    """The ONLY thing an agent sees each day."""
    day: int
    agent_id: int
    role_key: str                   # for example "nurse"

    # Own state (private, only this agent sees it)
    cash_cents: int
    inventory: dict[str, int] = Field(default_factory=dict)   # for example {"food_pack": 2}
    food_days_left: int             # hunger: 0 to 9
    wellness: int                   # 0 to 100
    patience: int                   # 0 to 100
    money_days_left: float          # days of money left: cash, rent due, food cost
    is_ill: bool = False
    job_status: str = "employed"    # "employed", "locked_out", or "none"
    home: HomeInfo
    next_payday_day: int

    # What is happening around
    news: list[str] = Field(default_factory=list)            # public news, same for everyone
    what_changed: list[str] = Field(default_factory=list)    # changes since yesterday
    open_requests: list[OpenRequest] = Field(default_factory=list)
    offers_to_me: list[OfferToMe] = Field(default_factory=list)

    # Control
    available_tools: list[str] = Field(default_factory=list) # built by the engine from role and state
    needs_decision: bool = True     # False means skip the LLM call and use the default routine

    # ---------- Action: the ONE thing an agent commits per day ----------

class ActionType(str, Enum):
    SKIP = "skip"                       # do nothing today
    # Daily life
    WORK = "work"
    BUY = "buy"
    EAT = "eat"
    REPAIR = "repair"
    # Helping each other
    GIVE = "give"
    LEND = "lend"
    REPAY = "repay"
    POST_REQUEST = "post_request"
    MAKE_OFFER = "make_offer"
    # Property
    BUY_PROPERTY = "buy_property"
    SELL_PROPERTY = "sell_property"
    SET_RENT = "set_rent"               # landlords
    EVICT = "evict"                     # landlords
    # Shops
    SET_PRICE = "set_price"             # shopkeepers
    # Crime and violence (violence is state-gated)
    STEAL = "steal"
    ATTACK = "attack"
    KILL = "kill"
    # Police only
    INVESTIGATE = "investigate"
    ARREST = "arrest"


class Action(BaseModel):
    """One agent's final action for the day. Fill only the fields that type needs."""
    agent_id: int
    type: ActionType

    target_agent_id: Optional[int] = None   # give, lend, steal, attack, arrest...
    amount_cents: Optional[int] = None      # give, lend, repay, post_request
    item: Optional[str] = None              # buy, repair, steal (for example "food_grocery")
    quantity: int = 1
    due_day: Optional[int] = None           # lend
    property_id: Optional[int] = None       # buy_property, sell_property, set_rent, evict
    price_cents: Optional[int] = None       # set_price, sell_property, set_rent
    request_id: Optional[int] = None        # make_offer in reply to a request
    offer_kind: Optional[str] = None        # make_offer: "gift" or "loan"
    claimed_severity: Optional[int] = None  # post_request: 1 to 5 (a CLAIM)
    reason: str = ""                        # short text, for logging only

# ---------- API output: what the dashboard may READ ----------
# The dashboard is an observer, so it sees everything. It cannot change anything.

class AgentStatus(str, Enum):
    ALIVE = "alive"
    ARRESTED = "arrested"
    DEAD = "dead"
    LEFT_TOWN = "left_town"        # exodus


class AgentSnapshot(BaseModel):
    agent_id: int
    role_key: str
    name: str
    status: AgentStatus
    cash_cents: int
    food_days_left: int
    wellness: int
    patience: int
    is_ill: bool = False
    job_status: str = "employed"
    home_type: str = "apartment"      # "apartment", "house", or "homeless"
    properties_owned: int = 0
    weekly_income_cents: int = 0  # wage/allowance/pension per week; 0 = shop/rent income
    cause_of_exit: str | None = None  # disease / violence / exodus, once gone
    persona_tag: str = ""             # for example "generous"; filled by the agents person


class PriceSnapshot(BaseModel):
    item: str                         # for example "food_grocery"
    seller_role_key: str
    wholesale_cents: int
    price_cents: int
    stock: Optional[int] = None       # None means unlimited


class MoneyCheck(BaseModel):
    """The conservation check made visible. Total should never change."""
    total_cents: int
    source_cents: int
    sink_cents: int
    ok: bool                          # False means a bug: money appeared or vanished


class TownSnapshot(BaseModel):
    """GET /state: the whole town at one moment."""
    day: int
    running: bool
    agents: list[AgentSnapshot]
    prices: list[PriceSnapshot]
    money: MoneyCheck
    alive_count: int
    ending_label: Optional[str] = None   # set when the world collapses


class WorldEvent(BaseModel):
    """One thing that happened. Sent on the event stream and kept in the day log."""
    day: int
    kind: str                         # for example "payment", "tool_call", "death", "disaster"
    agent_id: Optional[int] = None
    text: str                         # short human-readable line
    data: dict[str, Any] = Field(default_factory=dict)


class MetricsSnapshot(BaseModel):
    """GET /metrics: numbers for the charts."""
    day: int
    gini: float                       # 0 to 1 wealth inequality
    top_wealth_share: float           # share of wealth held by the richest agents
    alive_count: int
    aid_given_cents: int = 0
    theft_attempts: int = 0
    evictions: int = 0