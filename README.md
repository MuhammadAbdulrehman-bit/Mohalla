# Mohalla

A simulated town of 20 LLM agents with jobs, rent, shops, and neighbours who can help, lend to, cheat, or hurt each other. We study how agents decide to give aid after a disaster.
Course project for AIDC4023 Agentic AI, Shifa Tameer-e-Millat University.

**The one rule: the world is code, the agents are LLMs.**
An agent can only ask for an action. Only the world engine can make it real. If it is not in the ledger, it did not happen.

Full design: see the Mohalla Design Document (the team Claude Project / shared folder).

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
| `world/` | engine, ledger, rules, economy numbers, events, tests | Muhammad Abdul Rehman |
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
- Agents change the world only through tools that return a **ToolResult** (success or an error code).
- The dashboard reads the world only through the **API**. It never touches the engine.

All three shapes live in `contracts/schemas.py`.

---

## 4. Team rules (so we do not clash)

1. **Money is always whole cents** (`$12` is stored as `1200`). Only the dashboard turns cents into dollars for display.
2. **`contracts/` changes need all three people to agree.** Use a pull request and wait for both teammates to approve.
3. **Numbers live in one place:** `world/config/economy.py`. Do not put numbers in the engine code. Anything marked `PLACEHOLDER` is a first guess and may change.
4. **Run the tests before every push:** `python -m pytest -q`. If a test fails, do not push.
5. **Pull before you push:** `git pull`.
6. **Never commit** `.env`, `.venv`, or database files.
7. **Only the engine writes to the database.** Agents and the API only read.
8. **Tell the team before you rename or delete** a shared name (a field, an error code, a tool).

---

## 5. Day in the life of the simulation

1. Engine does automatic things (wages, rent, illness, scheduled events).
2. All agents decide at once, using tools.
3. Engine applies the actions in a saved random order.
4. Engine resolves theft, violence, arrests, deaths.
5. Day log is written. The next day starts.

One tick equals one simulated day. Payday is day 7 of each week.

---

## 6. Where to look when something is wrong

| Problem | Look in | Owner |
|---|---|---|
| Money is wrong, balances do not match | `world/` (ledger, engine) | Muhammad Abdul Rehman |
| An action was rejected | the `error_code` in the ToolResult | Muhammad Abdul Rehman |
| Wages, rent, or prices feel unfair | `world/config/economy.py` | Muhammad Abdul Rehman |
| Dashboard shows wrong or old data | `api/`, then `frontend/` | Muhammad Abdul Rehman, then Abdul Wahab |
| An agent acts strangely or repeats itself | `agents/` | Arsal |
| Rate limit or key errors | `orchestrator/` | Arsal |
| A tool is missing or has wrong inputs | `mcp_server/`, then `contracts/` | Arsal, then all three |
| A data shape does not match between parts | `contracts/` | all three |

---

## 7. Status

- [x] Repo base, folders, `.gitignore`, `.env.example`
- [x] `world/config/economy.py` (all numbers, with tests)
- [x] `contracts/schemas.py` (DRAFT, needs team agreement)
- [x] Ledger (SQLite)
- [x] Engine v0 (`world-v0.1`)
- [x] API (read-only `GET` endpoints + `/docs`)
- [ ] Agents, MCP tools, dashboard