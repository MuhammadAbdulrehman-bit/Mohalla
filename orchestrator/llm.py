"""orchestrator/llm.py — A6: the Groq key pool and the Groq LLM client.

Design (§12.7): load balancing with rate limits, not CPU scheduling.
- Most-headroom key selection: each call goes to the key with the most room
  left in its 60-second token/request window.
- Priority queue with aging: waiting calls rise in priority the longer they
  wait, so nothing waits forever. Priority 0 is routine, higher is urgent
  (aid decisions, police, event reactions).
- Cooldown on rate-limit errors: the key rests for the wait time in the
  response (or a default + jitter) and its work moves to other keys.
- In-flight limit per key (default 3 calls at once).
- Daily budget per key (default 400,000 tokens — PLACEHOLDER, tune from the
  Groq console; see agents/README.md).
- Every call logs which key served it (as "key_1".."key_4" only), tokens,
  wait time and retries — logged once, by the agent graph's plan() from
  the _usage decide() returns, never inside decide() itself (see the
  Bug 2 fix in agents/README.md). A key VALUE is never logged, stored in a log, or
  printed. Keys come from the environment / .env only.

The pool works gracefully with ZERO keys configured: from_env() returns an
empty pool and GroqLLM raises NoKeysConfigured with a clear message, so
tests and stub runs never need a key.

Rate-limit numbers are PLACEHOLDERs until the real Groq console limits are
read (design §12.7, §19 open question). Override with env:
GROQ_TPM_LIMIT, GROQ_RPM_LIMIT, GROQ_DAILY_BUDGET_TOKENS, GROQ_MAX_IN_FLIGHT.
"""
from __future__ import annotations

import heapq
import os
import random
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

DEFAULT_MODEL = "openai/gpt-oss-120b"
DEFAULT_TPM_LIMIT = 8000       # PLACEHOLDER — read from the Groq console
DEFAULT_RPM_LIMIT = 30         # PLACEHOLDER — read from the Groq console
DEFAULT_DAILY_BUDGET_TOKENS = 400_000  # PLACEHOLDER per key per day
DEFAULT_MAX_IN_FLIGHT = 3
DEFAULT_CALL_TIMEOUT_SECONDS = 60
DEFAULT_COOLDOWN_SECONDS = 30
MAX_RETRIES = 3


class NoKeysConfigured(Exception):
    """No GROQ_API_KEY_1..4 (or GROQ_API_KEY) is set."""


class KeyPoolExhausted(Exception):
    """No key could serve the call within the wait deadline."""


def _is_rate_limit_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "429" in text or "rate limit" in text or "ratelimit" in text


def _is_auth_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "401" in text or "403" in text or "unauthorized" in text or "invalid api key" in text


def _retry_after_seconds(exc: BaseException, default: float = DEFAULT_COOLDOWN_SECONDS) -> float:
    match = re.search(r"retry[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)\s*s", str(exc), re.IGNORECASE)
    wait = float(match.group(1)) if match else default
    return wait + random.uniform(0, 5)  # jitter, so agents do not retry together


class _KeyState:
    """One key. The secret is held here and never appears in repr/logs."""

    def __init__(self, key_id: str, secret: str, tpm_limit: int, rpm_limit: int,
                 daily_budget: int, max_in_flight: int, clock=time.monotonic):
        self.key_id = key_id
        self._secret = secret
        self.tpm_limit = tpm_limit
        self.rpm_limit = rpm_limit
        self.daily_budget = daily_budget
        self.max_in_flight = max_in_flight
        self._clock = clock
        self.tokens_window: deque = deque()   # (time, tokens) in the last 60s
        self.requests_window: deque = deque()  # times in the last 60s
        self.in_flight = 0
        self.cooldown_until = 0.0
        self.daily_tokens = 0

    def __repr__(self) -> str:  # never show the secret
        return f"_KeyState({self.key_id})"

    @property
    def secret(self) -> str:
        return self._secret

    def _prune(self, now: float) -> None:
        while self.tokens_window and self.tokens_window[0][0] <= now - 60:
            self.tokens_window.popleft()
        while self.requests_window and self.requests_window[0] <= now - 60:
            self.requests_window.popleft()

    def tokens_used_60s(self, now: float) -> int:
        self._prune(now)
        return sum(t for _, t in self.tokens_window)

    def requests_used_60s(self, now: float) -> int:
        self._prune(now)
        return len(self.requests_window)

    def headroom_tokens(self, now: float) -> int:
        return self.tpm_limit - self.tokens_used_60s(now)

    def available(self, now: float) -> bool:
        if now < self.cooldown_until:
            return False
        if self.in_flight >= self.max_in_flight:
            return False
        if self.daily_tokens >= self.daily_budget:
            return False
        return self.headroom_tokens(now) > 0 and self.requests_used_60s(now) < self.rpm_limit

    def acquire(self, now: float) -> None:
        self.in_flight += 1
        self.requests_window.append(now)

    def release(self, now: float, tokens: int) -> None:
        self.in_flight = max(0, self.in_flight - 1)
        if tokens:
            self.tokens_window.append((now, tokens))
            self.daily_tokens += tokens

    def cool_down(self, until: float) -> None:
        self.cooldown_until = max(self.cooldown_until, until)


class KeyPool:
    """A pool of Groq keys with most-headroom selection and cooldowns."""

    def __init__(self, secrets: list[str] | None = None, *,
                 tpm_limit: int = DEFAULT_TPM_LIMIT,
                 rpm_limit: int = DEFAULT_RPM_LIMIT,
                 daily_budget: int = DEFAULT_DAILY_BUDGET_TOKENS,
                 max_in_flight: int = DEFAULT_MAX_IN_FLIGHT,
                 clock=time.monotonic):
        secrets = [s for s in (secrets or []) if s]
        self._clock = clock
        self._keys = [
            _KeyState(f"key_{i + 1}", secret, tpm_limit, rpm_limit,
                      daily_budget, max_in_flight, clock=clock)
            for i, secret in enumerate(secrets)
        ]
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._waiters: list = []  # heap of (-effective_priority, arrival, seq)
        self._seq = 0

    # ---------- construction ----------

    @classmethod
    def from_env(cls, env: dict | None = None, **kwargs) -> "KeyPool":
        """Read GROQ_API_KEY_1..4; GROQ_API_KEY counts as key 1 if set."""
        env = os.environ if env is None else env
        secrets = [env.get(f"GROQ_API_KEY_{i}", "") for i in range(1, 5)]
        if not secrets[0] and env.get("GROQ_API_KEY"):
            secrets[0] = env["GROQ_API_KEY"]
        kwargs.setdefault("tpm_limit", int(env.get("GROQ_TPM_LIMIT", DEFAULT_TPM_LIMIT)))
        kwargs.setdefault("rpm_limit", int(env.get("GROQ_RPM_LIMIT", DEFAULT_RPM_LIMIT)))
        kwargs.setdefault("daily_budget", int(env.get("GROQ_DAILY_BUDGET_TOKENS", DEFAULT_DAILY_BUDGET_TOKENS)))
        kwargs.setdefault("max_in_flight", int(env.get("GROQ_MAX_IN_FLIGHT", DEFAULT_MAX_IN_FLIGHT)))
        return cls(secrets, **kwargs)

    @property
    def key_ids(self) -> list[str]:
        return [k.key_id for k in self._keys]

    def __len__(self) -> int:
        return len(self._keys)

    def __bool__(self) -> bool:
        return bool(self._keys)

    # ---------- selection ----------

    def _best_key(self, now: float) -> _KeyState | None:
        available = [k for k in self._keys if k.available(now)]
        if not available:
            return None
        # Most headroom first; ties go to the least busy key.
        return max(available, key=lambda k: (k.headroom_tokens(now), -k.in_flight))

    def _next_cooldown_end(self, now: float) -> float | None:
        ends = [k.cooldown_until for k in self._keys if k.cooldown_until > now]
        return min(ends) if ends else None

    def acquire(self, priority: int = 0, timeout: float = 120.0) -> _KeyState:
        """Take the most-headroom key, waiting (with priority + aging) if needed."""
        if not self._keys:
            raise NoKeysConfigured(
                "No Groq keys configured. Copy .env.example to .env and set "
                "GROQ_API_KEY_1 (up to GROQ_API_KEY_4). No live LLM run is possible without keys."
            )
        deadline = self._clock() + timeout
        arrival = self._clock()
        with self._cond:
            self._seq += 1
            entry = [float(-priority), arrival, self._seq]
            heapq.heappush(self._waiters, entry)
            try:
                while True:
                    now = self._clock()
                    # Aging: +1 effective priority per 10s waited.
                    waited = now - arrival
                    entry[0] = float(-priority - waited / 10.0)
                    heapq.heapify(self._waiters)
                    is_first = self._waiters and self._waiters[0] is entry
                    key = self._best_key(now) if is_first else None
                    if key is not None:
                        key.acquire(now)
                        self._waiters.remove(entry)
                        heapq.heapify(self._waiters)
                        return key
                    if now >= deadline:
                        self._waiters.remove(entry)
                        heapq.heapify(self._waiters)
                        raise KeyPoolExhausted(
                            f"No Groq key became available within {timeout}s "
                            f"(all cooling down, over budget, or at the in-flight limit)."
                        )
                    wait_for = 0.5
                    next_end = self._next_cooldown_end(now)
                    if next_end is not None:
                        wait_for = min(max(next_end - now, 0.05), 5.0)
                    self._cond.wait(timeout=wait_for)
            except BaseException:
                if entry in self._waiters:
                    self._waiters.remove(entry)
                    heapq.heapify(self._waiters)
                raise

    def release(self, key: _KeyState, tokens: int = 0) -> None:
        with self._cond:
            key.release(self._clock(), tokens)
            self._cond.notify_all()

    def cool_down(self, key: _KeyState, seconds: float) -> None:
        with self._cond:
            key.cool_down(self._clock() + seconds)
            self._cond.notify_all()

    # ---------- one guarded call ----------

    def call(self, fn, *, priority: int = 0,
             timeout: float = DEFAULT_CALL_TIMEOUT_SECONDS,
             acquire_timeout: float = 120.0,
             max_retries: int = MAX_RETRIES):
        """Run fn(key_id, secret) -> (result, tokens_used) on a pooled key.

        Returns (result, tokens_used, key_id). Retries rate-limit errors on
        another key (with cooldown + jitter); auth errors are not retried.
        On final failure the exception propagates — the caller (agent graph)
        falls back to the default action (skip).
        """
        last_error: BaseException | None = None
        for attempt in range(max_retries + 1):
            key = self.acquire(priority=priority, timeout=acquire_timeout)
            started = time.monotonic()
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(fn, key.key_id, key.secret)
                    result, tokens = future.result(timeout=timeout)
                self.release(key, tokens)
                return result, tokens, key.key_id
            except FutureTimeout as exc:
                self.release(key, 0)
                last_error = exc
                # A stuck call must not freeze the day: do not retry timeouts.
                raise TimeoutError(f"Groq call timed out after {timeout}s") from exc
            except BaseException as exc:  # noqa: BLE001 - pool must classify errors
                self.release(key, 0)
                last_error = exc
                if _is_auth_error(exc):
                    raise
                if _is_rate_limit_error(exc) and attempt < max_retries:
                    self.cool_down(key, _retry_after_seconds(exc))
                    continue
                raise
        raise RuntimeError(f"Groq call failed after {max_retries} retries") from last_error


# ---------- the Groq LLM client ----------

class GroqLLM:
    """ChatGroq client that decides through the key pool.

    decide() speaks the same interface as agents.stub_llm.StubLLM, so the
    agent graph does not care which one it is talking to.
    """

    def __init__(self, pool: KeyPool, model: str = DEFAULT_MODEL,
                 temperature: float = 0.2, reasoning_effort: str = "low",
                 max_tokens: int = 1024, logger=None):
        self.pool = pool
        self.model = model
        self.temperature = temperature
        self.reasoning_effort = reasoning_effort
        self.max_tokens = max_tokens
        self.logger = logger

    def _prompt(self, obs, persona: dict, tool_history: list, error: str | None) -> str:
        from agents.personas import persona_prompt
        from agents.tool_lists import tools_for_observation
        from agents.tools import buyable_items, own_shop_items

        lines = [
            persona_prompt(persona),
            "",
            "Today you see (JSON):",
            obs.model_dump_json(),
            "",
        ]
        # Own-shop rule (Bug 1 fix): the engine rejects buying from your own
        # shop, so say so up front instead of letting the LLM discover it
        # by rejection. Seller mapping is static in v0 (economy SHOP_KEEPER).
        own = own_shop_items(obs.role_key)
        can_buy = buyable_items(obs.role_key)
        if own:
            lines.append(
                f"You run a shop: you sell {', '.join(own)}. You CANNOT buy "
                f"those from your own shop — the engine will reject it. "
                f"You can buy these from other shops: {', '.join(can_buy)}.")
        else:
            lines.append(
                f"You do not sell any buyable goods, so you can buy any of: "
                f"{', '.join(can_buy)}.")
        lines.extend([
            "",
            "Tools you may use today: " + ", ".join(tools_for_observation(obs)),
            "Rules: up to 3 rounds of look-ups, then ONE final action for the day. "
            "Look-ups are for checking facts; the final action is the only thing "
            "that changes the world. Reply with JSON only, exactly one of:",
            '  {"lookups": [{"tool": "...", "args": {...}}, ...]}',
            '  {"action": {"type": "buy", "item": "food_grocery", "quantity": 1}}',
            "Action types available today: buy, eat, give, post_request, skip.",
        ])
        if tool_history:
            lines.append("")
            lines.append("Look-up results so far (JSON):")
            for entry in tool_history[-6:]:
                lines.append(str(entry.get("result", {})))
        if error:
            lines.append("")
            lines.append(f"Your last action was rejected: {error}. Propose a valid action.")
        return "\n".join(lines)

    def decide(self, obs, persona: dict, tool_history: list, error: str | None = None) -> dict:
        if not self.pool:
            raise NoKeysConfigured(
                "No Groq keys configured. Copy .env.example to .env and set "
                "GROQ_API_KEY_1 (up to GROQ_API_KEY_4)."
            )
        prompt = self._prompt(obs, persona, tool_history, error)

        def _invoke(key_id: str, secret: str):
            from langchain_groq import ChatGroq

            try:
                chat = ChatGroq(model=self.model, api_key=secret,
                                temperature=self.temperature, max_retries=0,
                                timeout=DEFAULT_CALL_TIMEOUT_SECONDS,
                                reasoning_effort=self.reasoning_effort,
                                max_tokens=self.max_tokens)
            except TypeError:
                chat = ChatGroq(model=self.model, api_key=secret,
                                temperature=self.temperature, max_retries=0,
                                timeout=DEFAULT_CALL_TIMEOUT_SECONDS,
                                max_tokens=self.max_tokens)
            response = chat.invoke(prompt)
            tokens = 0
            usage = getattr(response, "usage_metadata", None) or {}
            tokens = (usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
                      if isinstance(usage, dict) else 0)
            if not tokens:
                meta = getattr(response, "response_metadata", {}) or {}
                tu = meta.get("token_usage", {}) if isinstance(meta, dict) else {}
                tokens = tu.get("total_tokens", 0)
            return _parse_decision(str(response.content)), tokens

        decision, tokens, key_id = self.pool.call(_invoke, priority=1)
        # No log line here: agents/graph.py plan() is the sole llm_call
        # logger (Bug 2 fix — logging here too wrote a duplicate line for
        # the same call, with the same tokens). _usage carries the real
        # values up to plan() so the single line is still accurate.
        # self.logger is kept only for constructor compatibility.
        decision["_usage"] = {"tokens": tokens, "key_id": key_id, "model": self.model}
        return decision


def _parse_decision(text: str) -> dict:
    """Parse the LLM's JSON reply. Any failure -> safe skip, never a crash."""
    import json

    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        decision = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                decision = json.loads(match.group(0))
            except (json.JSONDecodeError, ValueError):
                decision = {}
        else:
            decision = {}
    if not isinstance(decision, dict):
        decision = {}
    if "action" in decision and isinstance(decision["action"], dict):
        return {"action": decision["action"]}
    if "lookups" in decision and isinstance(decision["lookups"], list):
        return {"lookups": [lk for lk in decision["lookups"] if isinstance(lk, dict)]}
    return {"action": {"type": "skip"}}
