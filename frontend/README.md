# Mohalla Frontend — 3D Town (React web)

React + TypeScript + Vite + Three.js. The 3D town design is ported from
`Mohalla_3D_Town.html`; the fake in-browser economy from that file is
gone. Everything shown comes from the read-only FastAPI API (`api/`):
the frontend is an observer, except the **Next day** button (one click = one tick = one day, `POST /tick`, scripted autopilot agents, no LLM/Groq) and the **disaster buttons** (earthquake / outbreak / unemployment / price shock, `POST /inject`, optional target agent or random eligible).

## Run locally (two terminals, from the repo root)

Terminal 1 — FastAPI (plays an autopilot run, then serves it read-only):

```powershell
uvicorn api.main:app --reload --port 8000
```

Terminal 2 — frontend:

```powershell
cd frontend
npm install
npm run dev
```

Open http://127.0.0.1:5173

## What maps to what

| UI | API |
|---|---|
| Day, alive count, money check, 20 agent figures | `GET /state` |
| Shop prices/stock (click a shop) | `GET /state` prices, by `seller_role_key` |
| Gini, aid given | `GET /metrics` |
| Open requests (Logs panel) | `GET /requests` |
| Events feed (Logs panel) | `GET /events` |
| Agent panel (click a figure) | `GET /state` agent snapshot |
| Agent stats table (all 20) | `GET /state` agents |
| Next day button | `POST /tick`, then re-reads everything |
| Disaster buttons | `POST /inject` with type + optional target, summary banner, then re-reads everything |

The page polls every 3 seconds. `api.serve --days N` plays N autopilot
days before serving; use `--days 0` to start at day 0 and step forward
yourself with the Next day button, one tick at a time. Agent figures stand at their
workplaces with a gentle idle wander; positions are visual only, not
simulation state. Disaster/earthquake buttons from the original HTML
were removed: those systems are not in the engine yet.

API base URL defaults to `http://127.0.0.1:8000`; override in
`frontend/.env.local` with `VITE_API_BASE_URL=...`.

## Build

```powershell
npm run build
```
