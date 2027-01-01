# Mohalla

Mohalla is a simulated town of 20 agents with jobs, rent, shops, a request
board, and aid decisions, built as a course project for AIDC4023 Agentic AI
at Shifa Tameer-e-Millat University. The design rule is: **the world is
code, the agents are LLMs** — an agent can only propose an action; only the
world engine applies it, and every money movement goes through a ledger.

The same town can be driven three ways, and they are not interchangeable:

| Mode | Who decides | LLM / keys |
|---|---|---|
| **Autopilot** | Seeded-random scripted chooser (`world/autopilot.py`), bypassing the agent layer entirely | None |
| **Stub** | Deterministic rule-based stand-in (`agents/stub_llm.py`) behind the same interface as the Groq agent | None |
| **Groq** | Live LLM agents (LangGraph loop) calling validated Python tool functions directly | Groq keys in `.env` |

![Mohalla 3D town dashboard (autopilot mode, no live LLM)](docs/screenshot.svg)

## What works

- **World engine** (`world/`) — 20 role-based agents (shopkeepers,
  landlords, salaried workers, student, pensioner), hunger/wellness, jobs
  and payday wages, rent with grace period and eviction, shops with prices
  and stock, a shared request board, illness/medicine, property, lending,
  reputation, disasters (earthquake, outbreak, unemployment, price shock),
  endings, checkpoints/scenarios, metrics (including Gini and aid totals),
  and a SQLite money ledger with an audit/money check. One tick is one
  simulated day; actions are applied in a seeded random order, so the same
  seed replays the same run.
- **Actions** — every contract action is implemented in the engine:
  `buy`, `eat`, `give`, `post_request`, `skip`, `work`, `repair`, `lend`,
  `repay`, `make_offer`, `buy_property`, `sell_property`, `set_rent`,
  `evict`, `set_price`, `steal`, `attack`, `kill`, `investigate`, `arrest`.
  A failed action changes nothing and returns an error code.
- **Agent layer** (`agents/`, `orchestrator/`) — personas, per-agent memory,
  and a LangGraph loop (perceive → plan → look-up tools → validator →
  commit → reflect). Look-up tools run during planning; the final action is
  validated in Python and applied only by the engine. The Groq runner pools
  keys by account with per-account token pacing/budgets and prints a usage
  summary after each run.
- **MCP server** (`mcp_server/`) — a real MCP server exposing observation,
  look-up, and propose-only action tools over stdio or streamable HTTP,
  gated by the same per-agent tool lists. **Note:** the live Groq agents do
  not call tools through MCP; they call the validated Python functions in
  `agents/tools.py` directly. The MCP server is a standalone interface to
  the same tool layer.
- **API + dashboard** (`api/`, `frontend/`) — FastAPI service with read
  endpoints (`/health`, `/state`, `/agents/{key}`, observations, events,
  requests, metrics, properties, ledger, history, thoughts) plus
  `POST /tick` (one autopilot day), `POST /tick/llm?mode=stub|groq` (one
  agent day), and `POST /inject` (disaster). The React + TypeScript +
  Three.js frontend renders a 3D town with play/pause, next-day stepping,
  an agent-mode selector, disaster buttons, and town-data views, polling
  the API every 3 seconds.
- **Experiment runner** (`experiments/`) — repeated autopilot/stub runs
  with seeds, disaster injection, checkpoints, and JSON output.
- **Tests** — pytest suites across `world/`, `agents/`, `orchestrator/`,
  and `mcp_server/` (340+ test functions).

## Stack

Python (FastAPI, Pydantic, LangGraph, langchain-groq, MCP Python SDK,
SQLite, pytest) and TypeScript (React 19, Vite, Three.js).

## Setup

```bash
git clone https://github.com/MuhammadAbdulrehman-bit/Mohalla.git
cd Mohalla
python -m venv .venv
# activate the venv, then:
pip install -r requirements.txt
pip install -r agents/requirements.txt
```

Both requirements files are needed: the root file covers the engine/API
(FastAPI, uvicorn, pytest, python-dotenv, …) and `agents/requirements.txt`
adds LangGraph, langchain-groq, and the MCP SDK. Note the root
`requirements.txt` is saved in UTF-16 encoding.

For Groq mode only, copy `.env.example` to `.env` and fill in your own keys
(names only — never commit `.env`):

```text
AGENT_1= … AGENT_20=
```

Keys are grouped in blocks of five per Groq account, because the
tokens-per-minute limit applies per account, not per key. Alternatives the
key pool also accepts: `GROQ_ACCOUNT_1_KEYS` … `GROQ_ACCOUNT_4_KEYS`
(comma-separated), or the legacy `GROQ_API_KEY_1` … `GROQ_API_KEY_4` /
`GROQ_API_KEY`. Optional tuning variables: `GROQ_REASONING_EFFORT`,
`GROQ_TPM_LIMIT`, `GROQ_PACING_FRACTION`, `GROQ_RPM_LIMIT`,
`GROQ_DAILY_BUDGET_TOKENS`, `GROQ_MAX_IN_FLIGHT`.

## Run

No-key modes first:

```bash
# Deterministic stub agents on the real engine (default mode)
python -m orchestrator.run --days 3 --seed 1 --mode stub

# Stub agents against the fake world (agent-code testing, no engine)
python -m orchestrator.run --days 3 --seed 1 --mode fake

# Experiment runner (autopilot or stub conditions)
python -m experiments.runner --condition autopilot --days 21 --seed 1
```

Live LLM mode (uses your Groq keys and quota):

```bash
python -m orchestrator.run --days 3 --seed 1 --mode groq --log logs/agent_calls.jsonl
# optional: --reasoning-effort medium   (default low)
```

Dashboard (two terminals, from the repo root):

```bash
# Terminal 1 — API; --days N pre-plays N autopilot days (0 = start at day 0)
python -m api.serve --days 0 --seed 1 --port 8000
# or: uvicorn api.main:app --reload --port 8000   (fresh town, seed 1)

# Terminal 2 — frontend
cd frontend
npm install
npm run dev        # http://127.0.0.1:5173
```

The dashboard's default next-day step is an autopilot day; selecting the
stub/Groq agent mode routes the step through `POST /tick/llm` instead. API
docs are at `http://127.0.0.1:8000/docs`. The frontend API base defaults to
`http://127.0.0.1:8000` and can be overridden with `VITE_API_BASE_URL` in
`frontend/.env.local`.

MCP server (standalone; not used by the Groq runner):

```bash
python -m mcp_server.server                                  # stdio, fake world
python -m mcp_server.server --real                           # stdio, real engine
python -m mcp_server.server --transport streamable-http --port 8001
```

## Tests

```bash
python -m pytest -q
```

## Project structure

```text
world/          engine: ledger, state, market, rent, actions, disasters, metrics
contracts/      shared schemas (Observation, ToolResult, snapshots)
agents/         personas, LangGraph agent loop, tools, stub LLM, fake world
orchestrator/   world graph, Groq key pool, CLI runner
mcp_server/     MCP interface to the tool layer (standalone)
api/            FastAPI dashboard API
frontend/       React + Vite + Three.js 3D dashboard
experiments/    condition runner (autopilot/stub, checkpoints, JSON out)
logs/           run logs (git-ignored)
```

## Limitations / not wired

- **MCP is not in the live agent path.** A real MCP server exists and is
  tested, but Groq/stub agents call `agents/tools.py` functions directly in
  process. Nothing in `orchestrator/` or `agents/graph.py` opens an MCP
  client session.
- **Stub and autopilot are not LLM behaviour.** Stub mode is deterministic
  rules behind the LLM interface; autopilot is a seeded-random scripted
  chooser that bypasses the agent layer. Results from either say nothing
  about how LLM agents behave — only `--mode groq` (or the dashboard's
  Groq mode) does.
- **Economy numbers are placeholders.** Wages, prices, starting cash, run
  length, and similar constants in `world/config/economy.py` are marked
  `PLACEHOLDER` and have not been tuned/calibrated.
- **Dashboard state is in-memory.** Restarting the API resets the town
  (with `--reload`, every code change does too); there is no persistence
  across server restarts beyond checkpoints/logs you save yourself.
- **Setup friction:** two Python requirements files must both be installed
  (see Setup), and the root one is UTF-16-encoded. The frontend needs its
  own `npm install`.
- Agent figures in the 3D view stand at workplaces with an idle wander;
  positions are visual only, not simulation state.

## Environment variables

| Name | Used for |
|---|---|
| `AGENT_1` … `AGENT_20` | Groq keys, blocks of five per account (primary format) |
| `GROQ_ACCOUNT_1_KEYS` … `GROQ_ACCOUNT_4_KEYS` | Alternative comma-separated keys per account |
| `GROQ_API_KEY_1` … `GROQ_API_KEY_4`, `GROQ_API_KEY` | Legacy key format |
| `GROQ_REASONING_EFFORT` | `low` (default) or `medium`; CLI flag wins |
| `GROQ_TPM_LIMIT`, `GROQ_PACING_FRACTION`, `GROQ_RPM_LIMIT`, `GROQ_DAILY_BUDGET_TOKENS`, `GROQ_MAX_IN_FLIGHT` | Optional key-pool pacing/budget tuning |
| `VITE_API_BASE_URL` | Frontend override for the API base URL |
