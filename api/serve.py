"""
api/serve.py - play an autopilot run, then serve it (POST /tick steps one more day).
Example:  python -m api.serve --days 7 --seed 1 --port 8000
"""
import argparse

import uvicorn

from api.main import create_app
from world.autopilot import run_autopilot
from world.world import World


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    world = World(seed=args.seed)
    run_autopilot(world, args.days)
    print(f"Serving town at day {world.day}. Docs: http://127.0.0.1:{args.port}/docs")
    uvicorn.run(create_app(world), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()