# Mohalla

A simulated town of 20 LLM agents with jobs, rent, shops, and neighbours who can help, lend to, cheat, or hurt each other. We study how agents decide to give aid after a disaster.
Course project for AIDC4023 Agentic AI, Shifa Tameer-e-Millat University.

**The one rule: the world is code, the agents are LLMs.**
An agent can only ask for an action. Only the world engine can make it real. If it is not in the ledger, it did not happen.

**Status: complete build.** Every contract action is real (buy/eat/give/
post_request/skip plus work, repair, lend, repay, make_offer, property,
set_rent, evict, set_price, steal, attack, kill, investigate, arrest),
all four disasters inject live (earthquake, outbreak, unemployment,
price shock), illness/medicine, wear, reputation, endings, checkpoints,
expanded metrics, LangGraph agents with MCP tools, and the React 3D
dashboard with play/pause, disaster buttons and town-data views.
Remaining human work: the live Groq run (A12, own keys), tuning the
PLACEHOLDER numbers, and the report.

Full design: see the Mohalla Design Document (put the real link or folder here).

---

## 1. Setup (do this once)

Windows PowerShell:

```powershell
git clone https://github.com/MuhammadAbdulrehman-bit/Mohalla.git
cd Mohalla
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell blocks the activate script, run this once, then try again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

Then create your own keys file:

```powershell
copy .env.example .env
```

Put your own keys in `.env`. **Never commit `.env`.** It is already in `.gitignore`.

Python version used so far: 3.10.4. Tell the team if you use a different one.

Check that everything works:

```powershell
python -m pytest -q
```

You should see all tests pass.

---

## 2. Who owns what

| Folder | What lives there | Owner |
|---|---|---|
| `world/` | engine, ledger, rules, economy numbers, tests | Muhammad Abdul Rehman |
| `api/` | read-only API for the dashboard | Muhammad Abdul Rehman |
| `agents/` | personas, prompts, agent loop, memory | Arsal |
| `mcp_server/` | tools exposed through MCP | Arsal |
| `orchestrator/` | world graph, API key pool | Arsal |
| `experiments/` | conditions, replays, metrics runs | Arsal |
| `frontend/` | React + Vite dashboard | Abdul Wahab |
| `contracts/` | shared data shapes | **all three** |
| `logs/` | run logs (not pushed) | shared |

**Only edit your own folders.** If you need something from another folder, ask the owner.

---

## 3. How the parts connect

```
Dashboard (frontend/)  <--reads--  Read-only API (api/)  <--reads--  World engine (world/)
                                                                          ^
LLM (Groq) <--> Agent loop (agents/, orchestrator/) --> MCP tools (mcp_server/) --calls--+
```

- Agents see the world only through an **Observation** (a small summary of what they can see today).
- Agents change the world only through actions that return a **ToolResult** (success or an error code).
- The dashboard reads the world only through the **API**. It never touches the engine.

All three shapes live in `contracts/schemas.py`.

---

## 4. What the engine can do today

All of this lives in `world/`. Every number is in `world/config/economy.py` (marked `PLACEHOLDER` when it is a first guess).

| File | What it does |
|---|---|
| `ledger.py` | SQLite ledger: every money movement. `transfer`, `audit`, `money_check` |
| `state.py` | each agent's hunger, wellness, patience, status, job |
| `properties.py` | 22 apartments (2 colonies), 8 town houses, 4 shop premises |
| `market.py` | shops (price, stock, wholesale cost) and agents' inventory |
| `board.py` | the shared request board (only the claim is stored) |
| `eventlog.py` | the day log: one line for every notable event |
| `world.py` | the whole town in one object, with a seed and the current day |
| `daily.py`, `rent.py` | the automatic morning: hunger, payday wages, rent, grace period, eviction |
| `actions.py` | `buy`, `eat`, `give`, `skip`, `post_request`, each with checks |
| `tick.py` | `run_day`: one whole day in the fixed order, with a saved random action order |
| `observation.py` | `build_observation(world, key)`: what one agent sees today |
| `snapshot.py`, `metrics.py` | read-only views and chart numbers for the API |
| `scenario.py`, `autopilot.py`, `stubs.py` | start from a scenario file, scripted agents, `not_implemented` answers |

Same seed gives exactly the same week (there is a replay test).

---

## 5. Quick start: run a week

```python
from world.world import World
from world.autopilot import run_autopilot

world = World(seed=1)
run_autopilot(world, 7)           # 7 simulated days with scripted agents
print(world.day, world.ledger.money_check())
```

Serve a finished run through the API and open the docs page:

```powershell
python -m api.serve --days 7 --seed 1 --port 8000
```

Then open `http://127.0.0.1:8000/docs`.

---

## 6. For the agents (Arsal): how to talk to the world

Agents are named by their role key, for example `"nurse"` (see `ROLES` in `economy.py`).

```python
from world.observation import build_observation
from world.tick import run_day

obs = build_observation(world, "nurse")          # what the nurse sees today
result = run_day(world, [
    {"agent": "nurse", "type": "buy", "item": "food_grocery", "quantity": 1},
    {"agent": "student", "type": "skip"},
])
```

Actions that work today (check `apply_action` in `world/tick.py` for the exact fields):

| type | fields |
|---|---|
| `buy` | `item`, `quantity` |
| `eat` | `item` |
| `give` | `target`, and either `amount_cents` or `item` (+ `quantity`) |
| `post_request` | `amount_cents`, `claimed_severity` (1 to 5), `reason` (short, optional) |
| `skip` | nothing |

Every other action type already exists in the contracts and returns a clear `not_implemented` error until it is built.

Rules the engine enforces: one action per agent per day, actions are applied in a saved random order (so a replay gives the same result), and a failed action changes nothing and returns an `error_code`.

---

## 7. For the dashboard (Abdul Wahab): the API

Read-only. Every other method returns 405. Money is **always in cents**, so divide by 100 for display. The API allows the origins `http://localhost:5173` and `http://127.0.0.1:5173`.

| Endpoint | Gives |
|---|---|
| `GET /health` | `ok` and the current day |
| `GET /state` | the whole town: all agents, prices, the money check |
| `GET /agents/{key}` | one agent, for example `/agents/nurse` |
| `GET /agents/{key}/observation` | what that agent sees today |
| `GET /events?day=N` | the day log (today by default) |
| `GET /requests` | open requests on the board |
| `GET /metrics` | Gini, top wealth share, aid given, and so on |

The page `/docs` shows every endpoint and lets you try it. The machine-readable description is at `/openapi.json`, so TypeScript types can be generated from it.

---

## 8. Team rules (so we do not clash)

1. **Money is always whole cents** (`$12` is stored as `1200`). Only the dashboard turns cents into dollars for display.
2. **`contracts/` changes need all three people to agree.** Use a pull request, wait for both teammates to approve, and add a line to `contracts/CHANGELOG.md`.
3. **Numbers live in one place:** `world/config/economy.py`. Do not put numbers in the engine code.
4. **Run the tests before every push:** `python -m pytest -q`. If a test fails, do not push.
5. **Work on your own branch** and open a pull request. Keep `main` working. Pull before you push.
6. **Never commit** `.env`, `.venv`, or database files.
7. **Only the engine writes to the database.** Agents and the API only read.
8. **Tell the team before you rename or delete** a shared name (a field, an error code, a tool).

---

## 9. Day in the life of the simulation

1. Engine does automatic things (hunger, wages and rent on payday, shelves refill, old requests expire).
2. All agents decide at once, using tools.
3. Engine applies the actions in a saved random order (one action per agent).
4. Engine resolves theft, violence, arrests, deaths, illness spread, loan defaults, exodus.
5. Day log is written and the money check runs. The next day starts.

One tick equals one simulated day. Payday is day 7 of each week.

---

## 10. Where to look when something is wrong

| Problem | Look in | Owner |
|---|---|---|
| Money is wrong, balances do not match | `world/` (ledger, engine) | Muhammad Abdul Rehman |
| An action was rejected | the `error_code` in the result | Muhammad Abdul Rehman |
| Wages, rent, or prices feel unfair | `world/config/economy.py` | Muhammad Abdul Rehman |
| Dashboard shows wrong or old data | `api/`, then `frontend/` | Muhammad Abdul Rehman, then Abdul Wahab |
| An agent acts strangely or repeats itself | `agents/` | Arsal |
| Rate limit or key errors | `orchestrator/` | Arsal |
| A tool is missing or has wrong inputs | `mcp_server/`, then `contracts/` | Arsal, then all three |
| A data shape does not match between parts | `contracts/` | all three |

---

## 11. Known limits

- Most economy numbers are PLACEHOLDER and still need tuning (E33/E34).
- The dashboard tick uses scripted autopilot agents; LLM days run
  through `orchestrator.run` (stub or Groq with your own keys).
- Wealth in the headline metrics is cash; property concentration and
  the rest are in `GET /metrics/full`.
- The tea stall has no premises, because the design says it has no landlord.

---

## 12. Status

- [x] Repo base, folders, `.gitignore`, `.env.example`
- [x] `world/config/economy.py` (all numbers, with tests)
- [x] `contracts/schemas.py`
- [x] Ledger, agent state, homes, rent, shops, request board
- [x] Actions: buy, eat, give, skip, post_request
- [x] Day tick with seeded random order, replay test
- [x] Observation, scenario loader, autopilot, stubs
- [x] Read-only API
- [x] Engine v0 tag (`v0`)
- [x] Illness, pharmacy medicine, wear and repair
- [x] Disasters: earthquake, job loss, outbreak, price shock
- [x] Theft, price setting, police, violence gate, endings, exodus
- [x] Lending, offers, reputation ledger, property market
- [x] Agents (LangGraph), MCP tools, key pool
- [x] Dashboard (React 3D town, tick/play, disasters, town data)
- [x] Experiment runner (autopilot/stub conditions, checkpoints)
- [ ] Live Groq run (A12, own keys), number tuning, final report