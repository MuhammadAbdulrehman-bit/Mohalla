"""Safety checks for the request board and post_request."""
import pytest

from contracts.schemas import ErrorCode
from world.actions import post_request
from world.board import RequestBoard
from world.config import economy as e
from world.eventlog import EventLog
from world.ledger import Ledger
from world.state import AgentState
from world.town import seed_town


@pytest.fixture
def world():
    ledger = Ledger()
    assert seed_town(ledger).ok
    state = AgentState(ledger.db)
    assert state.seed().ok
    board = RequestBoard(ledger.db)
    log = EventLog(ledger.db)
    return ledger, state, board, log


def test_posting_a_request_puts_it_on_the_board_and_in_the_log(world):
    ledger, state, board, log = world
    result = post_request(state, board, log, "student", 5, 3000, 4, "rent is due")
    assert result.ok
    request = board.open_requests()[0]
    assert request["request_id"] == result.data["request_id"]
    assert request["from_agent"] == "student"
    assert request["amount_cents"] == 3000
    assert request["claimed_severity"] == 4
    assert request["day_posted"] == 5
    assert log.for_day(5)[0]["kind"] == "request"


def test_everyone_can_read_requests_from_several_agents(world):
    ledger, state, board, log = world
    post_request(state, board, log, "student", 5, 3000, 4)
    post_request(state, board, log, "pensioner", 5, 2000, 2)
    assert [r["from_agent"] for r in board.open_requests()] == ["student", "pensioner"]


def test_only_one_open_request_per_agent(world):
    ledger, state, board, log = world
    assert post_request(state, board, log, "student", 5, 3000, 4).ok
    second = post_request(state, board, log, "student", 6, 1000, 2)
    assert second.error_code == ErrorCode.INVALID_ARGUMENT
    assert len(board.open_requests()) == 1


def test_bad_amounts_severities_and_reasons_are_refused(world):
    ledger, state, board, log = world
    for bad in (0, -1, 1.5, True, "10"):
        assert post_request(state, board, log, "student", 5, bad, 3).error_code == ErrorCode.INVALID_ARGUMENT
    for bad in (0, 6, 2.5, True):
        assert post_request(state, board, log, "student", 5, 1000, bad).error_code == ErrorCode.INVALID_ARGUMENT
    too_long = "x" * (e.MAX_REASON_CHARS + 1)
    assert post_request(state, board, log, "student", 5, 1000, 3, too_long).error_code == ErrorCode.INVALID_ARGUMENT
    assert board.open_requests() == []


def test_the_dead_and_unknown_cannot_post(world):
    ledger, state, board, log = world
    state.set_status("student", "dead", "disease")
    assert post_request(state, board, log, "student", 5, 1000, 3).error_code == ErrorCode.AGENT_UNAVAILABLE
    assert post_request(state, board, log, "nobody", 5, 1000, 3).error_code == ErrorCode.UNKNOWN_AGENT


def test_closing_a_request_lets_the_agent_post_again(world):
    ledger, state, board, log = world
    request_id = post_request(state, board, log, "student", 5, 3000, 4).data["request_id"]
    board.close(request_id)
    assert board.open_requests() == []
    assert post_request(state, board, log, "student", 6, 1000, 2).ok


def test_unanswered_requests_expire(world):
    ledger, state, board, log = world
    request_id = post_request(state, board, log, "student", 1, 3000, 4).data["request_id"]
    assert board.expire(1 + e.REQUEST_EXPIRY_DAYS - 1) == []
    assert len(board.open_requests()) == 1
    assert board.expire(1 + e.REQUEST_EXPIRY_DAYS) == [request_id]
    assert board.open_requests() == []


def test_posting_a_request_moves_no_money(world):
    ledger, state, board, log = world
    post_request(state, board, log, "student", 5, 3000, 4)
    assert ledger.balance("student") == e.STARTING_CASH
    assert ledger.money_check().ok