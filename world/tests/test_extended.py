"""Extended actions: every contract action beyond the v0 base five."""
from world import extended
from world.autopilot import run_autopilot
from world.checkpoint import load_checkpoint, save_checkpoint
from world.events import inject_event
from world.metrics import full_metrics
from world.observation import build_observation
from world.snapshot import ending_label, town_snapshot
from world.tick import apply_action, begin_day
from world.world import World


def rich(world, key, cents=100_000):
    world.ledger.transfer("source", key, cents, world.day, "test grant")


def test_work_and_repair_and_medicine():
    w = World(seed=1)
    cash = w.ledger.balance("nurse")
    assert apply_action(w, 0, {"agent": "nurse", "type": "work"}).ok
    assert w.ledger.balance("nurse") > cash
    home = w.props.home_of("nurse")
    with w.db:
        w.db.execute("UPDATE properties SET condition_points=50 WHERE id=?",
                     (home["id"],))
    r = apply_action(w, 0, {"agent": "nurse", "type": "repair"})
    assert r.ok and r.data["condition"] == 60
    inject_event(w, "outbreak", target="nurse")
    assert w.state.get("nurse")["illness_id"]
    r = apply_action(w, 0, {"agent": "nurse", "type": "buy",
                            "item": "medicine", "quantity": 1})
    assert r.ok and r.data.get("treated")
    assert w.state.get("nurse")["illness_id"] is None
    assert w.ledger.money_check().ok


def test_lend_repay_default_reputation_and_offer():
    w = World(seed=1)
    rich(w, "accountant")
    r = extended.lend(w, "accountant", "student", 2000, due_day=3)
    assert r.ok
    assert extended.repay(w, "student", "accountant", 500).ok
    assert extended.reputation_of(w, "student")["status"] == "known"
    run_autopilot(w, 5)   # past due: default recorded
    rep = extended.reputation_of(w, "student")
    assert rep["defaults"] == 1
    assert extended.repay(w, "student", "accountant").ok  # repay rest
    assert extended.reputation_of(w, "student")["loans_repaid"] == 1
    # make_offer answering a request closes it
    from world.actions import post_request
    post_request(w.state, w.board, w.log, "pensioner", w.day, 1000, 4, "food")
    req = [r for r in w.board.open_requests()
           if r["from_agent"] == "pensioner"][0]
    r = extended.make_offer(w, "accountant", request_id=req["request_id"],
                            offer_kind="gift", amount_cents=1000)
    assert r.ok
    assert all(x["request_id"] != req["request_id"]
               for x in w.board.open_requests())
    obs = build_observation(w, "pensioner")
    assert obs.offers_to_me and obs.offers_to_me[0].kind == "gift"


def test_property_buy_sell_rent_evict_and_set_price():
    w = World(seed=1)
    rich(w, "doctor")
    house = [p for p in extended.list_properties(w)
             if p["kind"] == "house" and p["value_cents"]][0]
    r = extended.buy_property(w, "doctor", house["id"])
    assert r.ok
    assert extended.sell_property(w, "doctor", house["id"], 50000).ok
    rich(w, "accountant")
    assert extended.buy_property(w, "accountant", house["id"]).ok
    # landlord rent + evict
    apt = [p for p in extended.list_properties(w)
           if p["owner"] == "landlord_1" and p["tenant"] not in (None, "landlord_1")
           and p["kind"] == "apartment"][0]
    assert extended.set_rent(w, "landlord_1", apt["id"], 2000).ok
    assert not extended.set_rent(w, "nurse", apt["id"], 2000).ok
    assert extended.evict(w, "landlord_1", apt["id"]).ok
    assert w.props.home_of(apt["tenant"]) is None
    # set_price only own shop, logged
    assert extended.set_price(w, "grocery_owner", "food_grocery", 900).ok
    assert not extended.set_price(w, "nurse", "food_grocery", 900).ok
    assert w.market.get_shop("food_grocery")["price_cents"] == 900
    assert w.ledger.money_check().ok


def test_steal_attack_kill_gates_and_police():
    w = World(seed=1)
    r = extended.steal(w, "student", "doctor", amount_cents=500)
    assert r.ok  # either stolen or caught: both are engine outcomes
    assert w.db.execute("SELECT COUNT(*) FROM events WHERE "
                        "kind='theft_attempt'").fetchone()[0] == 1
    # violence gate: patience 80 -> not available
    assert not extended.attack(w, "student", "doctor").ok
    with w.db:
        w.db.execute("UPDATE agents SET patience=20 WHERE key='student'")
    assert "attack" in build_observation(w, "student").available_tools
    assert "kill" not in build_observation(w, "student").available_tools
    assert extended.attack(w, "student", "doctor").ok
    assert w.state.get("doctor")["wellness"] < 100
    # police investigate + arrest needs a record
    assert extended.investigate(w, "police_officer").ok
    assert not extended.arrest(w, "police_officer", "nurse").ok  # wrongful
    rep = extended.reputation_of(w, "student")
    if rep["thefts"] or rep["violence"]:
        begin_day(w)  # new day: arrest limit resets (theft may have used it)
        r = extended.arrest(w, "police_officer", "student")
        assert r.ok or "limit" in r.message
    # kill gate at patience <= 10
    with w.db:
        w.db.execute("UPDATE agents SET patience=5, status='alive', "
                     "arrested_until_day=NULL WHERE key='student'")
    assert extended.kill(w, "student", "pensioner").ok
    assert w.state.get("pensioner")["status"] == "dead"
    assert w.state.get("pensioner")["cause_of_exit"] == "violence"
    assert w.ledger.money_check().ok


def test_price_shock_ending_metrics_checkpoint(tmp_path):
    w = World(seed=1)
    before = w.market.get_shop("food_grocery")["wholesale_cents"]
    r = inject_event(w, "price_shock")
    assert r["type"] == "price_shock"
    assert w.market.get_shop("food_grocery")["wholesale_cents"] > before
    m = full_metrics(w)
    assert m["markups"] and "generosity" in m and m["alive_count"] == 20
    path = tmp_path / "ckpt.db"
    save_checkpoint(w, path)
    run_autopilot(w, 3)
    w2 = load_checkpoint(path)
    assert w2.day == 0 and w2.ledger.money_check().ok
    assert town_snapshot(w2).day == 0
    # ending: kill food sellers -> collapse label
    for key in ("grocery_owner", "bakery_owner", "tea_stall_owner"):
        extended.remove_agent(w, key, "dead", "disease")
    assert "Outbreak" in ending_label(w)
    assert town_snapshot(w).ending_label is not None


def test_tool_lists_role_and_state():
    w = World(seed=1)
    nurse = build_observation(w, "nurse").available_tools
    assert "steal" in nurse and "lend" in nurse and "set_price" not in nurse
    assert "set_price" in build_observation(w, "grocery_owner").available_tools
    assert "set_rent" in build_observation(w, "landlord_1").available_tools
    assert "arrest" not in build_observation(w, "police_officer").available_tools
    extended.steal(w, "student", "doctor", amount_cents=100)
    assert "arrest" in build_observation(w, "police_officer").available_tools
