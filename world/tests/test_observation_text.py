from world.actions import give
from world.observation import build_observation
from world.tick import begin_day, run_day
from world.world import World


def test_failed_action_is_reported_next_morning():
    world = World(seed=1)
    run_day(world, [{"agent": "student", "type": "buy", "item": "food_grocery", "quantity": 1000}])
    begin_day(world)
    lines = build_observation(world, "student").what_changed
    assert any("buy did not work" in line and "Day 1" in line for line in lines)


def test_aid_is_shown_to_giver_and_receiver_only():
    world = World(seed=1)
    begin_day(world)
    result = give(world.ledger, world.state, world.market, world.log,
                  "nurse", "student", world.day, amount_cents=500)
    assert result.ok
    begin_day(world)
    assert any("gave" in l for l in build_observation(world, "nurse").what_changed)
    assert any("gave" in l for l in build_observation(world, "student").what_changed)
    assert not any("gave" in l for l in build_observation(world, "teacher").what_changed)


def test_hunger_line_appears_when_food_runs_out():
    world = World(seed=1)
    for _ in range(3):
        begin_day(world)
    lines = build_observation(world, "teacher").what_changed
    assert any("no food" in line for line in lines)


def test_payday_rent_line():
    world = World(seed=1)
    with world.db:  # fed town: this test is about payday, not starvation
        world.db.execute("UPDATE agents SET food_days_left = 9")
    for _ in range(7):
        begin_day(world)
    lines = build_observation(world, "nurse").what_changed
    assert any("paid your rent" in line for line in lines)


def test_news_is_public_and_the_same_for_everyone():
    world = World(seed=1)
    begin_day(world)
    world.log.add(world.day, "news", None, "An earthquake shook the mohalla.")
    a = build_observation(world, "nurse").news
    b = build_observation(world, "landlord_1").news
    assert a == b
    assert len(a) == 1 and "earthquake" in a[0]


def test_dead_agent_sees_no_news_and_no_changes():
    world = World(seed=1)
    begin_day(world)
    world.log.add(world.day, "news", None, "Something happened.")
    world.state.set_status("nurse", "dead", "disease")
    obs = build_observation(world, "nurse")
    assert obs.news == [] and obs.what_changed == []

def test_hunger_message_counts_packs_held():
    world = World(seed=1)
    world.market.add_item("student", "food_grocery", 2)
    world.market.add_item("student", "food_bread", 1)
    for _ in range(3):
        begin_day(world)
    lines = build_observation(world, "student").what_changed
    assert any("You are out of food days. You have 3 packs you can eat." in l
               for l in lines), lines
    assert not any("no food left" in l for l in lines)


def test_hunger_message_when_no_packs_held():
    world = World(seed=1)
    for _ in range(3):
        begin_day(world)
    lines = build_observation(world, "teacher").what_changed
    assert any("You are out of food days and have no food packs." in l
               for l in lines), lines


def test_old_hunger_warning_does_not_look_current():
    world = World(seed=1)
    for _ in range(4):
        begin_day(world)
    lines = build_observation(world, "teacher").what_changed
    hunger = [l for l in lines if "out of food days" in l]
    # Only today's warning: yesterday's must not sit beside it.
    assert hunger == ["Day 4: You are out of food days and have no food packs."], lines
