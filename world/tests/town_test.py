"""Safety checks for setting up the town."""
from contracts.schemas import ErrorCode
from world.config import economy as e
from world.ledger import SOURCE, Ledger
from world.town import seed_town


def test_every_role_gets_an_account_with_starting_cash():
    ledger = Ledger()
    assert seed_town(ledger).ok
    for role in e.ROLES:
        assert ledger.balance(role["key"]) == e.STARTING_CASH


def test_starting_cash_comes_out_of_the_source():
    ledger = Ledger()
    seed_town(ledger)
    expected = e.SOURCE_STARTING_CENTS - e.NUM_AGENTS * e.STARTING_CASH
    assert ledger.balance(SOURCE) == expected


def test_total_money_is_unchanged_and_audit_is_clean():
    ledger = Ledger()
    seed_town(ledger)
    assert ledger.total_cents() == e.SOURCE_STARTING_CENTS
    assert ledger.audit() == []


def test_seeding_twice_is_refused():
    ledger = Ledger()
    seed_town(ledger)
    result = seed_town(ledger)
    assert not result.ok
    assert result.error_code == ErrorCode.INVALID_ARGUMENT