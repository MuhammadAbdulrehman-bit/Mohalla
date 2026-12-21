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


def test_auto_run_advances_to_target_and_resumes(monkeypatch):
    from experiments import auto_run
    calls = []
    state = {"day": 43, "ending_label": None}

    def fake_request(base, path, method="GET"):
        calls.append((path, method))
        if path == "/state":
            return 200, dict(state)
        state["day"] += 1
        return 200, {"summary": {"day": state["day"], "alive": 18,
                                 "failed": 0},
                     "state": {"ending_label":
                               "Survived to day 45" if state["day"] == 45
                               else None},
                     "usage": {"total_tokens": 1000,
                               "rate_limit_hits": 0}}

    monkeypatch.setattr(auto_run, "_request", fake_request)
    assert auto_run.auto_run(days=45, log=lambda *a: None) == 45
    assert [c for c in calls if c[1] == "POST"] == [
        ("/tick/llm?mode=groq", "POST")] * 2  # resumed at 43, no replay


def test_final_wealth_by_role_and_label(tmp_path):
    out = tmp_path / "stats.csv"
    run_one("autopilot", days=2, seed=1, out=out, label="more_giving",
            give_fraction=1.0)
    with (tmp_path / "final_wealth_by_role.csv").open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 20
    assert {r["condition"] for r in rows} == {"more_giving"}
    assert {r["role"] for r in rows} >= {"doctor", "landlord_1", "student"}
    with out.open(newline="") as fh:
        assert {r["condition"] for r in csv.DictReader(fh)} == {"more_giving"}


def test_economy_overrides_apply_and_restore(tmp_path):
    from agents import tools as agent_tools
    from experiments.stats import economy_overrides
    from world.config import economy as e
    before = (e.APARTMENT_WEEKLY_RENT, agent_tools.GIVE_FRACTION_OF_SAFE,
              {r["key"]: r["monthly_wage"] for r in e.ROLES})
    with economy_overrides(give_fraction=1.0, rent_multiplier=0.5,
                           equal_wages=True):
        assert agent_tools.GIVE_FRACTION_OF_SAFE == 1.0
        assert e.APARTMENT_WEEKLY_RENT == before[0] // 2
        paid = {r["monthly_wage"] for r in e.ROLES if r["monthly_wage"]}
        assert len(paid) == 1  # all paid roles equalised
        world = World(seed=1)  # rent seeded from overridden constants
        rents = {r[0] for r in world.db.execute(
            "SELECT weekly_rent_cents FROM properties "
            "WHERE weekly_rent_cents > 0")}
        assert rents <= {before[0] // 2, e.SHOP_WEEKLY_RENT}
        assert world.ledger.money_check().ok
    assert (e.APARTMENT_WEEKLY_RENT,
            agent_tools.GIVE_FRACTION_OF_SAFE) == before[:2]
    assert {r["key"]: r["monthly_wage"] for r in e.ROLES} == before[2]
