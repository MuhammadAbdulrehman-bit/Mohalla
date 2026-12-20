"""Statistics experiment: shape functions, CSV recording, dashboard rows."""
import csv

from fastapi.testclient import TestClient

from api.main import create_app
from experiments.stats import (append_row, day_row, excess_kurtosis,
                              run_one, skewness, write_summary)
from world.world import World


def test_skewness_and_kurtosis_known_values():
    assert skewness([1, 1, 1, 1]) == 0.0          # no spread
    assert skewness([1, 2, 3, 4, 5]) == 0.0       # symmetric
    assert skewness([1, 1, 1, 1, 10]) > 1.4       # right tail
    assert excess_kurtosis([1, 2, 3, 4, 5]) < 0   # flat-topped
    assert excess_kurtosis([1, 1, 1, 1, 10]) > 0  # heavy tail


def test_run_one_records_every_day_to_csv(tmp_path):
    out = tmp_path / "stats.csv"
    rows = run_one("autopilot", days=3, seed=1, out=out)
    assert [r["day"] for r in rows] == [0, 1, 2, 3]
    with out.open(newline="") as fh:
        saved = list(csv.DictReader(fh))
    assert len(saved) == 4
    assert saved[0]["condition"] == "autopilot"
    assert float(saved[-1]["gini"]) >= 0
    summary = write_summary(rows, tmp_path / "summary.csv")
    with summary.open(newline="") as fh:
        assert len(list(csv.DictReader(fh))) == 4  # one row per day


def test_dashboard_tick_appends_stats_row(tmp_path, monkeypatch):
    out = tmp_path / "dashboard.csv"
    monkeypatch.setenv("MOHALLA_STATS_CSV", str(out))
    client = TestClient(create_app(World(seed=1)))
    assert client.post("/tick").status_code == 200
    assert client.post("/tick/llm?mode=stub").status_code == 200
    with out.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["condition"] for r in rows] == ["autopilot", "stub"]
    assert [r["day"] for r in rows] == ["1", "2"]
    assert rows[0]["run_id"].startswith("dashboard-")


def test_max_days_env_extends_survived_ending(monkeypatch):
    from world.autopilot import run_autopilot
    from world.snapshot import ending_label
    world = World(seed=1)
    run_autopilot(world, 21)
    assert ending_label(world) == "Survived to day 21"
    monkeypatch.setenv("MOHALLA_MAX_DAYS", "45")
    assert ending_label(world) is None  # 45-day stats run can continue
