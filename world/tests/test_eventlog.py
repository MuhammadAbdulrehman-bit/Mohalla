"""Safety checks for the event log."""
import pytest

from world.eventlog import EventLog
from world.ledger import Ledger


@pytest.fixture
def log():
    return EventLog(Ledger().db)


def test_events_keep_their_fields_and_data(log):
    log.add(1, "aid", "nurse", "nurse gave student $12.00", receiver="student", amount_cents=1200)
    event = log.for_day(1)[0]
    assert event["kind"] == "aid"
    assert event["agent"] == "nurse"
    assert event["text"] == "nurse gave student $12.00"
    assert event["data"] == {"receiver": "student", "amount_cents": 1200}


def test_events_are_grouped_by_day_in_order(log):
    log.add(1, "a", None, "first")
    log.add(2, "b", None, "second")
    log.add(1, "c", None, "third")
    assert [ev["text"] for ev in log.for_day(1)] == ["first", "third"]
    assert [ev["text"] for ev in log.for_day(2)] == ["second"]
    assert log.for_day(3) == []