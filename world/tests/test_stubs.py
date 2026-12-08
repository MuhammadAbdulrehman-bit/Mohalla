import pytest

from contracts.schemas import ActionType, ErrorCode
from world.observation import build_observation
from world.stubs import IMPLEMENTED, STUBBED
from world.tick import apply_action, begin_day, run_day
from world.world import World


def test_every_action_type_is_built_or_stubbed_never_both():
    all_types = {a.value for a in ActionType}
    assert IMPLEMENTED | set(STUBBED) == all_types
    assert IMPLEMENTED.isdisjoint(STUBBED)


@pytest.mark.parametrize("kind", STUBBED)
def test_stubbed_action_returns_not_implemented(kind):
    world = World(seed=1)
    begin_day(world)
    result = apply_action(world, world.day, {"agent": "nurse", "type": kind})
    assert result.ok is False
    assert result.error_code == ErrorCode.NOT_IMPLEMENTED
    assert kind in result.message


@pytest.mark.parametrize("kind", sorted(IMPLEMENTED))
def test_built_actions_are_not_stubs(kind):
    world = World(seed=1)
    begin_day(world)
    result = apply_action(world, world.day, {"agent": "nurse", "type": kind})
    assert result.error_code != ErrorCode.NOT_IMPLEMENTED


def test_agent_is_told_about_a_stubbed_action_next_morning():
    world = World(seed=1)
    summary = run_day(world, [{"agent": "nurse", "type": "steal"}])
    assert summary["results"][0]["error_code"] == "not_implemented"
    begin_day(world)
    lines = build_observation(world, "nurse").what_changed
    assert any("steal" in line and "not built yet" in line for line in lines)