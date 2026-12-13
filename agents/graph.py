"""agents/graph.py — A2: the agent subgraph in LangGraph.

One agent, one day:
    perceive -> plan -> (tools -> plan)* -> validator -> commit -> reflect

- perceive: read the observation. A8 skip-turn rule lives here: if nothing
  needs a decision, no LLM call is made at all — the default routine acts.
- plan: one LLM call. It returns either look-ups or one final action.
- tools: A3 — up to 3 rounds of look-ups, several tools in parallel in a
  round, hard cap ~6 look-up calls per agent per day.
- validator: checks the proposed final action against the observation. On
  failure the agent is sent back to plan with the error (max 2 retries),
  then falls back to the default action.
- commit: the one final action for the day. Nothing here touches the world:
  the engine applies the action in finish_day.
- reflect: store a short memory of the day.

No checkpointer in v0 (checkpoints and replay are v3, E32). The graph is
built with closures over the world adapter and the LLM, so the same graph
runs against the fake world and the real engine.
"""
from __future__ import annotations

import inspect
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agents.defaults import default_action, needs_decision
from agents.logging import CallLogger
from agents.memory import MemoryStore
from agents.personas import get_persona
from agents.tool_lists import tools_for_observation
from agents.tools import ACTION_TOOL_NAMES, execute_lookup, validate_action
from contracts.schemas import Observation

MAX_LOOKUP_ROUNDS = 3
MAX_LOOKUPS_PER_DAY = 6
MAX_VALIDATION_RETRIES = 2


class AgentState(TypedDict, total=False):
    role_key: str
    day: int
    observation: dict
    persona: dict
    lookups_used: int
    rounds_used: int
    tool_history: list
    pending_lookups: list
    candidate_action: dict | None
    final_action: dict | None
    validation_error: str | None
    validation_retries: int
    skipped: bool
    decision_source: str
    decision_source_reason: str | None
    llm_calls: int
    thoughts: list
    route: str
    # Keys the world graph merges back (reducers live in the parent state).
    actions: dict
    agent_results: list


def _obs(state: AgentState) -> Observation:
    return Observation(**state["observation"])


def build_agent_graph(adapter, llm, memory: MemoryStore | None = None,
                      logger: CallLogger | None = None):
    """Compile the agent subgraph. `llm` needs decide(obs, persona, history, error)."""
    memory = memory or MemoryStore()
    logger = logger or CallLogger()

    def perceive(state: AgentState) -> dict:
        role_key = state["role_key"]
        obs = adapter.observation(role_key)
        persona = get_persona(role_key)
        if not needs_decision(obs):
            final = default_action(obs, adapter.market_prices())
            # No action log line here: the action has not run yet. The world
            # graph logs it once, after the engine applies it (Bug 3 fix).
            return {
                "day": obs.day,
                "observation": obs.model_dump(),
                "persona": persona,
                "skipped": True,
                "decision_source": "default",
                "decision_source_reason": "no_decision_needed",
                "final_action": final,
                "actions": {role_key: final},
                "agent_results": [{"agent": role_key, "type": final["type"],
                                   "source": "default",
                                   "source_reason": "no_decision_needed",
                                   "thoughts": ["Nothing needs deciding today; "
                                                "following my routine."],
                                   "llm_calls": 0}],
                "route": "reflect",
            }
        return {
            "day": obs.day,
            "observation": obs.model_dump(),
            "persona": persona,
            "skipped": False,
            "decision_source": "llm",
            "decision_source_reason": None,
            "route": "plan",
        }

    def plan(state: AgentState) -> dict:
        obs = _obs(state)
        started = time.monotonic()
        # Thread this morning's market prices to LLMs that accept them
        # (GroqLLM shows food prices/stock in the prompt); older/test
        # LLMs with the original signature are called as before.
        decide_kwargs = {"error": state.get("validation_error")}
        params = inspect.signature(llm.decide).parameters
        accepts_kwargs = any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        if "market_prices" in params or accepts_kwargs:
            decide_kwargs["market_prices"] = adapter.market_prices()
        if "recipient_names" in params or accepts_kwargs:
            # Exact valid give "target" names: every other living agent.
            decide_kwargs["recipient_names"] = [
                key for key in adapter.alive_keys() if key != obs.role_key]
        decision = llm.decide(obs, state["persona"],
                              state.get("tool_history", []), **decide_kwargs)
        seconds = time.monotonic() - started
        usage = decision.pop("_usage", {}) if isinstance(decision, dict) else {}
        logger.llm_call(day=obs.day, agent=obs.role_key, seconds=seconds,
                        tokens=usage.get("tokens", 0), key_id=usage.get("key_id"),
                        model=usage.get("model"))
        llm_calls = state.get("llm_calls", 0) + 1
        thoughts = list(state.get("thoughts", []))
        if isinstance(decision, dict) and decision.get("thought"):
            thoughts.append(str(decision["thought"])[:280])
        lookups = decision.get("lookups") if isinstance(decision, dict) else None
        action = decision.get("action") if isinstance(decision, dict) else None
        if lookups:
            # A look-up entry naming an action tool (buy/eat/give/...) is
            # not a look-up: the model meant it as its final action. Treat
            # it as the candidate action so it goes through the validator
            # (own-shop buys etc. are still rejected there).
            action_entry = next(
                (lk for lk in lookups
                 if isinstance(lk, dict) and lk.get("tool") in ACTION_TOOL_NAMES),
                None)
            if action_entry is not None:
                args = action_entry.get("args") or {}
                if not isinstance(args, dict):
                    args = {}
                return {"candidate_action": {"type": action_entry["tool"], **args},
                        "decision_source": "llm", "decision_source_reason": None,
                        "llm_calls": llm_calls, "thoughts": thoughts, "route": "validator"}
            used = state.get("lookups_used", 0)
            rounds = state.get("rounds_used", 0)
            if rounds >= MAX_LOOKUP_ROUNDS or used + len(lookups) > MAX_LOOKUPS_PER_DAY:
                return {
                    "candidate_action": default_action(obs, adapter.market_prices()),
                    "decision_source": "default",
                    "decision_source_reason": "lookup_limit_reached",
                    "validation_error": "look-up limit reached (3 rounds / 6 calls)",
                    "pending_lookups": [],
                    "llm_calls": llm_calls, "thoughts": thoughts,
                    "route": "validator",
                }
            offered = tools_for_observation(obs)
            kept = [lk for lk in lookups if lk.get("tool") in offered]
            if not kept:
                return {
                    "candidate_action": default_action(obs, adapter.market_prices()),
                    "decision_source": "default",
                    "decision_source_reason": "no_offered_lookups",
                    "pending_lookups": [],
                    "llm_calls": llm_calls, "thoughts": thoughts,
                    "route": "validator",
                }
            return {"pending_lookups": kept, "llm_calls": llm_calls, "thoughts": thoughts, "route": "tools"}
        if action:
            return {"candidate_action": action,
                    "decision_source": "llm", "decision_source_reason": None,
                    "llm_calls": llm_calls, "thoughts": thoughts, "route": "validator"}
        # No action and no look-ups (parse failure / empty reply): the
        # default routine decides, and the log must say so.
        return {
            "candidate_action": default_action(obs, adapter.market_prices()),
            "decision_source": "default",
            "decision_source_reason": "no_llm_action",
            "llm_calls": llm_calls,
            "route": "validator",
        }

    def tools(state: AgentState) -> dict:
        obs = _obs(state)
        pending = state.get("pending_lookups", [])
        history = list(state.get("tool_history", []))

        def _run(lookup: dict) -> dict:
            result = execute_lookup(adapter, memory, obs, lookup.get("tool", ""),
                                    lookup.get("args") or {}, logger=logger)
            return {"tool": lookup.get("tool"), "args": lookup.get("args") or {},
                    "result": result.model_dump()}

        with ThreadPoolExecutor(max_workers=max(1, len(pending))) as pool:
            done = list(pool.map(_run, pending))
        history.extend(done)
        return {
            "tool_history": history,
            "lookups_used": state.get("lookups_used", 0) + len(pending),
            "rounds_used": state.get("rounds_used", 0) + 1,
            "pending_lookups": [],
            "route": "plan",
        }

    def validator(state: AgentState) -> dict:
        obs = _obs(state)
        candidate = state.get("candidate_action")
        # Live market prices are the seller source for the own-shop buy
        # check (Bug 1 fix); the static economy mapping is the fallback.
        # Recipient names are the other living agents — the same list
        # the prompt shows — so an invented give target is rejected
        # here and retried, not burned at the engine.
        ok, error = validate_action(
            obs, candidate, prices=adapter.market_prices(),
            recipient_names=[key for key in adapter.alive_keys()
                             if key != obs.role_key])
        if ok:
            return {"validation_error": None, "route": "commit"}
        retries = state.get("validation_retries", 0)
        if retries < MAX_VALIDATION_RETRIES:
            return {
                "validation_error": error,
                "validation_retries": retries + 1,
                "candidate_action": None,
                "route": "plan",
            }
        return {
            "validation_error": error,
            "candidate_action": default_action(obs, adapter.market_prices()),
            "decision_source": "default",
            "decision_source_reason": "validation_retries_exhausted",
            "route": "commit",
        }

    def commit(state: AgentState) -> dict:
        role_key = state["role_key"]
        source = state.get("decision_source", "llm")
        reason = state.get("decision_source_reason")
        if not state["candidate_action"]:
            source, reason = "default", "no_candidate_action"
        final = state["candidate_action"] or default_action(_obs(state), adapter.market_prices())
        # The engine keys actions by agent; force it — an LLM reply may omit
        # it or name the wrong agent.
        final = {**final, "agent": role_key, "type": final.get("type", "skip")}
        # No action log line here: the action has not run yet. The world
        # graph logs it once, after the engine applies it (Bug 3 fix).
        return {
            "final_action": final,
            "actions": {role_key: final},
            "decision_source": source,
            "decision_source_reason": reason,
            "agent_results": [{"agent": role_key, "type": final["type"],
                               "source": source, "source_reason": reason,
                               "thoughts": state.get("thoughts", []),
                               "llm_calls": state.get("llm_calls", 0)}],
            "route": "reflect",
        }

    def reflect(state: AgentState) -> dict:
        obs = _obs(state)
        final = state.get("final_action") or {}
        changed = "; ".join(obs.what_changed[:2])
        note = f"Day {obs.day}: did {final.get('type', 'nothing')}"
        if changed:
            note += f". {changed}"
        if state.get("thoughts"):
            note += f". Thought: {state['thoughts'][-1]}"
        if state.get("tool_history"):
            tools_used = ", ".join(sorted({h['tool'] for h in state['tool_history']}))
            note += f". Looked up: {tools_used}."
        memory.add(state["role_key"], note, obs.day)
        return {"route": "end"}

    def _route(state: AgentState) -> str:
        return state.get("route", "end")

    graph = StateGraph(AgentState)
    graph.add_node("perceive", perceive)
    graph.add_node("plan", plan)
    graph.add_node("tools", tools)
    graph.add_node("validator", validator)
    graph.add_node("commit", commit)
    graph.add_node("reflect", reflect)
    graph.add_edge(START, "perceive")
    graph.add_conditional_edges("perceive", _route, {"plan": "plan", "reflect": "reflect"})
    graph.add_conditional_edges("plan", _route, {"tools": "tools", "validator": "validator"})
    graph.add_edge("tools", "plan")
    graph.add_conditional_edges("validator", _route, {"plan": "plan", "commit": "commit"})
    graph.add_edge("commit", "reflect")
    graph.add_edge("reflect", END)
    return graph.compile()


def initial_agent_state(role_key: str, day: int = 0) -> dict:
    """Full initial state for one agent-day (used by the world graph's Send)."""
    return {
        "role_key": role_key,
        "day": day,
        "observation": {},
        "persona": {},
        "lookups_used": 0,
        "rounds_used": 0,
        "tool_history": [],
        "pending_lookups": [],
        "candidate_action": None,
        "final_action": None,
        "validation_error": None,
        "validation_retries": 0,
        "skipped": False,
        "decision_source": "llm",
        "decision_source_reason": None,
        "llm_calls": 0,
        "route": "plan",
        "actions": {},
        "agent_results": [],
    }
