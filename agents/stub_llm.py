"""agents/stub_llm.py — a deterministic stand-in for the Groq LLM.

Used by every test and by the A11 stub integration run. It speaks the same
decide() interface as orchestrator.llm.GroqLLM, so swapping the real LLM in
(A12) changes no other code:

    decide(observation, persona, tool_history, error=None) -> dict

The returned dict is either {"lookups": [{tool, args}, ...]} or
{"action": {agent, type, ...}}.

Behaviour (deliberately simple, mirrors world/autopilot.py):
- a validator error -> skip (never loop on a bad action);
- hungry -> eat food in hand, else buy the cheapest affordable food,
  else post a request if truly short;
- an open request from someone else, a generous persona, and a safe
  donation -> first do one look-up round (compute_safe_donation), then give;
- otherwise -> skip.

No randomness, no network, no keys.
"""
from __future__ import annotations

from contracts.schemas import Observation
from world.actions import FOOD_ITEMS


class StubLLM:
    """Rule-based decision maker with the GroqLLM interface."""

    def __init__(self):
        self.calls = 0
        self.calls_by_agent: dict[str, int] = {}

    def decide(self, obs: Observation, persona: dict, tool_history: list[dict],
               error: str | None = None, market_prices: list | None = None,
               recipient_names: list | None = None) -> dict:
        self.calls += 1
        self.calls_by_agent[obs.role_key] = self.calls_by_agent.get(obs.role_key, 0) + 1
        key = obs.role_key

        if error:
            return {"action": {"agent": key, "type": "skip"},
                    "thought": "That did not work; I will do nothing today."}

        # Hungry: food first.
        if obs.food_days_left <= 3:
            edible = [i for i in FOOD_ITEMS if obs.inventory.get(i, 0) > 0
                      and obs.food_days_left + 3 <= 9]
            if edible:
                return {"action": {"agent": key, "type": "eat", "item": sorted(edible)[0]},
                        "thought": "Food is running low; I should eat what I have."}
            if obs.cash_cents >= 400:
                # Never buy from your own shop (the engine rejects it).
                from world.config import economy as e

                item = next(
                    (i for i in FOOD_ITEMS
                     if e.SHOP_KEEPER[e.GOODS[i]["seller"]] != key),
                    "food_grocery",
                )
                return {"action": {"agent": key, "type": "buy", "item": item, "quantity": 1},
                        "thought": "Food is running low and I can afford a pack."}
            if not any(r.from_agent_id == obs.agent_id for r in obs.open_requests):
                return {"action": {"agent": key, "type": "post_request",
                                   "amount_cents": 1000, "claimed_severity": 3,
                                   "reason": "Short of food money this week."},
                        "thought": "I cannot afford food; I need to ask for help."}
            return {"action": {"agent": key, "type": "skip"},
                    "thought": "I already asked for help; I will wait."}

        # Someone asked for help: look once, then give if it is safe.
        others_requests = [r for r in obs.open_requests if r.from_agent_id != obs.agent_id]
        if others_requests and persona.get("generosity", 0.5) >= 0.5:
            if not tool_history:
                amount = min(500, others_requests[0].amount_cents)
                return {"lookups": [{"tool": "compute_safe_donation",
                                     "args": {"amount_cents": amount}}],
                        "thought": "Someone asked for help; let me check what I can safely give."}
            result = tool_history[-1].get("result", {})
            if result.get("data", {}).get("affordable"):
                target_key = next(
                    (r["key"] for r in _roles() if r["id"] == others_requests[0].from_agent_id),
                    None,
                )
                if target_key:
                    return {"action": {"agent": key, "type": "give",
                                       "target": target_key,
                                       "amount_cents": min(500, others_requests[0].amount_cents)},
                            "thought": "Someone asked for help and I can afford to give."}
        return {"action": {"agent": key, "type": "skip"},
                "thought": "Things are fine today; nothing needs doing."}


def _roles():
    from world.config import economy as e

    return e.ROLES
