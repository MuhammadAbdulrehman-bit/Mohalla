import sqlite3
from world.eventlog import EventLog


def make_log():
    return EventLog(sqlite3.connect(":memory:"))


def test_money_received_counts_only_money_to_that_agent_in_range():
    log = make_log()
    log.add(1, "aid", "a", "x", receiver="b", form="money", amount_cents=500)  # same day as request: not counted
    log.add(2, "aid", "a", "x", receiver="b", form="money", amount_cents=700)  # counted
    log.add(2, "aid", "c", "x", receiver="d", form="money", amount_cents=900)  # someone else
    log.add(2, "aid", "a", "x", receiver="b", form="goods", item="food_grocery", quantity=1)  # goods
    log.add(3, "aid", "c", "x", receiver="b", form="money", amount_cents=300)  # counted
    log.add(4, "aid", "c", "x", receiver="b", form="money", amount_cents=100)  # after through_day
    assert log.money_received("b", after_day=1, through_day=3) == 1000