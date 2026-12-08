"""Safety checks for the ledger. Money must never appear, vanish, or go negative."""
import random
import sqlite3

import pytest

from contracts.schemas import ErrorCode
from world.config import economy as e
from world.ledger import SINK, SOURCE, Ledger


@pytest.fixture
def ledger():
    return Ledger()   # a fresh temporary database for every test


def fund(ledger, name, cents):
    """Helper: open an account and give it money from the source."""
    ledger.open_account(name)
    if cents:
        ledger.transfer(SOURCE, name, cents, 1, "test funding")


def test_special_accounts_start_correctly(ledger):
    assert ledger.balance(SOURCE) == e.SOURCE_STARTING_CENTS
    assert ledger.balance(SINK) == 0


def test_cannot_open_the_same_account_twice(ledger):
    assert ledger.open_account("a").ok
    result = ledger.open_account("a")
    assert not result.ok
    assert result.error_code == ErrorCode.INVALID_ARGUMENT


def test_transfer_moves_money_and_total_stays_the_same(ledger):
    fund(ledger, "a", 5000)
    fund(ledger, "b", 0)
    total_before = ledger.total_cents()
    result = ledger.transfer("a", "b", 1200, 2, "rent")
    assert result.ok
    assert ledger.balance("a") == 3800
    assert ledger.balance("b") == 1200
    assert ledger.total_cents() == total_before


def test_insufficient_funds_changes_nothing(ledger):
    fund(ledger, "a", 1000)
    result = ledger.transfer("a", SINK, 2000, 2, "too much")
    assert not result.ok
    assert result.error_code == ErrorCode.INSUFFICIENT_FUNDS
    assert ledger.balance("a") == 1000
    assert ledger.balance(SINK) == 0


@pytest.mark.parametrize("bad_amount", [0, -5, 12.5, "100", True])
def test_bad_amounts_are_rejected(ledger, bad_amount):
    fund(ledger, "a", 5000)
    result = ledger.transfer("a", SINK, bad_amount, 2, "bad")
    assert not result.ok
    assert result.error_code == ErrorCode.INVALID_AMOUNT
    assert ledger.balance("a") == 5000


def test_unknown_account_is_rejected(ledger):
    fund(ledger, "a", 5000)
    result = ledger.transfer("a", "nobody", 100, 2, "oops")
    assert not result.ok
    assert result.error_code == ErrorCode.UNKNOWN_AGENT
    assert ledger.balance("a") == 5000


def test_cannot_pay_yourself(ledger):
    fund(ledger, "a", 5000)
    result = ledger.transfer("a", "a", 100, 2, "loop")
    assert not result.ok
    assert result.error_code == ErrorCode.INVALID_ARGUMENT


def test_every_payment_is_written_in_the_notebook(ledger):
    fund(ledger, "a", 5000)
    ledger.transfer("a", SINK, 700, 3, "medicine")
    row = ledger.db.execute(
        "SELECT day, amount_cents, reason FROM transactions ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row == (3, 700, "medicine")


def test_failed_payment_writes_nothing_in_the_notebook(ledger):
    fund(ledger, "a", 1000)
    lines_before = ledger.db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    ledger.transfer("a", SINK, 9999, 2, "too much")
    lines_after = ledger.db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    assert lines_after == lines_before


def test_total_money_never_changes_after_many_random_payments(ledger):
    rng = random.Random(42)   # fixed seed, so the test is the same every time
    names = [f"agent_{i}" for i in range(10)]
    for n in names:
        fund(ledger, n, 5000)
    total_before = ledger.total_cents()
    lines_before = ledger.db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

    for day in range(2, 300):
        payer, receiver = rng.sample(names + [SOURCE, SINK], 2)
        ledger.transfer(payer, receiver, rng.randint(1, 3000), day, "random")

    lines_after = ledger.db.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    assert lines_after > lines_before            # many payments really happened
    assert ledger.total_cents() == total_before  # and no money appeared or vanished
    assert ledger.audit() == []                  # and the notebook agrees with every balance


def test_database_itself_refuses_a_negative_balance(ledger):
    ledger.open_account("a")
    with pytest.raises(sqlite3.IntegrityError):
        ledger.db.execute("UPDATE accounts SET balance_cents = -1 WHERE name = 'a'")


def test_audit_catches_a_balance_that_was_tampered_with(ledger):
    fund(ledger, "a", 5000)
    assert ledger.audit() == []
    ledger.db.execute("UPDATE accounts SET balance_cents = balance_cents + 100 WHERE name = 'a'")
    assert ledger.audit() == ["a"]

def test_money_check_is_ok_on_a_fresh_ledger(ledger):
    check = ledger.money_check()
    assert check.ok
    assert check.total_cents == e.SOURCE_STARTING_CENTS
    assert check.sink_cents == 0


def test_money_check_stays_ok_after_payments(ledger):
    fund(ledger, "a", 5000)
    ledger.transfer("a", SINK, 700, 2, "medicine")
    check = ledger.money_check()
    assert check.ok
    assert check.sink_cents == 700


def test_money_check_raises_the_alarm_when_money_appears(ledger):
    fund(ledger, "a", 5000)
    ledger.db.execute("UPDATE accounts SET balance_cents = balance_cents + 100 WHERE name = 'a'")
    assert ledger.money_check().ok is False

def test_every_good_has_a_stock_cap_and_a_shopkeeper():
    assert set(e.SHOP_STOCK_CAP) == set(e.GOODS)
    role_keys = {r["key"] for r in e.ROLES}
    for item, good in e.GOODS.items():
        assert e.SHOP_KEEPER[good["seller"]] in role_keys, item