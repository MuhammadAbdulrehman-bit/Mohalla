from world.tick import begin_day, finish_day, run_day
from world.world import World


def test_begin_day_moves_the_clock_and_restocks():
    world = World(seed=1)
    world.market.take_stock("food_grocery", 5)
    info = begin_day(world)
    assert info["day"] == 1
    assert world.day == 1
    assert world.market.get_shop("food_grocery")["stock"] == 30


def test_split_day_gives_the_same_result_as_run_day():
    a, b = World(seed=7), World(seed=7)
    actions = [{"agent": "nurse", "type": "skip"}, {"agent": "teacher", "type": "skip"}]
    summary_a = run_day(a, list(actions))
    begin_day(b)
    summary_b = finish_day(b, list(actions))
    assert summary_a["order"] == summary_b["order"]
    assert summary_a["results"] == summary_b["results"]
    assert a.day == b.day == 1