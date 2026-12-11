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
copy .env.example .env        # then fill GROQ_API_KEY_1 .. GROQ_API_KEY_4
python -m orchestrator.run --days 3 --seed 1 --mode groq
```

Keys come from the environment / `.env` only. They are never logged (only
`key_1`..`key_4` appears in logs), never printed, and `.env` is gitignored.
With no keys configured, groq mode exits with a clear error instead of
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
- **Key pool (A6):** most-headroom selection, cooldown + jitter on rate
  limits, per-key in-flight limit (default 3), daily budget (default
  400,000 tokens/key — placeholder, tune from the Groq console), priority
  queue with aging, timeout per call, default action (skip) on failure.
  Rate-limit numbers are placeholders until the real Groq console limits
  are read (design §12.7). Overrides: `GROQ_TPM_LIMIT`, `GROQ_RPM_LIMIT`,
  `GROQ_DAILY_BUDGET_TOKENS`, `GROQ_MAX_IN_FLIGHT`.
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
