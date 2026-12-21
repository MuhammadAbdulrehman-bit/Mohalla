"""
experiments/auto_run.py - click "Next day" automatically.

Drives the running dashboard API (uvicorn) one LLM day at a time, so
the town, agent thoughts and logs/stats_dashboard.csv rows are exactly
what manual clicking would produce - the same calls, the same tokens.
Rate-limit safety is unchanged: pacing and 429 wait-and-retry live in
the Groq key pool (orchestrator/llm.py), not in the clicking.

Stops when the target day is reached, the town ends/collapses, or the
API reports an error (e.g. daily token budget exhausted - keep the
backend running and re-run this script later to resume from the
current day; it reads the current day first and never replays a day).

Usage (backend already running with MOHALLA_MAX_DAYS=45):
    python -m experiments.auto_run --days 45
    python -m experiments.auto_run --days 45 --delay 30
    python -m experiments.auto_run --days 5 --mode stub   # free test
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request


def _request(base, path, method="GET"):
    req = urllib.request.Request(base.rstrip("/") + path, method=method)
    try:
        with urllib.request.urlopen(req, timeout=3600) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.URLError:
        return 0, {"detail": "connection refused - is the backend "
                              "running? Start it first: "
                              "uvicorn api.main:app --port 8000"}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            detail = json.loads(body).get("detail", body)
        except json.JSONDecodeError:
            detail = body
        return exc.code, {"detail": detail}


def auto_run(base="http://127.0.0.1:8000", days=45, mode="groq",
             delay=0, sleep=time.sleep, log=print):
    """Advance the dashboard town to `days`, one LLM day per request.
    Returns the final day reached."""
    status, state = _request(base, "/state")
    if status != 200:
        raise SystemExit(f"Cannot reach dashboard API at {base}: "
                         f"{state.get('detail', status)}")
    day = state["day"]
    if state.get("ending_label"):
        log(f"Town already ended on day {day}: {state['ending_label']}")
        return day
    log(f"Starting at day {day}, target day {days}, mode {mode}.")
    while day < days:
        status, body = _request(base, f"/tick/llm?mode={mode}", "POST")
        if status == 409 and "already running" in str(body.get("detail")):
            log("A day is already running; waiting 30s...")
            sleep(30)
            continue
        if status != 200:
            log(f"Stopped at day {day}: HTTP {status} "
                f"{body.get('detail', body)}")
            log("Backend town is untouched; re-run this script to resume.")
            return day
        day = body["summary"]["day"]
        usage = body.get("usage") or {}
        ending = body["state"].get("ending_label")
        log(f"Day {day}/{days} done: alive {body['summary']['alive']}, "
            f"failed {body['summary']['failed']}"
            + (f", {usage['total_tokens']} tokens total, "
               f"{usage['rate_limit_hits']} rate-limit hits"
               if usage else "")
            + (f" [{ending}]" if ending else ""), )
        if ending:
            break
        if delay and day < days:
            sleep(delay)
    log(f"Finished at day {day}. Rows are in logs/stats_dashboard.csv.")
    return day


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--days", type=int, default=45,
                        help="target day to reach (default 45)")
    parser.add_argument("--mode", default="groq",
                        choices=["groq", "stub"])
    parser.add_argument("--delay", type=int, default=0,
                        help="seconds to wait between days")
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    args = parser.parse_args(argv)
    auto_run(args.base, args.days, args.mode, args.delay)


if __name__ == "__main__":
    main()
