"""
world/stubs.py - actions in the contract not built yet (none: all are built).
Each one returns the not_implemented error, so agents and the autopilot can
call every action today and get a clear answer.
When you build an action for real: add its name to IMPLEMENTED below, then
wire it into apply_action in tick.py.
"""
from contracts.schemas import ActionType, ErrorCode, failure

IMPLEMENTED = {a.value for a in ActionType}   # every contract action is built
STUBBED = sorted(a.value for a in ActionType if a.value not in IMPLEMENTED)


def not_implemented(kind):
    """The standard answer for an action that exists but is not built yet."""
    return failure(ErrorCode.NOT_IMPLEMENTED, f"'{kind}' is not built yet")