# Mohalla Dashboard API (`api/`)

FastAPI server exposing the simulation state using the shared Pydantic models in `contracts/schemas.py`. Reads are read-only; the writes are `POST /tick` (forward exactly one day, scripted autopilot agents — no LLM, no Groq keys) and `POST /inject` (user-triggered disaster: earthquake, outbreak, unemployment, price shock — see `world/events.py`).

## Run locally

```powershell
python -m api.serve --days 7 --seed 1 --port 8000
```

- Interactive Swagger UI: `http://127.0.0.1:8000/docs`
- OpenAPI JSON schema: `http://127.0.0.1:8000/openapi.json`
- CORS allowed origins: `http://localhost:5173`, `http://127.0.0.1:5173`

## Endpoints

| Method | Path | Query params | Response model | Notes |
|---|---|---|---|---|
| `GET` | `/health` | — | JSON object | Returns `{"ok": true, "day": <int>}` |
| `GET` | `/state` | — | `TownSnapshot` | Whole town snapshot (agents, shop prices, money check, alive count) |
| `GET` | `/agents/{key}` | — | `AgentSnapshot` | Single agent by `role_key` (e.g. `nurse`); `404` if unknown |
| `GET` | `/agents/{key}/observation` | — | `Observation` | Today's observation for `role_key`; `404` if unknown |
| `GET` | `/events` | `day` (`int >= 0`, optional) | `list[WorldEvent]` | Events for `day`, or current `world.day` if omitted |
| `GET` | `/requests` | — | `list[OpenRequest]` | Open help requests on the board |
| `GET` | `/metrics` | — | `MetricsSnapshot` | Gini, top wealth share, alive count, aid given, theft attempts, evictions |
| `POST` | `/tick` | — | `TownSnapshot` | Forward exactly one day (autopilot agents), return the new state |

## Generating TypeScript types (for Frontend / S4 & F2)

With the API server running on port `8000`, generate TypeScript types directly from the FastAPI OpenAPI schema inside `frontend/`:

```bash
npx openapi-typescript http://127.0.0.1:8000/openapi.json -o src/api/types.ts
```

Or add to `frontend/package.json` scripts:

```json
"gen:types": "openapi-typescript http://127.0.0.1:8000/openapi.json -o src/api/types.ts"
```

## Running

Either `python -m api.serve --days 0 --seed 1 --port 8000` (choose seed / pre-played days) or, from the repo root, `uvicorn api.main:app --reload --port 8000` (fresh town, seed 1, day 0; `--reload` resets the town on code changes).
