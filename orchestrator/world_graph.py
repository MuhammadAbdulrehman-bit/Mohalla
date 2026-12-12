"""orchestrator/world_graph.py — A10: the world graph in LangGraph.

One day:
    begin_day -> agents_act (parallel, Send API) -> engine_resolve -> end_day

- begin_day: the engine's morning (wages, rent, hunger, restock, expiry).
  Agents decide AFTER this, from the fresh observation.
- agents_act: one Send per living agent into the agent subgraph. Agents run
  in parallel; they only *propose* actions, so the order their calls finish
  in cannot change the outcome.
- engine_resolve: the engine applies the day's actions in its saved random
  order (finish_day) and runs the money check.
- end_day: log the day's summary.

The graph runs ONE day per invoke. orchestrator/run.py loops it for N days.
This respects the engine's begin_day / finish_day split (world/tick.py)
instead of the old all-in-one run_day.
"""
from __future__ import annotations

import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from agents.graph import build_agent_graph, initial_agent_state


class WorldDayState(TypedDict, total=False):
    # "day" needs a reducer (last wins — every agent reports the same day)
    # because 20 parallel agent subgraphs all write it back at once.
    day: Annotated[int, lambda a, b: b]
    actions: Annotated[dict, lambda a, b: {**a, **b}]
    agent_results: Annotated[list, operator.add]
    order: list
    results: list
    money_ok: bool
    alive: int
    expired_requests: list


def build_world_graph(adapter, llm, memory=None, logger=None):
    """Compile the one-day world graph over an agent subgraph."""
    agent_graph = build_agent_graph(adapter, llm, memory=memory, logger=logger)

    def begin_day(state: WorldDayState) -> dict:
        morning = adapter.begin_day()
        return {"day": morning["day"], "expired_requests": morning.get("expired_requests", [])}

    def fan_out(state: WorldDayState):
        """One Send per living agent, into the agent subgraph."""
        return [
            Send("agent", initial_agent_state(role_key, day=state["day"]))
            for role_key in adapter.alive_keys()
        ]

    def engine_resolve(state: WorldDayState) -> dict:
        actions = [state["actions"][key] for key in sorted(state.get("actions", {}))]
        # max_give for give lines must be the limit that applied that
        # morning, from pre-action state: capture it now, before
        # finish_day moves any money (afterwards the giver's cash, and
        # so the limit, has already changed). Logging only; a failed
        # read logs None and never breaks the run.
        max_give_by_agent: dict = {}
        if logger is not None:
            from agents.tools import max_give_cents
            for action in actions:
                if action.get("type") != "give":
                    continue
                try:
                    morning_obs = adapter.observation(action.get("agent"))
                    max_give_by_agent[action.get("agent")] = max_give_cents(
                        morning_obs, adapter.market_prices())
                except Exception:
                    max_give_by_agent[action.get("agent")] = None
        summary = adapter.finish_day(actions)
        # Bug 3 fix: log each action ONCE, here, after the engine ran it,
        # joining the engine result (ok / error_code / message) with the
        # original action dict so the full arguments are kept. This is the
        # only place action lines are written — the agent graph no longer
        # logs actions before the engine runs them, so ok is never None.
        # Skip-turn default actions reach here through state["actions"] too,
        # so they get a real result line the same way.
        if logger is not None:
            by_agent = {a.get("agent"): a for a in actions}
            source_by_agent = {r.get("agent"): r
                               for r in state.get("agent_results", [])}
            for result in summary.get("results", []):
                action = by_agent.get(result.get("agent")) or {
                    "agent": result.get("agent"), "type": result.get("type")}
                # State AFTER the engine ran the action, read back through
                # the adapter's observation (read-only; no engine edit).
                # Logging must never break a run, so a failed read (e.g.
                # a dead agent) logs None instead of raising.
                hunger = cash_cents = None
                food_owned: dict = {}
                try:
                    obs = adapter.observation(result.get("agent"))
                    hunger = obs.food_days_left
                    cash_cents = obs.cash_cents
                    food_owned = {
                        item: qty for item, qty in obs.inventory.items()
                        if item.startswith("food_") and qty > 0
                    }
                except Exception:
                    pass
                logger.action(day=summary.get("day", state["day"]),
                              agent=result.get("agent"), action=action,
                              ok=result.get("ok"),
                              error_code=result.get("error_code"),
                              message=result.get("message", ""),
                              hunger=hunger, cash_cents=cash_cents,
                              food_owned=food_owned,
                              decision_source=source_by_agent.get(
                                  result.get("agent"), {}).get("source"),
                              decision_source_reason=source_by_agent.get(
                                  result.get("agent"), {}).get("source_reason"),
                              max_give_cents=max_give_by_agent.get(
                                  result.get("agent")))
        return {
            "order": summary.get("order", []),
            "results": summary.get("results", []),
            "money_ok": summary.get("money_ok", False),
            "alive": summary.get("alive", 0),
        }

    def end_day(state: WorldDayState) -> dict:
        if logger is not None:
            logger.log({
                "kind": "day_end", "day": state["day"], "agent": None,
                "tool": None, "arguments": {},
                "result": {"money_ok": state.get("money_ok"),
                           "actions": len(state.get("results", [])),
                           "alive": state.get("alive")},
                "tokens": 0, "seconds": 0.0, "key_used": None,
            })
        return {}

    graph = StateGraph(WorldDayState)
    graph.add_node("begin_day", begin_day)
    graph.add_node("agent", agent_graph)
    graph.add_node("engine_resolve", engine_resolve)
    graph.add_node("end_day", end_day)
    graph.add_edge(START, "begin_day")
    graph.add_conditional_edges("begin_day", fan_out, {"agent": "agent"})
    graph.add_edge("agent", "engine_resolve")
    graph.add_edge("engine_resolve", "end_day")
    graph.add_edge("end_day", END)
    return graph.compile()


def run_days(adapter, llm, days: int, memory=None, logger=None) -> list[dict]:
    """Run N simulated days. Returns one summary per day.

    Each day is one world-graph invoke (begin_day -> agents -> resolve).
    """
    graph = build_world_graph(adapter, llm, memory=memory, logger=logger)
    summaries = []
    for _ in range(days):
        state = graph.invoke({"day": adapter.day, "actions": {}, "agent_results": []})
        summaries.append({
            "day": state["day"],
            "order": state.get("order", []),
            "results": state.get("results", []),
            "money_ok": state.get("money_ok", False),
            "alive": state.get("alive", 0),
            "agent_results": state.get("agent_results", []),
        })
    return summaries
