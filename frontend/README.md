# Mohalla Frontend — 3D Town (React web)

React + TypeScript + Vite + Three.js. The 3D town design is ported from
`Mohalla_3D_Town.html`; the fake in-browser economy from that file is
gone. Everything shown comes from the read-only FastAPI API (`api/`):
the frontend is an observer and never changes the world.

## Run locally (two terminals, from the repo root)

Terminal 1 — FastAPI (plays an autopilot run, then serves it read-only):

```powershell
python -m api.serve --days 7 --seed 1 --port 8000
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

The page polls every 3 seconds. Note `api.serve` serves a *finished*
run, so the day does not advance while you watch — restart the API with
more `--days` to see a later town. Agent figures stand at their
workplaces with a gentle idle wander; positions are visual only, not
simulation state. Disaster/earthquake buttons from the original HTML
were removed: those systems are not in the engine yet.

API base URL defaults to `http://127.0.0.1:8000`; override in
`frontend/.env.local` with `VITE_API_BASE_URL=...`.

## Build

```powershell
npm run build
```
