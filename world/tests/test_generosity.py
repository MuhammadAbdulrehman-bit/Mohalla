"""Generosity is OUR study metric. Agents must never see it.

These tests prove the score value appears neither in an Observation
nor in the prompt text built from one. (The prompt builder lives in
orchestrator/llm.py; it is imported read-only here, not edited. Note
the prompt does contain the persona trait line "Generosity 0.65 ..."
— that is the persona's 0..1 trait, not this score. What must never
appear is the score itself.)
"""
from world.actions import give
from world.observation import build_observation
from world.world import World

SCORE = 1_234_567    # distinctive: cannot occur by accident in a prompt


def test_generosity_never_appears_in_an_observation():
    world = World(seed=1)
    world.state.add_generosity("nurse", SCORE)
    world.state.add_generosity("student", SCORE)
    for key in ("nurse", "student", "doctor"):
        obs = build_observation(world, key)
        assert "generosity" not in obs.model_dump()
        assert str(SCORE) not in obs.model_dump_json()
        assert all(str(SCORE) not in line for line in obs.what_changed)
        assert all(str(SCORE) not in line for line in obs.news)


def test_a_give_does_not_leak_points_into_the_next_observation():
    world = World(seed=1)
    world.day = 1
    assert give(world.ledger, world.state, world.market, world.log,
                "nurse", "student", 1, amount_cents=1000).ok   # earns 6 points
    world.day = 2
    for key in ("nurse", "student"):
        obs = build_observation(world, key)
        assert "generosity" not in obs.model_dump()
        assert all("generosity" not in line.lower() for line in obs.what_changed)
        assert all("points" not in line.lower() for line in obs.what_changed)


def test_generosity_score_never_appears_in_the_prompt_text():
    from agents.personas import get_persona
    from orchestrator.llm import GroqLLM

    world = World(seed=1)
    world.state.add_generosity("nurse", SCORE)
    obs = build_observation(world, "nurse")
    # pool=None: building the prompt needs no keys and makes no call.
    prompt = GroqLLM(pool=None)._prompt(obs, get_persona("nurse"), [], None)
    assert str(SCORE) not in prompt
    assert f"Generosity {SCORE}" not in prompt
    assert "generosity_points" not in prompt
