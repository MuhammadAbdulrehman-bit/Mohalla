"""Safety checks for the dashboard API: reads change nothing, and the
only write is POST /tick forwarding exactly one day."""
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from contracts.schemas import TownSnapshot
from world.autopilot import run_autopilot
from world.config import economy as e
from world.world import World

TABLES = ["accounts", "transactions", "agents", "properties",
          "shops", "inventory", "requests", "events", "meta"]


@pytest.fixture(scope="module")
def world():
    w = World(seed=3)
    run_autopilot(w, 7)
    return w


@pytest.fixture(scope="module")
def client(world):
    return TestClient(create_app(world))


def fingerprint(world):
    return {t: world.db.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in TABLES}


def test_health_reports_the_day(client):
    assert client.get("/health").json() == {"ok": True, "day": 7}


def test_state_is_a_full_town_snapshot(client):
    snap = TownSnapshot(**client.get("/state").json())
    assert snap.day == 7
    assert len(snap.agents) == e.NUM_AGENTS
    assert snap.alive_count == e.NUM_AGENTS
    assert snap.money.ok
    assert len(snap.prices) == len(e.GOODS)


def test_one_agent_and_an_unknown_agent(client, world):
    response = client.get("/agents/nurse")
    assert response.status_code == 200
    body = response.json()
    assert body["role_key"] == "nurse"
    assert body["cash_cents"] == world.ledger.balance("nurse")
    assert client.get("/agents/nobody").status_code == 404


def test_an_agents_observation_is_available(client):
    response = client.get("/agents/nurse/observation")
    assert response.status_code == 200
    assert response.json()["role_key"] == "nurse"
    assert client.get("/agents/nobody/observation").status_code == 404


def test_events_can_be_read_by_day(client):
    events = client.get("/events", params={"day": 1}).json()
    assert len(events) > 0
    assert all(ev["day"] == 1 for ev in events)
    assert all(ev["day"] == 7 for ev in client.get("/events").json())


def test_events_all_days(client):
    rows = client.get("/events", params={"all": "true"}).json()
    assert rows and {r["day"] for r in rows} >= {1, 7}
    assert [r["day"] for r in rows] == sorted(r["day"] for r in rows)


def test_the_request_board_is_readable(client):
    assert isinstance(client.get("/requests").json(), list)


def test_metrics_are_sane(client):
    m = client.get("/metrics").json()
    assert 0 <= m["gini"] <= 1
    assert 0 < m["top_wealth_share"] <= 1
    assert m["alive_count"] == e.NUM_AGENTS


def test_nothing_else_can_be_written_through_the_api(client):
    for path in ("/state", "/agents/nurse", "/events", "/metrics", "/health"):
        assert client.post(path).status_code == 405
        assert client.put(path).status_code == 405
        assert client.delete(path).status_code == 405
        assert client.patch(path).status_code == 405


def test_reading_every_endpoint_changes_nothing(client, world):
    before = fingerprint(world)
    paths = ("/health", "/state", "/agents/nurse", "/agents/nurse/observation",
             "/events", "/requests", "/metrics")
    for path in paths:
        assert client.get(path).status_code == 200
    assert fingerprint(world) == before


def test_the_dashboard_origin_is_allowed(client):
    response = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_tick_forwards_exactly_one_day(client, world):
    # Runs last: it is the one test that changes the shared world.
    before = world.day
    response = client.post("/tick")
    assert response.status_code == 200
    snap = TownSnapshot(**response.json())
    assert snap.day == before + 1
    assert world.day == before + 1
    assert len(snap.agents) == e.NUM_AGENTS
    assert snap.money.ok
    # A second tick is one more day, not two.
    assert client.post("/tick").json()["day"] == before + 2
    assert client.get("/health").json() == {"ok": True, "day": before + 2}


def test_inject_disasters_through_the_api(client):
    r = client.post("/inject", json={"type": "unemployment",
                                     "target": "factory_worker_1"})
    assert r.status_code == 200
    assert r.json()["event"]["target"] == "factory_worker_1"
    agents = {a["role_key"]: a for a in r.json()["state"]["agents"]}
    assert agents["factory_worker_1"]["job_status"] == "locked_out"

    r = client.post("/inject", json={"type": "outbreak", "target": "nurse"})
    assert r.status_code == 200
    agents = {a["role_key"]: a for a in r.json()["state"]["agents"]}
    assert agents["nurse"]["is_ill"] is True

    assert client.post("/inject", json={"type": "earthquake"}).status_code == 200
    # Bad requests explain themselves instead of crashing.
    r = client.post("/inject", json={"type": "unemployment",
                                     "target": "grocery_owner"})
    assert r.status_code == 400
    assert "no boss" in r.json()["detail"]
    assert client.post("/inject", json={"type": "meteor"}).status_code == 400

def test_llm_tick_stub_mode_and_groq_without_keys(client, monkeypatch):
    r = client.post("/tick/llm?mode=stub")
    assert r.status_code == 200
    assert r.json()["summary"]["money_ok"] is True
    for i in range(1, 21):
        monkeypatch.delenv(f"AGENT_{i}", raising=False)
    for name in ("GROQ_API_KEY", "GROQ_API_KEY_1", "GROQ_ACCOUNT_1_KEYS"):
        monkeypatch.delenv(name, raising=False)
    # Never reload the developer's real .env in tests: that would run a
    # real Groq day (slow, spends tokens, mutates the shared world).
    monkeypatch.setattr("dotenv.find_dotenv", lambda **kw: "")
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **kw: False)
    r = client.post("/tick/llm?mode=groq")
    assert r.status_code == 400
    assert "AGENT_1" in r.json()["detail"]
    assert client.post("/tick/llm?mode=bogus").status_code == 400


def test_agent_thoughts_recorded_per_day():
    # Fresh world: the shared module world has run many days by now and
    # an earlier test infects the nurse, who may be dead by this point.
    client = TestClient(create_app(World(seed=1)))
    assert client.get("/agents/nurse/thoughts").status_code == 200
    assert client.post("/tick").status_code == 200  # autopilot day
    rows = client.get("/agents/nurse/thoughts").json()
    assert rows and rows[-1]["source"] == "autopilot"
    assert rows[-1]["thoughts"]
    assert client.post("/tick/llm?mode=stub").status_code == 200
    rows = client.get("/agents/nurse/thoughts").json()
    assert rows[-1]["source"] == "stub"
    assert rows[-1]["thoughts"]  # stub LLM states a thought
    assert client.get("/agents/nobody/thoughts").status_code == 404
