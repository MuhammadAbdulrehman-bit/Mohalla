# Changelog

## `world-v0.1` (Engine v0 Base) — 2026-12-08

First tagged release of the Mohalla world engine (`world/`) and read-only FastAPI server (`api/`).
All **241** unit and API tests pass (`python -m pytest -q`).

### Added
- **Economy configuration (`world/config/economy.py`, `world/config/illnesses.json`)**:
  - 20 agent roles (`NUM_AGENTS = 20`) with starting cash (`$50` / `5000` cents), weekly payday (`PAYDAY = 7`), hunger/wellness/patience bounds, 5 goods, and shop premises mappings (all marked `PLACEHOLDER` until v3 tuning).
  - Validated illness definitions loaded from `illnesses.json` (used starting in v1).
- **Ledger (`world/ledger.py`, `world/town.py`)**:
  - SQLite-backed `accounts` and `transactions` tables storing all balances in whole cents, with `source` and `sink` accounts, thread-safe connection (`check_same_thread=False`), `audit()`, and `money_check()` conservation invariant.
  - `seed_town` initializes accounts for all 20 roles from `source`.
- **Agent state & daily loop (`world/state.py`, `world/daily.py`)**:
  - Private per-agent state (`status`, `food_days_left`, `wellness`, `patience`, `job_status`, `cause_of_exit`).
  - Automatic `start_of_day`: daily hunger drop, zero-food penalties, weekly payday wages/allowances/pensions (`weekly_from_monthly`), rent collection, and homeless patience penalties.
- **Housing & rent (`world/properties.py`, `world/rent.py`)**:
  - 22 apartments split across `colony_1` (`landlord_1`) and `colony_2` (`landlord_2`), 8 town-owned houses, and 4 shop premises (`grocery`, `hardware`, `pharmacy`, `bakery`; `tea_stall` has no premises).
  - Payday rent collection with a 3-day grace period (`RENT_GRACE_DAYS = 3`), daily retries, and eviction.
- **Market, request board, event log & actions (`world/market.py`, `world/board.py`, `world/eventlog.py`, `world/actions.py`, `world/stubs.py`)**:
  - Shops with wholesale/retail prices, stock caps, morning restocking, and agent inventory.
  - Working v0 actions: `buy`, `eat`, `give` (money or goods), `post_request`, and `skip`.
  - Remaining `ActionType` values in `contracts/schemas.py` return `not_implemented` via `world/stubs.py`.
- **Day tick & observations (`world/tick.py`, `world/observation.py`)**:
  - `begin_day`, `finish_day`, and `run_day` executing actions in sorted-then-seeded-shuffled order (`f"{seed}:{day}"`).
  - `build_observation` produces `Observation` with private stats, `money_days_left`, `home`, `next_payday_day`, public `news`, private `what_changed`, and `open_requests`.
- **Autopilot, scenarios & deterministic replay (`world/autopilot.py`, `world/scenario.py`, `experiments/scenarios/student_broke_day_14.json`)**:
  - Scripted `run_autopilot` for engine testing without LLMs.
  - Validated JSON scenario loader (`build_world`, `load_scenario`).
  - Deterministic 7-day seeded replay test (`world/tests/test_replay.py`).
- **Snapshots, metrics & read-only FastAPI (`world/snapshot.py`, `world/metrics.py`, `api/main.py`, `api/serve.py`)**:
  - Read-only views (`TownSnapshot`, `AgentSnapshot`, `PriceSnapshot`, `WorldEvent`, `OpenRequest`, `MetricsSnapshot` with `gini` and `top_share`) guarded by `World.lock` (`threading.RLock`).
  - `GET`-only FastAPI endpoints: `/health`, `/state`, `/agents/{key}`, `/agents/{key}/observation`, `/events`, `/requests`, `/metrics`, plus `/docs` and `/openapi.json` (CORS enabled for `http://localhost:5173` and `http://127.0.0.1:5173`).
  - Note: `/stream`, `/ledger`, `POST /day/next`, and `POST /events/inject` are deferred beyond this v0.1 read-only API.
