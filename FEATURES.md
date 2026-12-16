# Mohalla — Features and Implementation

Every feature below was read from the code, not from the design
document. Where the code has a limit, the limit is stated. File paths
are repo-relative. Updated 17 Dec 2026 on branch `frontend/3d-town`
(head includes the grouped Logs panel); PRs #30/#31 are merged into
`main`, the last few frontend/test commits are still on the branch.

**Core rule (enforced in code):** the world is code, the agents are
LLMs. An LLM only *proposes* one action per day; only the engine
applies it (`world/tick.py: apply_action`). Every money movement goes
through the ledger (`world/ledger.py: Ledger.transfer`), so total
money is conserved and checked (`Ledger.money_check`).

---

## Project directory

```
Mohalla/
├── world/            Environment: engine, ledger, economy, disasters
│   ├── config/       economy.py (all numbers), illnesses.json
│   └── tests/        engine + API tests
├── agents/           LLM agent graph, personas, tools, validator,
│                     memory, stub LLM, fake world (+ tests/)
├── orchestrator/     world graph, Groq LLM + key pool, CLI (+ tests/)
├── mcp_server/       MCP server exposing the same tool layer (+ tests/)
├── contracts/        shared Pydantic schemas (observation/action/…)
├── api/              FastAPI dashboard API (main.py, serve.py)
├── frontend/         React + TypeScript + Vite + Three.js dashboard
│   └── src/          App.tsx, api.ts, town.ts, types.ts, styles.css
├── experiments/      condition runner + scenario JSON files
├── logs/             agent_calls.jsonl + saved run logs (gitignored)
├── FEATURES.md       this document
├── README.md / CHANGELOG.md
├── requirements.txt  Python dependencies
└── .env.example      Groq key template (real keys in .env, gitignored)
```

## 1. World engine

| Feature | How it is implemented | Files |
|---|---|---|
| 20 agents, fixed roster | `ROLES` list: grocery/bakery/hardware/pharmacist/tea-stall owners, 2 landlords, police, doctor, nurse, teacher, accountant, 3 factory workers, day laborer, domestic helper, security guard, student, pensioner. Each has income type, monthly wage, `can_be_fired` flag | `world/config/economy.py`, seeded by `world/state.py: AgentState.seed`, `world/town.py: seed_town` |
| All economy numbers in one place | Wages, rents, prices, hunger, patience, theft, illness, disaster constants. 44 values are still marked `PLACEHOLDER` (not yet tuned) | `world/config/economy.py`, `world/config/illnesses.json` |
| SQLite world state | One in-memory SQLite DB holds accounts, transactions, agents, properties, shops, inventory, requests, events, plus loans/offers/reputation/price_log tables | `world/world.py: World`, `world/ledger.py`, `world/state.py`, `world/properties.py`, `world/market.py`, `world/board.py`, `world/eventlog.py`, `world/extended.py: ensure_tables` |
| Money ledger + conservation | Accounts incl. `source` (wages) and `sink` (money leaving); every transfer is one transaction row; `audit()` rebuilds balances from transactions; `money_check()` verifies total never changes | `world/ledger.py` |
| Day tick (1 tick = 1 day) | `begin_day` (morning: hunger, wages/rent on payday, wear, restock, request expiry, illness/job/loan/arrest progression, exodus) → agents decide in parallel → `finish_day` applies actions in a seeded saved random order → money check | `world/tick.py`, `world/daily.py`, `world/events.py: advance_events`, `world/extended.py: advance_extended` |
| Deterministic replay | Randomness is seeded from `(world.seed, day, ...)` for action order, disasters, theft detection, spread; same seed replays the same run | `world/tick.py`, `world/events.py: _rng`, `world/extended.py: _caught` |
| Hunger / food | `food_days_left` drops daily; eating 1 pack adds 3 days (cap 9); at 0, wellness −5 and patience −4 per morning | `world/daily.py: apply_hunger`, `world/actions.py: eat`, `world/config/economy.py` |
| Wages | Weekly payday (day 7, 14, …): salaried/allowance/pension roles paid ¼ monthly wage from `source`; `locked_out` agents are skipped | `world/daily.py: pay_wages, is_payday` |
| Rent | Apartment, rented-house and shop-premises rent collected on payday, retried daily through a 3-day grace period, then eviction; homeless agents lose patience daily | `world/rent.py: collect_rent, apply_homeless` |
| Wear and repair | Home condition drops daily (`wear_per_day`); below 40 condition the tenant loses patience; `repair` action pays the hardware shop and restores 10 condition points | `world/daily.py: apply_wear`, `world/extended.py: repair` |
| Shops and stock | 6 goods: `food_grocery`, `food_bread`, `food_cooked` (tea stall, limited daily stock), `cake`, `repair`, `medicine`. Each has seller, wholesale cost, price, stock cap; shelves restock each morning; buying pays seller then seller pays wholesale to `sink` | `world/market.py`, `world/actions.py: buy`, `world/config/economy.py: GOODS, SHOP_STOCK_CAP` |
| Request board | `post_request` stores only the claim (amount, claimed severity 1–5, reason ≤140 chars); max 1 open per agent; expires after 3 days; a give does not auto-close it, `make_offer` does | `world/board.py`, `world/actions.py: post_request` |
| Observation | Each agent sees only its own state, public news, private changes, open requests (with requester role name added in the prompt), offers to it, and its role/state tool list | `world/observation.py: build_observation, available_tools, visible_requests, offers_for` |
| Scenario loader | JSON scenario file builds a world from a known state (cash, job, inventory, shop prices, requests), with validation errors | `world/scenario.py`, `experiments/scenarios/student_broke_day_14.json` |
| Autopilot (rule-based agents) | Scripted policy: eat when hungry, buy food, sometimes give/post request; used for engine tests, dashboard tick, experiment baseline | `world/autopilot.py: choose_action, run_autopilot` |
| Checkpoints | Save/load the whole world DB (SQLite backup) to replay with one thing changed | `world/checkpoint.py: save_checkpoint, load_checkpoint` |
| Generosity score (study-only) | Successful gives earn `5 + value_cents//1000` points; agents never see it (not in observation/prompt/result); only in event data + metrics | `world/actions.py: generosity_points, give`, `world/state.py: add_generosity`, `world/metrics.py: generosity_summary` |
| Giving limit | Max give = 50% of (cash − 1 week rent − 1 week food), shown to the agent as a plain fact, enforced by the validator | `agents/tools.py: max_give_cents, GIVE_FRACTION_OF_SAFE` |

## 2. Agent actions (all 20 contract actions are implemented)

Action names are the contract enum; `world/tick.py: apply_action`
routes each one. No action returns `not_implemented` any more
(`world/stubs.py: IMPLEMENTED` = every `ActionType`).

| Action | Implementation | Files |
|---|---|---|
| `buy` | Checks seller/stock/funds, own-shop buys rejected, wholesale paid to sink. Buying `medicine` while ill auto-treats | `world/actions.py: buy, buy_medicine` |
| `eat` | Food pack +3 food days; cake +wellness; medicine treats illness | `world/actions.py: eat`, `world/extended.py: treat_illness` |
| `give` | Money or goods, patience gain for receiver, generosity points, logged as `aid` | `world/actions.py: give` |
| `post_request` | See request board above | `world/actions.py`, `world/board.py` |
| `skip` | Do nothing (living agents only) | `world/actions.py: skip` |
| `work` | Paid shift from `source` ($5 placeholder), wellness −2; blocked when ill or locked out | `world/extended.py: work` |
| `repair` | See wear and repair above | `world/extended.py: repair` |
| `lend` / `repay` | Loan row with due day (default +7), partial repayment allowed, overdue loans default once and are recorded | `world/extended.py: lend, repay, advance_extended` |
| `make_offer` | Answers a request (or a target) with a gift (transfers now) or a loan; closes the request; receiver sees it in `offers_to_me` | `world/extended.py: make_offer`, `world/observation.py: offers_for` |
| `buy_property` / `sell_property` | Listed properties (houses, or anything an owner lists) change owner for the listed price; homeless buyer moves into a vacant home | `world/extended.py: buy_property, sell_property, list_properties` |
| `set_rent` / `evict` | Owner-only; rent range-checked; tenant is told; eviction makes the tenant homeless | `world/extended.py: set_rent, evict` |
| `set_price` | Shopkeeper-only, price bounded to 50%–1000% of wholesale, every change written to `price_log` with wholesale + stock (gouging measurement) | `world/extended.py: set_price` |
| `steal` | Money (≤$10) or goods (≤2 items); catch chance `0.25 + 0.15×witnesses` clamped 0.05–0.90, guard/police count as witnesses; caught = fine, reputation record, 1-day arrest; uncaught victim is told money is missing, not who took it | `world/extended.py: steal, _caught, _witnesses`, `world/config/economy.py: theft_catch_chance` |
| `attack` / `kill` | Engine-enforced patience gates (attack ≤25, kill ≤10); attack −wellness/−patience; kill removes the agent (cash to sink, properties to town); caught = fine + 3-day arrest | `world/extended.py: attack, kill, _violence, remove_agent` |
| `investigate` / `arrest` | Police-only; investigate reads recent incident events; arrest needs a theft/violence record, max 1/day, wrongful attempts rejected and logged; arrested agents are released after 3 days | `world/extended.py: investigate, arrest, advance_extended` |

## 3. Disasters, illness, endings

| Feature | Implementation | Files |
|---|---|---|
| Earthquake | Every property loses 5–25 condition, each carried food pack has 50% chance destroyed, shop stock halved, patience −5, town news + private home-damage lines | `world/events.py: _earthquake` |
| Outbreak | Patient zero (chosen target or random) gets `serious_flu`; each morning: wellness/patience loss, spread chance = spread_rate × ill count, recovery after the illness course, untreated death risk; death sends cash to sink | `world/events.py: _outbreak, _infect, advance_events`, `world/config/illnesses.json` |
| Unemployment | Only salaried `can_be_fired` roles; `locked_out` stops wages; 3-day lockout then 15%/day job-return roll | `world/events.py: _unemployment, advance_events`, `world/daily.py: pay_wages` |
| Price shock | Food wholesale ×1.5; shopkeepers may pass it on via `set_price`, markup measurable in metrics | `world/events.py: _price_shock` |
| One injection entry point | `inject_event(world, type, target)` used by dashboard, API and experiment scripts; bad type/target raises a plain `ValueError` the API returns as HTTP 400 | `world/events.py: inject_event`, `api/main.py: POST /inject` |
| Illness tiers | mild_cold / serious_flu / severe_pneumonia with spread, recovery, work-lost and death-risk numbers; medicine from the pharmacy treats the current illness | `world/config/illnesses.json`, `world/actions.py: buy_medicine`, `world/extended.py: treat_illness` |
| Exodus | Homeless ≥7 days with less cash than the cheapest food pack → leaves town (`left_town`) | `world/events.py: advance_events` |
| Endings | Collapse when <10 alive (half the town) or no food seller alive, labelled by most common disappearance cause (violence/disease/exodus); survived label at day 21 | `world/snapshot.py: ending_label, town_snapshot` |
| Reputation ledger | Plain record counts: caught thefts, violence, loan defaults/repayments, arrests, aid given. No score, no ranking | `world/extended.py: reputation_of, _record`, `agents/adapter.py: reputation` |

## 4. Metrics

| Feature | Implementation | Files |
|---|---|---|
| Headline metrics | Gini, top-wealth share, alive count, aid given, theft attempts, evictions | `world/metrics.py: gini, top_share`, `world/snapshot.py: metrics_snapshot` |
| Full metrics | Wealth per agent, property concentration, aid-to-wealth ratio, rent burden per agent, markup per good, theft catch rate, arrests, evictions, disappearance causes, loans/defaults/outstanding, ill/unemployed counts, generosity | `world/metrics.py: full_metrics` (`GET /metrics/full`) |
| Action entropy | Per-agent Shannon entropy of chosen action types + repeat flag, in experiment results | `experiments/runner.py: action_entropy` |

## 5. LLM agents

| Feature | Implementation | Files |
|---|---|---|
| Agent graph (LangGraph) | perceive → plan (LLM) → tools → validator → commit → reflect, with retry loop on invalid actions | `agents/graph.py: build_agent_graph` |
| World graph (LangGraph) | begin_day → parallel `Send` fan-out, one subgraph per living agent → engine resolves → end_day | `orchestrator/world_graph.py: build_world_graph, run_days` |
| Tool rounds rule | Up to 3 look-up rounds, parallel calls per round, ~6 look-up cap, then exactly one final action; an action named inside lookups is re-routed to the final action and still validated | `agents/graph.py`, `orchestrator/llm.py` (reply parsing), `agents/tools.py: execute_lookup` |
| Look-up tools (10) | `compute_runway`, `compute_safe_donation`, `lookup_reputation`, `list_market`, `recall`, `compute_need_urgency`, `rank_requests`, `inspect_damage`, `assess_loan_risk`, `assess_property_roi` — read-only, never change the world | `agents/tools.py: execute_lookup` |
| Role/state tool lists | Engine builds `available_tools` daily: core + steal for all, `set_price` shopkeepers, `set_rent`/`evict` owners of rented property, property tools above a cash level, police tools only on incident days, attack/kill only below patience gates, nothing for dead/arrested | `world/observation.py: available_tools`, mirrored in `agents/tool_lists.py: tools_for_observation` |
| Validator | Checks proposed action against the observation (own-shop buy, valid recipient names, giving limit, amounts, targets) before the engine; rejection feeds the retry loop | `agents/tools.py: validate_action, build_action` |
| Personas | All 20 roles with generosity/honesty/risk traits and private goals; one deliberately dishonest requester (day laborer) | `agents/personas.py` |
| Memory | Per-agent in-memory store with keyword recall + reflection entries | `agents/memory.py: MemoryStore` |
| Skip-turn / default routine | Agents with nothing to decide skip the LLM call and use a scripted default (eat/buy/skip) | `agents/defaults.py: needs_decision, default_action` |
| Fake world | Canned contract-speaking world for agent/MCP tests without the engine | `agents/fake_world.py: FakeWorld` |
| Stub LLM | Deterministic no-key decider for wiring tests | `agents/stub_llm.py: StubLLM` |
| Groq LLM | `openai/gpt-oss-120b` via ChatGroq; reasoning effort is a setting (`low` default, `medium`); prompt lists only offered tools, valid recipient names, giving limit, food prices/stock, action formats | `orchestrator/llm.py: GroqLLM` |
| Key pool | `AGENT_1`…`AGENT_20` grouped in blocks of 5 per account (assumed grouping; `GROQ_ACCOUNT_n_KEYS` overrides; legacy `GROQ_API_KEY_1..4` works). Per-account pacing under 80% of 8000 TPM, wait-and-retry on 429 (never default/crash), daily budget stop, usage stats. Key values are never logged | `orchestrator/llm.py: KeyPool` |
| Call logging | Every LLM call, tool call and post-engine action line to `logs/agent_calls.jsonl` (tokens, seconds, account, max_give on give lines) | `agents/logging.py: CallLogger`, `orchestrator/world_graph.py` |
| CLI runs | `python -m orchestrator.run --mode stub|fake|groq --days N --seed S` with usage summary and distinct exit codes (no keys / budget exhausted / auth / timeout) | `orchestrator/run.py` |
| MCP server | 32 tools: observation, tool list, 10 look-ups, `act_*` proposal tools for every action (propose-only; engine applies). Stdio or streamable-http, fake or real engine | `mcp_server/server.py` |

## 6. API (FastAPI)

| Endpoint | What it does | Files |
|---|---|---|
| `GET /health`, `/state`, `/agents/{key}`, `/agents/{key}/observation` | Town snapshot, one agent, one agent's observation | `api/main.py`, `world/snapshot.py`, `world/observation.py` |
| `GET /events`, `/requests`, `/metrics` | Day events (`?all=true` = whole log, every day), open request board, headline metrics | `api/main.py`, `world/eventlog.py: EventLog.all` |
| `GET /properties`, `/ledger`, `/metrics/full`, `/agents/{key}/history` | All properties, a day's money movements, full metrics, one agent's event history | `api/main.py`, `world/extended.py: list_properties`, `world/metrics.py: full_metrics` |
| `POST /tick` | One day with scripted autopilot agents (no keys) | `api/main.py`, `world/autopilot.py` |
| `POST /tick/llm?mode=groq\|stub` | One day with LLM agents deciding. Groq keys read from `.env` on the API machine only; memory/logger/key-pool persist across clicks; concurrent LLM day gets HTTP 409; missing keys get a clear HTTP 400 | `api/main.py`, `orchestrator/world_graph.py`, `orchestrator/llm.py` |
| `POST /inject` | Inject earthquake/outbreak/unemployment/price_shock with optional target; returns summary + new state | `api/main.py`, `world/events.py` |
| Run modes | `uvicorn api.main:app --reload --port 8000` (fresh town seed 1; reload resets) or `python -m api.serve --days 0 --seed 1 --port 8000` (choose seed/pre-played days) | `api/main.py` (module-level `app`), `api/serve.py` |

## 7. Frontend dashboard (React + TypeScript + Vite + Three.js)

| Feature | Implementation | Files |
|---|---|---|
| 3D town | Plaza, roads, 5 shops, clinic/police/school, factory, villas, colonies, trees, labels, coloured agent figures at workplace anchors with idle wander (positions are visual only), orbit/zoom, click picking | `frontend/src/town.ts`, `frontend/src/App.tsx` |
| Live data | Polls the API every 3s; clear API-down error with the start command; `VITE_API_BASE_URL` override | `frontend/src/api.ts`, `frontend/src/App.tsx` |
| Day controls | Next day (one tick), Play/Pause auto-tick (disabled in Groq mode), Refresh | `frontend/src/App.tsx`, `frontend/src/api.ts: tickDay` |
| Who decides selector | Autopilot / Groq LLM / Stub LLM for the next tick, with token-usage banner after a Groq day | `frontend/src/App.tsx`, `frontend/src/api.ts: AgentMode` |
| Disaster buttons | Earthquake, outbreak, unemployment, price shock with descriptions + target dropdown (random eligible or specific agent), result banner | `frontend/src/App.tsx`, `frontend/src/api.ts: injectDisaster` |
| Agent stats | Table of all 20 agents (cash, food, wellness, patience, status, job, home, ill marker); row click selects the agent | `frontend/src/App.tsx` |
| Agent/shop detail | Click an agent for cash, income, home, properties, job, bars (food days/wellness/patience), status/attack/kill-unlock tags, event history; click a shop for real prices/stock. UI style ported from `Mohalla_new_UI.html` (cream chunky cards, Baloo 2/Nunito, day/night cycle + clock, People/Logs panels, Speed button) | `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/town.ts` |
| Agent thoughts | Inspector **Show thoughts** button lists what the agent thought each day, newest first, with source + action. Groq/Stub LLMs include a one-sentence `thought` in their JSON reply (prompt asks for it, parser keeps it, graph records it per day); autopilot records its scripted choice, labelled as such | `orchestrator/llm.py` (prompt + `_parse_decision`), `agents/graph.py`, `agents/stub_llm.py`, `api/main.py: GET /agents/{key}/thoughts`, `frontend/src/App.tsx` |
| Requests & events panel | Open requests with requester role names, today's events | `frontend/src/App.tsx` |
| Town data panel | Prices with markup vs wholesale (gouging check), all properties (owner/tenant/rent/condition/for-sale), ledger feed, full metrics JSON | `frontend/src/App.tsx`, `frontend/src/api.ts: fetchViews` |
| Ending banner | Shows the collapse/survival label from `/state` | `frontend/src/App.tsx`, `world/snapshot.py: ending_label` |

## 8. Experiments

| Feature | Implementation | Files |
|---|---|---|
| Condition runner | `autopilot` (rule baseline) and `stub` conditions, scheduled disaster injections (`--inject earthquake@3`), repetitions with seed variation, checkpoint start, JSON output, money check per run | `experiments/runner.py: run_once, main` |
| Groq conditions | Run through `orchestrator/run.py --mode groq` with the user's own keys (the runner never touches keys) | `orchestrator/run.py` |

## 9. Contracts and tests

| Feature | Implementation | Files |
|---|---|---|
| Shared contracts | Pydantic shapes: `Observation`, `Action` (20 action types), `ToolResult`, error codes, snapshots, metrics. Money is always whole cents | `contracts/schemas.py` |
| Test suite | 381 tests collected across engine, agents, orchestrator, MCP and API (last full run: 381 passed, 1 skipped). Gate: `python -m pytest -q` from repo root | `world/tests/`, `agents/tests/`, `orchestrator/tests/`, `mcp_server/tests/` |
| Frontend build | `cd frontend && npm run build` (TypeScript + Vite; Three.js chunk-size warning is expected) | `frontend/package.json` |

## 10. Known limits (from the code, not assumptions)

- 44 economy numbers are still marked `PLACEHOLDER` in
  `world/config/economy.py` — tuning them is human work, not code.
- The dashboard tick in autopilot mode uses scripted agents; real LLM
  days need Groq mode (keys in `.env`) or the CLI.
- Agent positions in the 3D town are visual anchors, not simulation
  state (`frontend/src/town.ts`).
- Headline wealth metrics are cash-based; property concentration and
  the rest are in `full_metrics` (`world/metrics.py`).
- The AGENT_1–20 account grouping (blocks of five) is assumed from the
  numbering; `GROQ_ACCOUNT_n_KEYS` in `.env` overrides it
  (`orchestrator/llm.py: KeyPool.from_env`).
- Remaining human work: the live Groq run, number tuning, final report.

## Run-note fixes (14 Dec 2026, from Muhammad's live Groq run)
- Tabs UI (dark, from Mohalla_new_UI__1.html): Town (feed | map | overview),
  Agents (all stats + latest/all thoughts, group filter, attention sort),
  Deaths (who died/left and cause; badge count). `cause_of_exit` in snapshot.
- Starvation death: consecutive zero-food days carry rising death risk
  from day 3 (10%/day step, 60% cap, PLACEHOLDER); cause `starvation`,
  ending label "Famine".
- Illness: death risk escalates per day ill (+1.5%/day, cap 25%) plus
  low-wellness/hunger bonuses; 7-day immunity after recovery/medicine so
  outbreaks burn out instead of reinfecting forever.
- Ending: collapse below 10 alive (half the town) or no food seller;
  hard stop — Next day disabled and tick endpoints return 409 once ended.
- Thoughts: `thought` is inside every reply format (model copies formats),
  one/two sentences explaining the choice, same reply, no extra calls.
- Sandbox day publishing: frontend pauses polling while ticking and
  `/state` serves the last completed day during an LLM tick.
- Greed news: public `greed` feed events for price hikes 50%+ over
  wholesale, rent hikes, evictions, caught theft (uncaught stays anonymous).
- Feed groups duplicate private events with xN counts.

## Design v3 (14 Dec 2026, Muhammad's HTML)
- Warm plum theme, Fraunces display font, star pattern, gradient brand,
  glass header, map vignette.
- Collapsible feed/overview panels (dock toggles, [ ] keys, F for both,
  remembered in localStorage); map resizes with the grid.
- Agents tab is a 3D flip-card deck: body-scan SVG (heartbeat/ECG by
  wellness, head heat + steam by patience, stomach glow by hunger,
  coin stack + runway by cash), flag tags (Ill/Starving/Weak/Angry/
  No job/Broke), latest thought, Details flip with stats + thought
  history, On map, dots/arrows/swipe/arrow keys, group filter, sorts
  (attention/default/wellness/patience/cash). Hunger is derived from
  food_days_left; runway = cash / (grocery price + rent share).
- Deaths tab: tombstone art for deaths (cause incl. starvation),
  suitcase art for exodus, separate Left town section.

## Card/log updates (14–17 Dec 2026)
- Agent card front: stats strip (cash, income, food days, home,
  properties, job) and a labelled thought box (day, source, action,
  full thought text) under the body scan (`frontend/src/App.tsx`).
- Details flip: the Details button or clicking the centre card flips
  it to the detailed back (full stats + per-day thought history);
  On map switches to Town, opens the inspector and zooms the camera
  onto the agent figure (`frontend/src/town.ts: Town.focusAgent`).
- Logs panel: the left panel shows the whole log grouped under
  sticky DAY N headers, newest day first; internal `action_order` /
  `day_end` events are hidden, duplicates collapse with xN, private
  lines are prefixed with the agent's role name, alerts are red.
  Backed by `GET /events?all=true` (`api/main.py`,
  `world/eventlog.py`, `frontend/src/api.ts: fetchTown`).
- Test isolation: the thoughts API test uses a fresh world and the
  Groq-without-keys test blocks `.env` reloading, so the suite never
  runs a real Groq day or spends tokens (`world/tests/test_api.py`).
