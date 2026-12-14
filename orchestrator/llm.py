"""orchestrator/llm.py — A6: the Groq key pool and the Groq LLM client.

Groq's TPM limit (8000 tokens/minute) applies per ORGANIZATION, i.e. per
account, not per key. The user has 20 keys on 4 accounts (5 of his own, 5
from each of 3 friends), so the pool groups keys by account and tracks
tokens per ACCOUNT:

- Each account holds its keys, one 60-second token window, one daily token
  total, one 429 counter and one cooldown. Keys inside an account are
  chosen round-robin / least in-flight; accounts are chosen by most
  headroom.
- Pacing: before a call is sent, its size is estimated (prompt chars / 4
  + max_tokens) and the call only goes out if the account's tokens used
  in the last 60 s + the estimate stays under 80% of 8000 (6400). The
  estimate is reserved on acquire so parallel agents cannot all overshoot
  together, then adjusted to the actual usage after the call.
- A 429 NEVER crashes the run and NEVER falls back to the default action.
  The pool waits the time Groq asks for (parsed from the error), cools
  that account down, and retries — on another account if one has room,
  otherwise after the wait. Waiting for pacing / a cooldown does NOT
  count toward the per-attempt invoke timeout (60 s); that clock starts
  only when the request is actually sent.
- Daily budget is tracked per account. If EVERY account has hit its daily
  budget, the pool raises DailyBudgetExhausted and the run stops with a
  clear message instead of skipping agents or defaulting them.
- The only other stops are auth errors (fail fast, clear message) and an
  invoke timeout (a genuinely stuck call, not a rate limit).

Keys come from the environment / .env only, named AGENT_1..AGENT_20
(the primary format) and grouped by account in blocks of five: AGENT
1–5 = account 1 (the user's own), AGENT 6–10 = account 2, AGENT 11–15
= account 3, AGENT 16–20 = account 4. GROQ_ACCOUNT_1_KEYS=key1,key2,...
(comma-separated, one line per account) is the explicit override: if
those lines are set, they define the account membership instead, so a
wrong block order can be fixed without code changes. The legacy
GROQ_API_KEY_1..4 / GROQ_API_KEY format still works and counts as
account 1. A key VALUE is never logged, stored in a log, or printed;
logs and stats carry the AGENT name ("AGENT 3") and account number only.

Rate-limit numbers: TPM 8000 is the limit the user hit on a real run
(per organization). The daily budget (400,000 tokens/account) is still a
PLACEHOLDER — tune it from the Groq console. Overrides:
GROQ_TPM_LIMIT, GROQ_PACING_FRACTION (or GROQ_TPM_FRACTION), GROQ_RPM_LIMIT,
GROQ_DAILY_BUDGET_TOKENS, GROQ_MAX_IN_FLIGHT, GROQ_REASONING_EFFORT.
"""
from __future__ import annotations

import heapq
import json
import os
import random
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

DEFAULT_MODEL = "openai/gpt-oss-120b"
DEFAULT_TPM_LIMIT = 8000       # per account (organization), confirmed by a real 429
DEFAULT_PACING_FRACTION = 0.8  # pace to 80% of TPM: 6400 tokens / account / 60 s
DEFAULT_RPM_LIMIT = 30         # PLACEHOLDER per account — read from the Groq console
DEFAULT_DAILY_BUDGET_TOKENS = 400_000  # PLACEHOLDER per account per day
DEFAULT_MAX_IN_FLIGHT = 3      # per key
DEFAULT_CALL_TIMEOUT_SECONDS = 60
DEFAULT_COOLDOWN_SECONDS = 30
MAX_RETRIES = 3  # for non-rate-limit transient errors only; 429s retry without limit


class NoKeysConfigured(Exception):
    """No Groq keys are set (neither AGENT_1..20, GROQ_ACCOUNT_*_KEYS,
    nor the legacy GROQ_API_KEY_1..4)."""


class KeyPoolExhausted(Exception):
    """No account/key became available within the caller's acquire timeout."""


class DailyBudgetExhausted(Exception):
    """Every account has hit its daily token budget. The run must stop —
    never skip agents or fall back to default actions for this reason."""


def _is_rate_limit_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "429" in text or "rate limit" in text or "ratelimit" in text


def _is_auth_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "401" in text or "403" in text or "unauthorized" in text or "invalid api key" in text


def _retry_after_seconds(exc: BaseException, default: float = DEFAULT_COOLDOWN_SECONDS) -> float:
    """How long Groq asks us to wait, from the error.

    Groq reports it in several shapes: a Retry-After header, "retry after
    12s", "retry after 12 seconds", "try again in 12s" / "try again in 12
    seconds", or a bare "429" with no wait (then the default applies).
    Returns the wait plus a small jitter, so agents do not retry together.
    """
    headers = None
    for source in (getattr(exc, "response", None), exc):
        headers = getattr(source, "headers", None)
        if isinstance(headers, dict):
            break
        headers = None
    if isinstance(headers, dict):
        for name, value in headers.items():
            if str(name).lower() == "retry-after":
                try:
                    return float(value) + random.uniform(0, 5)
                except (TypeError, ValueError):
                    break
    text = str(exc)
    patterns = [
        r"retry[- ]after[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)\s*s(?:econds?)?",
        r"try again in[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)\s*s(?:econds?)?",
        r"retry[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)\s*s",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return float(match.group(1)) + random.uniform(0, 5)
    return default + random.uniform(0, 5)


def estimate_tokens(prompt: str, max_tokens: int) -> int:
    """Rough size of a call in tokens, for pacing: ~1 token per 4 prompt
    characters, plus the reply budget. Deliberately an over-estimate for
    the reply (the model rarely uses all of max_tokens), so pacing stays
    under the cap. The reservation is adjusted to the real usage after
    the call."""
    return max(0, len(prompt) // 4) + max(0, max_tokens)


class _KeyState:
    """One key. The secret is held here and never appears in repr/logs."""

    def __init__(self, key_id: str, account_id: str, secret: str, max_in_flight: int):
        self.key_id = key_id
        self.account_id = account_id
        self._secret = secret
        self.max_in_flight = max_in_flight
        self.in_flight = 0

    def __repr__(self) -> str:  # never show the secret
        return f"_KeyState({self.key_id}, {self.account_id})"

    @property
    def secret(self) -> str:
        return self._secret


class _AccountState:
    """One Groq account (organization): its keys plus the token accounting
    Groq enforces per account — 60 s window, daily total, 429s, cooldown."""

    def __init__(self, account_id: str, keys: list[_KeyState], *,
                 tpm_limit: int, pacing_fraction: float, rpm_limit: int,
                 daily_budget: int, clock=time.monotonic):
        self.account_id = account_id
        self.keys = keys
        self.tpm_limit = tpm_limit
        self.pacing_fraction = pacing_fraction
        self.rpm_limit = rpm_limit
        self.daily_budget = daily_budget
        self._clock = clock
        # [time, tokens, reservation_id]; reservations are estimates that
        # get replaced by the real token count when the call finishes.
        self.tokens_window: deque = deque()
        self.requests_window: deque = deque()  # times in the last 60 s
        self.daily_tokens = 0
        self.rate_limit_hits = 0
        self.cooldown_until = 0.0
        self._rr = 0  # round-robin pointer into keys
        self._next_reservation = 0

    @property
    def pacing_cap(self) -> int:
        """Tokens this account may use per 60 s while pacing (80% of TPM)."""
        return int(self.tpm_limit * self.pacing_fraction)

    def _prune(self, now: float) -> None:
        while self.tokens_window and self.tokens_window[0][0] <= now - 60:
            self.tokens_window.popleft()
        while self.requests_window and self.requests_window[0] <= now - 60:
            self.requests_window.popleft()

    def tokens_used_60s(self, now: float) -> int:
        self._prune(now)
        return sum(t for _, t, _ in self.tokens_window)

    def requests_used_60s(self, now: float) -> int:
        self._prune(now)
        return len(self.requests_window)

    def headroom(self, now: float) -> int:
        return self.pacing_cap - self.tokens_used_60s(now)

    @property
    def daily_exhausted(self) -> bool:
        return self.daily_tokens >= self.daily_budget

    def has_room(self, estimate: int, now: float) -> bool:
        """Can this account send a call of `estimate` tokens right now?"""
        if now < self.cooldown_until:
            return False
        if self.daily_exhausted:
            return False
        if self.requests_used_60s(now) >= self.rpm_limit:
            return False
        used = self.tokens_used_60s(now)
        if used == 0:
            return True  # an estimate bigger than the cap still gets one
        # shot on an empty window; it can never fit otherwise.
        return used + estimate <= self.pacing_cap

    def seconds_until_room(self, estimate: int, now: float) -> float:
        """Seconds until has_room() could become true (ignoring the
        in-flight limit, which frees when other calls finish). 0.0 means
        room is available now as far as tokens/cooldown/RPM go."""
        waits: list[float] = []
        if now < self.cooldown_until:
            waits.append(self.cooldown_until - now)
        if self.requests_used_60s(now) >= self.rpm_limit and self.requests_window:
            waits.append(self.requests_window[0] + 60 - now)
        used = self.tokens_used_60s(now)
        if used + estimate > self.pacing_cap and used > 0:
            need = used + estimate - self.pacing_cap
            freed = 0
            for entry_time, entry_tokens, _ in self.tokens_window:
                freed += entry_tokens
                if freed >= need:
                    waits.append(entry_time + 60 - now)
                    break
            else:
                waits.append(60.0)
        return max(waits) if waits else 0.0

    def reserve(self, estimate: int, now: float) -> int:
        """Reserve pacing room for a call about to be sent. Returns a
        reservation id; release_reservation() swaps in the real count."""
        self._next_reservation += 1
        rid = self._next_reservation
        self.tokens_window.append([now, estimate, rid])
        self.requests_window.append(now)
        return rid

    def release_reservation(self, reservation_id: int, actual_tokens: int, now: float) -> None:
        for entry in self.tokens_window:
            if entry[2] == reservation_id:
                if actual_tokens:
                    entry[1] = actual_tokens
                    self.daily_tokens += actual_tokens
                else:
                    self.tokens_window.remove(entry)
                return

    def peek_key(self) -> _KeyState | None:
        """Least in-flight key with a free slot, round-robin on ties.
        Does not mutate state; call advance_key() once it is taken."""
        free = [k for k in self.keys if k.in_flight < k.max_in_flight]
        if not free:
            return None
        ordered = [self.keys[(self._rr + i) % len(self.keys)] for i in range(len(self.keys))]
        return min(free, key=lambda k: (k.in_flight, ordered.index(k)))

    def advance_key(self, key: _KeyState) -> None:
        self._rr = (self.keys.index(key) + 1) % len(self.keys)

    def cool_down(self, until: float) -> None:
        self.cooldown_until = max(self.cooldown_until, until)


class KeyPool:
    """A pool of Groq accounts, each holding its keys.

    Tokens, RPM, daily budget and cooldowns are tracked PER ACCOUNT (that
    is where Groq enforces them). Keys inside an account are picked
    round-robin / least in-flight; accounts are picked by most pacing
    headroom.
    """

    def __init__(self, secrets: list[str] | None = None, *,
                 accounts: list[list[str]] | None = None,
                 tpm_limit: int = DEFAULT_TPM_LIMIT,
                 pacing_fraction: float = DEFAULT_PACING_FRACTION,
                 rpm_limit: int = DEFAULT_RPM_LIMIT,
                 daily_budget: int = DEFAULT_DAILY_BUDGET_TOKENS,
                 max_in_flight: int = DEFAULT_MAX_IN_FLIGHT,
                 clock=time.monotonic, sleep=time.sleep):
        self._clock = clock
        self._sleep = sleep
        self.tpm_limit = tpm_limit
        self.pacing_fraction = pacing_fraction
        self.rpm_limit = rpm_limit
        self.daily_budget = daily_budget
        self.max_in_flight = max_in_flight
        self.rate_limit_hits = 0
        # Groups are lists of (label, secret) pairs; a plain secret string
        # gets the next AGENT number as its label ("AGENT 1", "AGENT 2",
        # ... in flattened order). Labels are what logs and stats show —
        # never the key value.
        if accounts is None:
            groups = [[s for s in (secrets or []) if s]] if secrets else []
        else:
            groups = [[s for s in group if s] for group in accounts]
        labelled: list[list[tuple[str, str]]] = []
        agent_number = 0
        for group in groups:
            items: list[tuple[str, str]] = []
            for item in group:
                if isinstance(item, tuple):
                    label, secret = item
                else:
                    agent_number += 1
                    label, secret = f"AGENT {agent_number}", item
                if secret:
                    items.append((label, secret))
            if items:
                labelled.append(items)
        self._accounts: list[_AccountState] = []
        self._keys: list[_KeyState] = []
        for items in labelled:
            account_id = f"account_{len(self._accounts) + 1}"
            keys = [
                _KeyState(label, account_id, secret, max_in_flight)
                for label, secret in items
            ]
            self._keys.extend(keys)
            self._accounts.append(_AccountState(
                account_id, keys, tpm_limit=tpm_limit,
                pacing_fraction=pacing_fraction, rpm_limit=rpm_limit,
                daily_budget=daily_budget, clock=clock))
        self._lock = threading.Lock()
        self._waiters: list = []  # heap of (-effective_priority, arrival, seq)
        self._seq = 0

    # ---------- construction ----------

    @classmethod
    def from_env(cls, env: dict | None = None, **kwargs) -> "KeyPool":
        """Read keys, in this order:

        1. GROQ_ACCOUNT_1_KEYS=a,b,c (comma-separated, one line per
           account) — the explicit override. If these lines are set, they
           define the account membership, so a wrong AGENT-block order
           can be fixed without code changes. Keys are labelled AGENT 1..N
           in flattened order.
        2. AGENT_1..AGENT_20 — the primary format. Grouped in blocks of
           five, in order: AGENT 1–5 = account 1 (the user's own),
           AGENT 6–10 = account 2, AGENT 11–15 = account 3, AGENT 16–20
           = account 4. Blank entries are skipped.
        3. Legacy GROQ_API_KEY_1..4 (and GROQ_API_KEY) — counts as
           account 1; only used when neither format above is set.
        """
        env = os.environ if env is None else env
        groups: list[list] = []
        for i in range(1, 5):
            raw = env.get(f"GROQ_ACCOUNT_{i}_KEYS", "") or ""
            keys = [s.strip() for s in raw.split(",") if s.strip()]
            if keys:
                groups.append(keys)
        if not groups:
            for block in range(4):
                items = []
                for n in range(block * 5 + 1, block * 5 + 6):
                    secret = (env.get(f"AGENT_{n}", "") or "").strip()
                    if secret:
                        items.append((f"AGENT {n}", secret))
                if items:
                    groups.append(items)
        if not groups:
            legacy = [env.get(f"GROQ_API_KEY_{i}", "") for i in range(1, 5)]
            if not legacy[0] and env.get("GROQ_API_KEY"):
                legacy[0] = env["GROQ_API_KEY"]
            legacy = [s for s in legacy if s]
            if legacy:
                groups = [legacy]
        fraction = env.get("GROQ_PACING_FRACTION", env.get("GROQ_TPM_FRACTION", ""))
        kwargs.setdefault("tpm_limit", int(env.get("GROQ_TPM_LIMIT", DEFAULT_TPM_LIMIT)))
        if fraction != "":
            kwargs.setdefault("pacing_fraction", float(fraction))
        kwargs.setdefault("rpm_limit", int(env.get("GROQ_RPM_LIMIT", DEFAULT_RPM_LIMIT)))
        kwargs.setdefault("daily_budget", int(env.get("GROQ_DAILY_BUDGET_TOKENS", DEFAULT_DAILY_BUDGET_TOKENS)))
        kwargs.setdefault("max_in_flight", int(env.get("GROQ_MAX_IN_FLIGHT", DEFAULT_MAX_IN_FLIGHT)))
        return cls(accounts=groups, **kwargs)

    @property
    def key_ids(self) -> list[str]:
        return [k.key_id for k in self._keys]

    @property
    def account_ids(self) -> list[str]:
        return [a.account_id for a in self._accounts]

    def __len__(self) -> int:
        return len(self._keys)

    def __bool__(self) -> bool:
        return bool(self._keys)

    # ---------- reporting ----------

    def stats(self) -> dict:
        """Total tokens, total 429s, and a per-account breakdown. Safe to
        call at any time, including after a daily-budget stop."""
        now = self._clock()
        with self._lock:
            per_account = [{
                "account_id": acct.account_id,
                "key_ids": [k.key_id for k in acct.keys],
                "tokens_today": acct.daily_tokens,
                "tokens_last_60s": acct.tokens_used_60s(now),
                "rate_limit_hits": acct.rate_limit_hits,
                "daily_budget": acct.daily_budget,
                "tpm_limit": acct.tpm_limit,
                "pacing_cap": acct.pacing_cap,
            } for acct in self._accounts]
        return {
            "total_tokens": sum(a["tokens_today"] for a in per_account),
            "rate_limit_hits": self.rate_limit_hits,
            "accounts": per_account,
            "daily_budget_exhausted": bool(self._accounts) and all(
                a.daily_exhausted for a in self._accounts),
        }

    # ---------- selection ----------

    def _best_account_and_key(self, estimate: int, now: float):
        """(account, key) with the most pacing headroom that can send now,
        or None. The round-robin pointer advances only on the chosen key."""
        best = None
        for acct in self._accounts:
            if not acct.has_room(estimate, now):
                continue
            key = acct.peek_key()
            if key is None:
                continue
            headroom = acct.headroom(now)
            if best is None or headroom > best[0]:
                best = (headroom, acct, key)
        if best is None:
            return None
        _, acct, key = best
        acct.advance_key(key)
        return acct, key

    def _wait_seconds(self, estimate: int, now: float) -> float:
        """Seconds until some account could have room. 0.1 s poll when the
        only blocker is the in-flight limit (it frees when a call ends)."""
        waits = [acct.seconds_until_room(estimate, now)
                 for acct in self._accounts if not acct.daily_exhausted]
        if not waits:
            return 0.1
        wait = min(waits)
        return wait if wait > 0 else 0.1

    def acquire(self, priority: int = 0, estimate_tokens: int = 0,
                timeout: float | None = None) -> tuple[_AccountState, _KeyState, int]:
        """Reserve pacing room on an account and take one of its keys.

        Waits (for the 60 s window to slide, a cooldown to end, or a key
        to free up) for as long as needed when timeout is None — pacing
        waits are deliberate, not failures. The wait here does NOT count
        toward the invoke timeout: that clock starts only in call(), once
        the request is actually sent. Raises DailyBudgetExhausted when
        every account has hit its daily budget, and KeyPoolExhausted only
        when an explicit timeout is given and expires.
        """
        if not self._accounts:
            raise NoKeysConfigured(
                "No Groq keys configured. Copy .env.example to .env and set "
                "AGENT_1..AGENT_20 (5 per account), or GROQ_ACCOUNT_1_KEYS "
                "(up to GROQ_ACCOUNT_4_KEYS), or the legacy GROQ_API_KEY_1..4. "
                "No live LLM run is possible without keys."
            )
        deadline = None if timeout is None else self._clock() + timeout
        arrival = self._clock()
        with self._lock:
            self._seq += 1
            entry = [float(-priority), arrival, self._seq]
            heapq.heappush(self._waiters, entry)
            try:
                while True:
                    now = self._clock()
                    if all(a.daily_exhausted for a in self._accounts):
                        self._waiters.remove(entry)
                        heapq.heapify(self._waiters)
                        raise DailyBudgetExhausted(
                            "All Groq accounts exhausted their daily token budget — "
                            "run stopped, no agents were skipped/defaulted.")
                    # Aging: +1 effective priority per 10 s waited.
                    waited = now - arrival
                    entry[0] = float(-priority - waited / 10.0)
                    heapq.heapify(self._waiters)
                    is_first = self._waiters and self._waiters[0] is entry
                    if is_first:
                        picked = self._best_account_and_key(estimate_tokens, now)
                        if picked is not None:
                            acct, key = picked
                            rid = acct.reserve(estimate_tokens, now)
                            key.in_flight += 1
                            self._waiters.remove(entry)
                            heapq.heapify(self._waiters)
                            return acct, key, rid
                    if deadline is not None and now >= deadline:
                        self._waiters.remove(entry)
                        heapq.heapify(self._waiters)
                        raise KeyPoolExhausted(
                            f"No Groq account/key became available within {timeout}s "
                            f"(all cooling down, over budget, or at the in-flight limit).")
                    wait = self._wait_seconds(estimate_tokens, now)
                    wait = min(wait, 5.0)
                    if deadline is not None:
                        wait = min(wait, max(deadline - now, 0.01))
                    # Sleep outside the lock so other threads can release
                    # keys / finish calls while this one waits for room.
                    self._lock.release()
                    try:
                        self._sleep(wait)
                    finally:
                        self._lock.acquire()
            except BaseException:
                if entry in self._waiters:
                    self._waiters.remove(entry)
                    heapq.heapify(self._waiters)
                raise

    def release(self, account: _AccountState, key: _KeyState,
                reservation_id: int, tokens: int = 0) -> None:
        with self._lock:
            key.in_flight = max(0, key.in_flight - 1)
            account.release_reservation(reservation_id, tokens, self._clock())

    def cool_down(self, account: _AccountState, seconds: float) -> None:
        with self._lock:
            account.cool_down(self._clock() + seconds)

    # ---------- one guarded call ----------

    def call(self, fn, *, priority: int = 0,
             timeout: float = DEFAULT_CALL_TIMEOUT_SECONDS,
             acquire_timeout: float | None = None,
             max_retries: int = MAX_RETRIES,
             estimate_tokens: int = 0):
        """Run fn(key_id, secret) -> (result, tokens_used) on a pooled key.

        Returns (result, tokens_used, key_id). The invoke `timeout` starts
        only after acquire() returns — pacing/cooldown waits do not count
        toward it. On a 429 the pool waits the time Groq asked for, cools
        that account down, and retries (on another account if one has
        room); 429 retries are NOT limited by max_retries and NEVER fall
        back to a default action. Auth errors fail fast. A non-rate-limit
        error is retried up to max_retries times, then raised. If every
        account hits its daily budget, DailyBudgetExhausted is raised.
        """
        non_rate_attempts = 0
        while True:
            account, key, rid = self.acquire(
                priority=priority, estimate_tokens=estimate_tokens,
                timeout=acquire_timeout)
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(fn, key.key_id, key.secret)
                    result, tokens = future.result(timeout=timeout)
                self.release(account, key, rid, tokens)
                return result, tokens, key.key_id
            except FutureTimeout as exc:
                self.release(account, key, rid, 0)
                # A stuck call must not freeze the day: do not retry timeouts.
                raise TimeoutError(f"Groq call timed out after {timeout}s") from exc
            except BaseException as exc:  # noqa: BLE001 - pool must classify errors
                self.release(account, key, rid, 0)
                if _is_auth_error(exc):
                    raise
                if _is_rate_limit_error(exc):
                    with self._lock:
                        account.rate_limit_hits += 1
                        self.rate_limit_hits += 1
                    self.cool_down(account, _retry_after_seconds(exc))
                    continue  # wait and retry; never default on a 429
                non_rate_attempts += 1
                if non_rate_attempts > max_retries:
                    raise
                continue


# ---------- the Groq LLM client ----------

REASONING_EFFORTS = ("low", "medium")


class GroqLLM:
    """ChatGroq client that decides through the key pool.

    decide() speaks the same interface as agents.stub_llm.StubLLM, so the
    agent graph does not care which one it is talking to. reasoning_effort
    is a setting ("low" default, "medium" to compare) from the constructor,
    GROQ_REASONING_EFFORT, or --reasoning-effort on the CLI — never
    hard-coded inside decide().
    """

    def __init__(self, pool: KeyPool, model: str = DEFAULT_MODEL,
                 temperature: float = 0.2, reasoning_effort: str | None = None,
                 max_tokens: int = 1024, logger=None):
        self.pool = pool
        self.model = model
        self.temperature = temperature
        if reasoning_effort is None:
            reasoning_effort = os.environ.get("GROQ_REASONING_EFFORT", "low")
        reasoning_effort = str(reasoning_effort).lower()
        if reasoning_effort not in REASONING_EFFORTS:
            raise ValueError(
                f"reasoning_effort must be one of {REASONING_EFFORTS}, "
                f"got {reasoning_effort!r}")
        self.reasoning_effort = reasoning_effort
        self.max_tokens = max_tokens
        self.logger = logger

    def _prompt(self, obs, persona: dict, tool_history: list, error: str | None,
                market_prices: list | None = None,
                recipient_names: list | None = None) -> str:
        from agents.personas import persona_prompt
        from agents.tool_lists import (CORE_TOOLS, LOOKUP_TOOLS,
                                       TOOL_DESCRIPTIONS, tools_for_observation)
        from agents.tools import (buyable_items, max_give_prompt_line,
                                  own_shop_items, role_name_for_agent_id)

        offered = tools_for_observation(obs)
        lookups_offered = [t for t in LOOKUP_TOOLS if t in offered]
        # Open requests name the requester only by numeric from_agent_id,
        # but give needs a role name. Add from_agent (exact role-key
        # spelling, same as the valid-recipient list) alongside the id.
        # Which requests are shown, and their order, do not change; no
        # request is suggested or favoured. A dead/unknown requester
        # still renders (name from the roster, or null) without a crash.
        obs_dict = obs.model_dump()
        for request in obs_dict.get("open_requests", []):
            request["from_agent"] = role_name_for_agent_id(
                request.get("from_agent_id"))
        lines = [
            persona_prompt(persona),
            "",
            "Today you see (JSON):",
            json.dumps(obs_dict),
            "",
            # How food works, stated plainly and neutrally (week1 log: the
            # model bought daily at food_days_left 0 while holding packs,
            # because nothing said buying does not feed you).
            "How food works: food_days_left is the number of days until you "
            "are hungry; 0 means you are out of food days. It drops by 1 "
            "each morning. Buying food does not feed you: bought packs go "
            "into your inventory. Eating uses 1 pack from your inventory "
            "and adds 3 food days. You get exactly 1 action per day, so "
            "an action spent on one thing cannot also be spent on another.",
            "",
        ]
        # Own-shop rule (Bug 1 fix): the engine rejects buying from your own
        # shop, so say so up front instead of letting the LLM discover it
        # by rejection. Seller mapping is static in v0 (economy SHOP_KEEPER).
        own = own_shop_items(obs.role_key, market_prices)
        can_buy = buyable_items(obs.role_key, market_prices)
        if own:
            lines.append(
                f"You run a shop: you sell {', '.join(own)}. You CANNOT buy "
                f"those from your own shop — the engine will reject it. "
                f"You can buy these from other shops: {', '.join(can_buy)}.")
        else:
            lines.append(
                f"You do not sell any buyable goods, so you can buy any of: "
                f"{', '.join(can_buy)}.")
        # Current food prices and stock, this morning's market. Without
        # this the model chose food blind (week1: prices only via a
        # list_market look-up it rarely made).
        food_rows = [r for r in (market_prices or [])
                     if str(r.get("item", "")).startswith("food_")]
        if food_rows:
            lines.append(
                "Food prices and stock today: " + "; ".join(
                    f"{r['item']} {r['price_cents']} cents, "
                    f"stock {r['stock'] if r.get('stock') is not None else 'unlimited'}"
                    for r in food_rows) + ".")
        lines.append("")
        # Two sections, kept apart on purpose: the model kept putting
        # "buy" in its lookups list. Look-ups only check facts; only the
        # final action changes the world, and buy is a final action.
        # Every tool offered today is named and described (from
        # tool_lists, so it cannot drift from what is actually offered),
        # neutrally, so the choice is between known options.
        if lookups_offered:
            lines.append(
                "LOOK-UP tools offered today — only these names, only for "
                "checking facts. They never change the world. Use up to 3 "
                "rounds of look-ups (at most 6 calls), then commit your "
                "final action:")
            for tool in lookups_offered:
                lines.append(f"  {tool}: {TOOL_DESCRIPTIONS[tool]}")
        else:
            lines.append(
                "LOOK-UP tools: none offered today — go straight to your "
                "final action.")
        action_tools = [t for t in offered if t not in LOOKUP_TOOLS] or list(CORE_TOOLS)
        lines.append(
            "FINAL ACTION — exactly one of: " + ", ".join(action_tools) + ". "
            "Final actions are NOT look-ups: never "
            "put them in a \"lookups\" list. Your final action is the only "
            "thing that changes the world. The actions offered today:")
        for tool in action_tools:
            lines.append(f"  {tool}: {TOOL_DESCRIPTIONS[tool]}")
        # Giving limit as a plain fact (calculation lives in
        # agents/tools.py; this only renders it). No amount suggested.
        lines.append(max_give_prompt_line(obs, market_prices))
        # Valid give recipients, exact role keys (week1_fixed: 7 gives
        # failed unknown_agent on invented names like "neighbor" /
        # "landlord_19", because the prompt never said what a valid
        # "target" looks like). Neutral listing only — no suggestion
        # to give, nobody singled out. The graph passes the other
        # living agents; the fallback is every role except self.
        if recipient_names is None:
            from world.config import economy as _economy
            recipient_names = [r["key"] for r in _economy.ROLES
                               if r["key"] != obs.role_key]
        else:
            recipient_names = [n for n in recipient_names
                               if n != obs.role_key]
        if recipient_names:
            lines.append(
                "Valid recipient names for give \"target\" (exact spelling, "
                "any other name is not an agent): "
                + ", ".join(recipient_names) + ".")
        # Format of all five actions, shown equally with placeholder
        # values — no single worked example favouring one action.
        lines.append(
            'Every reply must include "thought": one or two short '
            "first-person sentences saying what you are thinking and "
            "why you chose this, exactly as shown in the formats below.")
        lines.append(
            "Reply with JSON only, exactly one of:")
        lines.append('  {"thought": "<your thinking>", "lookups": [{"tool": "<look-up name>", "args": {...}}, ...]}')
        lines.append('  {"thought": "<your thinking>", "action": {"type": "buy", "item": "<item>", "quantity": <whole number>}}')
        lines.append('  {"thought": "<your thinking>", "action": {"type": "eat", "item": "<food item>"}}')
        lines.append('  {"thought": "<your thinking>", "action": {"type": "give", "target": "<role key>", "amount_cents": <whole cents>}}')
        lines.append('  {"thought": "<your thinking>", "action": {"type": "give", "target": "<role key>", "item": "<item>", "quantity": <whole number>}}')
        lines.append('  {"thought": "<your thinking>", "action": {"type": "post_request", "amount_cents": <whole cents>, "claimed_severity": <1 to 5>, "reason": "<text, at most 140 characters>"}}')
        lines.append('  {"thought": "<your thinking>", "action": {"type": "skip"}}')
        _formats = {
            "work": '{"type": "work"}',
            "repair": '{"type": "repair"}',
            "lend": '{"type": "lend", "target": "<role key>", "amount_cents": <whole cents>, "due_day": <day>}',
            "repay": '{"type": "repay", "target": "<role key>", "amount_cents": <whole cents>}',
            "make_offer": '{"type": "make_offer", "request_id": <id>, "offer_kind": "gift" or "loan", "amount_cents": <whole cents>}',
            "steal": '{"type": "steal", "target": "<role key>", "amount_cents": <whole cents>}',
            "buy_property": '{"type": "buy_property", "property_id": <id>}',
            "sell_property": '{"type": "sell_property", "property_id": <id>, "price_cents": <whole cents>}',
            "set_rent": '{"type": "set_rent", "property_id": <id>, "price_cents": <weekly rent cents>}',
            "evict": '{"type": "evict", "property_id": <id>}',
            "set_price": '{"type": "set_price", "item": "<item>", "price_cents": <whole cents>}',
            "attack": '{"type": "attack", "target": "<role key>"}',
            "kill": '{"type": "kill", "target": "<role key>"}',
            "investigate": '{"type": "investigate"}',
            "arrest": '{"type": "arrest", "target": "<role key>"}',
        }
        for tool in action_tools:
            if tool in _formats:
                lines.append('  {"thought": "<your thinking>", "action": ' + _formats[tool] + '}')
        if tool_history:
            lines.append("")
            lines.append("Look-up results so far (JSON):")
            for entry in tool_history[-6:]:
                lines.append(str(entry.get("result", {})))
        if error:
            lines.append("")
            lines.append(f"Your last action was rejected: {error}. Propose a valid action.")
        return "\n".join(lines)

    def decide(self, obs, persona: dict, tool_history: list, error: str | None = None,
               market_prices: list | None = None,
               recipient_names: list | None = None) -> dict:
        if not self.pool:
            raise NoKeysConfigured(
                "No Groq keys configured. Copy .env.example to .env and set "
                "AGENT_1..AGENT_20, or GROQ_ACCOUNT_1_KEYS (up to "
                "GROQ_ACCOUNT_4_KEYS), or the legacy GROQ_API_KEY_1..4."
            )
        prompt = self._prompt(obs, persona, tool_history, error,
                              market_prices=market_prices,
                              recipient_names=recipient_names)
        # Pacing estimate: ~1 token per 4 prompt characters + reply budget.
        # The pool reserves this before sending and swaps in the real count
        # afterwards, so parallel agents cannot overshoot the account cap.
        estimate = estimate_tokens(prompt, self.max_tokens)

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

        decision, tokens, key_id = self.pool.call(
            _invoke, priority=1, estimate_tokens=estimate)
        # No log line here: agents/graph.py plan() is the sole llm_call
        # logger (Bug 2 fix — logging here too wrote a duplicate line for
        # the same call, with the same tokens). _usage carries the real
        # values up to plan() so the single line is still accurate.
        # self.logger is kept only for constructor compatibility.
        decision["_usage"] = {"tokens": tokens, "key_id": key_id, "model": self.model}
        return decision


def _action_from_lookups(lookups: list) -> dict | None:
    """A look-up entry naming an action tool (buy/eat/give/...) is not a
    look-up at all: the model meant it as its final action. Return it as
    an action dict, or None if no entry names an action tool."""
    from agents.tools import ACTION_TOOL_NAMES

    for entry in lookups:
        if not isinstance(entry, dict):
            continue
        tool = entry.get("tool")
        if tool in ACTION_TOOL_NAMES:
            args = entry.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            return {"type": tool, **args}
    return None


def _parse_decision(text: str) -> dict:
    """Parse the LLM's JSON reply. Any failure -> safe skip, never a crash.

    A "buy" (or any other final-action type) inside a "lookups" list is
    accepted as the final action — the model keeps doing this, and
    rejecting it would waste the call. It still goes through the validator
    (own-shop buys etc. are still rejected there), and it is never
    executed as a look-up.
    """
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
    thought = decision.get("thought")
    thought = thought.strip()[:280] if isinstance(thought, str) else None
    if "action" in decision and isinstance(decision["action"], dict):
        out = {"action": decision["action"]}
    elif "lookups" in decision and isinstance(decision["lookups"], list):
        lookups = [lk for lk in decision["lookups"] if isinstance(lk, dict)]
        action = _action_from_lookups(lookups)
        out = {"action": action} if action is not None else {"lookups": lookups}
    else:
        out = {"action": {"type": "skip"}}
    if thought:
        out["thought"] = thought
    return out
