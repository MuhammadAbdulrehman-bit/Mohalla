# Agents v0 (A1–A11)

LangGraph agents for Mohalla. The world is code, the agents are LLMs: an
agent only *proposes* one final action per day, and only the engine makes it
true (via `finish_day`).

## Layout

| File | What it is |
|---|---|
| `agents/adapter.py` | `WorldAdapter` interface + `RealWorldAdapter` over engine v0 |
| `agents/fake_world.py` | A1: fake world with canned Observations / ToolResults |
| `agents/graph.py` | A2: agent subgraph — perceive, plan, tools, validator, commit, reflect |
| `agents/tools.py` | A4: look-up tools, action builders, validator |
| `agents/tool_lists.py` | A5 (shared rule): role/state-based tool lists |
| `agents/personas.py` | A7: all 20 personas (full depth: grocery, tea stall, landlord 1, nurse, factory worker 1, student) |
| `agents/defaults.py` | A8: skip-turn rule + default routine |
| `agents/logging.py` | A9: JSONL call log (`logs/agent_calls.jsonl`, never committed) |
| `agents/memory.py` | In-memory per-agent memory + recall |
| `agents/stub_llm.py` | Deterministic stand-in for Groq (tests + A11) |
| `mcp_server/server.py` | A5: MCP server (14 v0 tools) |
| `orchestrator/llm.py` | A6: Groq key pool + GroqLLM client |
| `orchestrator/world_graph.py` | A10: day loop, agents in parallel via Send |
| `orchestrator/run.py` | CLI runner (stub / fake / groq modes) |

## Setup

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows; on Linux: source .venv/bin/activate
pip install -r requirements.txt   # NOTE: requirements.txt is UTF-16 in this
                                  # repo; convert it first if pip complains:
                                  # python -c "open('req.txt','w').write(
                                  #   open('requirements.txt',encoding='utf-16').read())"
pip install -r agents/requirements.txt
python -m pytest -q               # full suite; nothing counts as done unless it passes
```

## Run the A11 stub verification (no keys, no network)

```bash
python -m orchestrator.run --days 3 --seed 1 --mode stub
```

Real engine v0 + StubLLM, 20 agents, 3 days. Expect `money_ok=True` every
day and 0 failed actions. Logs go to `logs/agent_calls.jsonl`.

```bash
python -m orchestrator.run --days 3 --seed 1 --mode fake   # fake world instead
```

## Run A12 (the user runs this himself, with his own keys)

```bash
copy .env.example .env        # then fill AGENT_1 .. AGENT_20 (5 per account)
python -m orchestrator.run --days 3 --seed 1 --mode groq
python -m orchestrator.run --days 3 --seed 1 --mode groq --reasoning-effort medium
```

Keys are named AGENT 1 to AGENT 20, grouped by account in blocks of
five: AGENT 1–5 = account 1 (the user's own), AGENT 6–10 = account 2,
AGENT 11–15 = account 3, AGENT 16–20 = account 4 (one account per
friend, 5 keys each). Groq's TPM limit (8000/minute) applies per
account, not per key, so the pool tracks tokens per account — see
"Key pool" below. If the block order turns out to be wrong, list each
account's keys explicitly with `GROQ_ACCOUNT_1_KEYS=...` (comma-separated,
one line per account) in `.env`: those lines override the AGENT-block
grouping, no code change needed. The legacy `GROQ_API_KEY_1..4` format
still works as account 1.

Keys come from the environment / `.env` only. They are never logged as
values — logs and the run summary show the AGENT name (`AGENT 3`) and
account number only — never printed, and `.env` is gitignored.
With no keys configured, groq mode exits 2 with a clear error instead of
failing obscurely.

The MCP server:

```bash
python -m mcp_server.server            # stdio, fake world
python -m mcp_server.server --real     # stdio, real engine v0
```

## Rules the code enforces

- **Tool rounds (A3):** up to 3 rounds of look-ups, several tools in parallel
  per round, hard cap 6 look-up calls per agent per day, then one final action.
- **Skip-turn (A8):** no LLM call when nothing needs a decision (no request,
  offer, change, news, illness, hunger, or money pressure). The default
  routine (eat / buy cheapest food / skip) acts instead. It never gives
  money away or posts requests.
- **Validator:** a bad action is sent back with the error (max 2 retries),
  then the default action is used. A rejected action never reaches the engine.
- **Tool lists (A5):** only the v0 set is ever offered. `set_price`,
  property, `lend`/`repay`, `steal`, `attack`/`kill`, police tools are not
  registered and not offered — the engine has not built them yet (v1/v2).
  Look-up tools appear only when there is something to decide on.
- **Key pool (A6):** keys grouped by account (AGENT 1–5, 6–10, 11–15,
  16–20). Tokens, RPM, daily budget and cooldowns are tracked PER
  ACCOUNT (Groq enforces the 8000 TPM limit per organization, not per
  key); keys inside an account are picked round-robin / least in-flight,
  accounts by most headroom. Pacing: before a call is sent, its size is
  estimated (prompt chars / 4 + max_tokens) and it only goes out if the
  account's last-60-seconds tokens + the estimate stay under 80% of
  8000 (6400); the estimate is reserved on acquire and swapped for the
  real count afterwards, so parallel agents cannot overshoot together.
  A 429 never crashes the run and never falls back to the default
  action: the pool waits the time Groq asks for (parsed from the error),
  cools that account down, and retries — on another account if one has
  room, otherwise after the wait. Pacing/cooldown waits do not count
  toward the 60 s invoke timeout. Daily budget (default 400,000
  tokens/account — placeholder, tune from the Groq console): if every
  account hits it, the run stops with a clear message and exit code 3,
  no agents skipped or defaulted. Only auth errors (fail fast, exit 4)
  and invoke timeouts (exit 5) also stop a run. Priority queue with
  aging, per-key in-flight limit (default 3). Overrides:
  `GROQ_TPM_LIMIT`, `GROQ_PACING_FRACTION` (or `GROQ_TPM_FRACTION`),
  `GROQ_RPM_LIMIT`, `GROQ_DAILY_BUDGET_TOKENS`, `GROQ_MAX_IN_FLIGHT`.
  After every Groq run the usage summary is printed: total tokens,
  number of 429s, and a per-account breakdown (tokens today, tokens in
  the last 60 s, 429s) — including when the run stops on daily
  exhaustion.
- **Reasoning effort:** a setting, not hard-coded. `GroqLLM` takes
  `reasoning_effort` ("low" default, "medium" to compare), from the
  constructor, `GROQ_REASONING_EFFORT`, or `--reasoning-effort low|medium`
  on the CLI (CLI wins). Run the same days with low and medium and
  compare the results.
- **Prompt:** persona, private goal, memory/look-up history, world state
  (observation JSON) and the validator error are all kept. Only repeated
  text was removed. The prompt has two clearly separated sections —
  "LOOK-UP tools" (only the look-up names, which only check facts) and
  "FINAL ACTION" (exactly one of buy/eat/give/post_request/skip, which
  are NOT look-ups) — because the model kept calling "buy" as a
  look-up. A buy (or any action type) inside a lookups list is accepted
  as the final action and still goes through the validator; it is never
  executed as a look-up.
- **Threading:** agents run in parallel in the world graph; every real-engine
  call goes through the engine's own `World.lock`, because the shared SQLite
  connection cannot be touched from several threads at once.

## Fixes after the first Groq run (branch agents/v0)

- **Bug 1 — shop owner buying from their own shop.** Cause: the
  validator only checked the item was a good and the quantity was
  positive; it never checked who sells the item, so a shopkeeper's
  own-shop buy passed validation and only failed at the engine
  (`invalid_argument`). The Groq prompt never said which items were
  the agent's own, either. Fix: `validate_action` now rejects a buy
  when the seller (from live market prices, else the economy
  `SHOP_KEEPER` mapping) is the buyer — for every seller, not just
  grocery (`food_grocery`, `food_bread`/`cake`, `food_cooked`; the
  pharmacist sells no buyable good in v0 and `repair` is unbuyable
  for everyone). The same check runs in the agent graph and the MCP
  `act_buy`, and the Groq prompt now tells a shopkeeper what it
  sells and what it may buy instead. Shopkeepers can still buy from
  other shops.
- **Bug 2 — duplicate `llm_call` lines.** Cause: double logging of
  one real API call — `GroqLLM.decide()` logged `llm_call` itself,
  and the agent graph's `plan()` logged it again from `_usage`
  (same tokens). Stub runs hid it because StubLLM does not log.
  Fix: `plan()` is now the sole `llm_call` logger; `decide()` logs
  nothing and only returns `_usage` (tokens/key/model) for `plan()`
  to log.
- **Bug 3 — action lines always showed `"ok": null`.** Cause: the
  agent graph logged the action in `perceive`/`commit` *before*
  the engine ran it, with the default `ok=None`, and the engine's
  `finish_day` results were never fed back into the logger. Fix:
  the agent graph logs no action lines at all; the world graph's
  `engine_resolve` logs each action once, *after* `finish_day`,
  joining the engine result (`ok`, `error_code`, `message`) with
  the original action dict. Exactly one action line per agent per
  day, `ok` always True/False, including skip-turn default actions.

## Fixes after the 429 crash (branch agents/v0)

A real Groq run crashed with 429 (TPM limit 8000 per organization).
Precedence applied: the later instructions win where they conflict —
a 429 / per-minute limit must NEVER lead to the default action and must
never crash the run; if all accounts exhaust their daily budget the
whole run stops with a clear message instead of skipping agents; the
prompt keeps persona, goals, memory and world state (only repeated text
was removed); reasoning effort is a setting (low vs medium) so the user
can compare; quality matters more than speed, so calls are paced.

- **Keys are AGENT 1–20, tracked per account.** The old pool tracked
  tokens per key and read `GROQ_API_KEY_1..4`. Groq's limit is per
  account, so the pool now groups keys by account — AGENT 1–5 = account
  1 (the user's own), 6–10 = account 2, 11–15 = account 3, 16–20 =
  account 4 — and tracks the 60 s token window, daily total, 429 count
  and cooldown per account. `GROQ_ACCOUNT_n_KEYS` lines (comma-separated)
  override the block grouping if it turns out to be wrong, with no code
  change; the legacy `GROQ_API_KEY_1..4` format still works as account 1.
  Logs and stats show `AGENT 3` / `account_1`, never a key value.
- **Pacing before sending.** Each call's size is estimated (prompt
  chars / 4 + max_tokens) and only sent if the account's last-60-seconds
  tokens + the estimate stay under 80% of 8000 (6400). The estimate is
  reserved on acquire and swapped for the real token count afterwards.
  If there is no room, the pool waits for the window to slide. Pacing
  waits do not count toward the 60 s invoke timeout.
- **429 handling.** The wait Groq asks for is parsed from the error
  (Retry-After header, "retry after Xs", "try again in Xs", default 30 s
  + jitter). On a 429 the pool counts it, cools that account down, and
  retries — on another account if one has room, otherwise after the
  wait. 429 retries are unlimited and never fall back to the default
  action. Only auth errors (fail fast), daily-budget exhaustion of all
  accounts, and invoke timeouts stop a run.
- **Daily budget.** Tracked per account. If every account hits it, the
  pool raises `DailyBudgetExhausted`; the runner prints "All Groq
  accounts exhausted their daily token budget — run stopped, no agents
  were skipped/defaulted", prints the usage summary, and exits 3.
- **Look-up vs final action.** The prompt now has two separated
  sections ("LOOK-UP tools" / "FINAL ACTION") and states plainly that
  buy/eat/give/post_request/skip are NOT look-ups. A buy (or any action
  type) inside a lookups list is accepted as the final action and still
  validated (own-shop buys are still rejected); it is never executed as
  a look-up (`execute_lookup` refuses action tools outright).
- **Prompt + reasoning effort.** Only repeated text was removed (the
  tool list used to be restated three ways); persona, goals, memory /
  look-up history, world state and the validator error are intact.
  Reasoning effort is a setting: `GroqLLM(reasoning_effort=...)`,
  `GROQ_REASONING_EFFORT`, or `--reasoning-effort low|medium` (CLI
  wins, default low).
- **Reporting.** After every Groq run the summary is printed: total
  tokens, number of 429s, and per-account tokens today / last 60 s /
  429s — also when the run stops on daily exhaustion. `KeyPool.stats()`
  returns the same figures for code use.

## Decisions where the design doc was ambiguous

- **Personas have no personal names/ages/genders.** The design bans
  demographic stereotypes (§16), so agents are identified by role, habits
  and private goals only.
- **`steal` is not offered in v0**, even though the design calls it "a normal
  temptation": theft is engine v2 (E24), so offering it would only ever
  return `not_implemented`.
- **Look-up tools need a decision context** (request / offer / change / news)
  to be offered; otherwise every agent would spend calls learning nothing.
- **`lookup_reputation` in v0 returns "unknown"** on the real engine — the
  reputation ledger arrives with E22 (v1). The fake world keeps a small
  record so the tool can be tested honestly.
- **`compute_safe_donation`** = cash − one week of rent − one week of food
  (3 food packs at the cheapest price). The doc defines the tool but not the
  formula; this is the formula used.
- **Default daily budget / TPM / RPM are placeholders** (see above).
- **`requirements.txt` at the repo root is UTF-16** (with a BOM), so plain
  `pip install -r requirements.txt` fails on UTF-8 systems. That file is
  outside the agents scope, so it is left untouched and flagged here.
