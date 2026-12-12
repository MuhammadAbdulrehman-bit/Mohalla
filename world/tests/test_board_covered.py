import sqlite3
from world.board import RequestBoard
from world.eventlog import EventLog


def make():
    db = sqlite3.connect(":memory:")
    return RequestBoard(db), EventLog(db)


def gift(log, day, giver, receiver, cents):
    log.add(day, "aid", giver, "x", receiver=receiver, form="money", amount_cents=cents)


def test_partly_answered_stays_open():
    board, log = make()
    board.add("dl", 2000, 4, "need", day=1)
    gift(log, 2, "a", "dl", 1500)
    assert board.close_covered(3, log) == []
    assert len(board.open_requests()) == 1


def test_exactly_covered_closes_next_morning():
    board, log = make()
    rid = board.add("dl", 2000, 4, "need", day=1)
    gift(log, 2, "a", "dl", 2000)
    assert board.close_covered(3, log) == [rid]
    assert board.open_requests() == []


def test_overfilled_is_recorded_not_blocked():
    board, log = make()
    board.add("dl", 2000, 4, "need", day=1)
    gift(log, 2, "a", "dl", 2000)
    gift(log, 2, "b", "dl", 3100)
    board.close_covered(3, log)
    event = [e for e in log.for_day(3) if e["kind"] == "request_covered"][0]
    assert event["data"]["received_cents"] == 5100
    assert event["data"]["oversupply_cents"] == 3100


def test_gift_on_posting_day_does_not_count():
    board, log = make()
    board.add("dl", 2000, 4, "need", day=1)
    gift(log, 1, "a", "dl", 2000)
    assert board.close_covered(2, log) == []


def test_goods_and_other_agents_do_not_count():
    board, log = make()
    board.add("dl", 2000, 4, "need", day=1)
    log.add(2, "aid", "a", "x", receiver="dl", form="goods", item="food_grocery", quantity=3)
    gift(log, 2, "a", "someone_else", 2000)
    assert board.close_covered(3, log) == []