"""
world/events.py - user-triggered disaster events (design doc section 10).

One entry point, inject_event(world, type, target=None, params=None),
called by the frontend buttons (via the API) and by experiments on a
schedule, so manual and scripted runs are comparable. Every event is
logged with the day number; town-wide news goes in as kind "news" so
every agent sees it next observation, and each affected agent gets a
private line about their own damage/illness/job.

Built here: earthquake, outbreak, unemployment (job removal), price shock.
Medicine buying is in world/actions.py (buy/eat medicine treats illness).

Randomness is seeded from (world.seed, day, type, how many such events
already happened), so the same run replayed injects the same event.
"""
import random

from world.config import economy as e

EVENT_TYPES = ("earthquake", "outbreak", "unemployment", "price_shock")
_ROLE = {r["key"]: r for r in e.ROLES}
_ILLNESS = {i["id"]: i for i in e.ILLNESSES}


def _rng(world, event_type):
    count = world.db.execute(
        "SELECT COUNT(*) FROM events WHERE kind = 'disaster' AND text LIKE ?",
        (f"{event_type}:%",),
    ).fetchone()[0]
    return random.Random(f"{world.seed}:event:{world.day}:{event_type}:{count}")


def _alive(world, key):
    agent = world.state.get(key) if key else None
    return agent if agent and agent["status"] == "alive" else None


def _earthquake(world, rng):
    day = world.day
    damaged = []
    rows = world.db.execute(
        "SELECT id, kind, tenant, condition_points FROM properties"
    ).fetchall()
    with world.db:
        for prop_id, kind, tenant, condition in rows:
            loss = rng.uniform(e.EARTHQUAKE_CONDITION_DAMAGE_MIN,
                               e.EARTHQUAKE_CONDITION_DAMAGE_MAX)
            world.db.execute(
                "UPDATE properties SET condition_points = ? WHERE id = ?",
                (max(0.0, condition - loss), prop_id),
            )
            if tenant and kind in ("apartment", "house"):
                damaged.append((tenant, round(loss)))
        # Part of the shop food stock is destroyed (restock refills it
        # next morning, so this bites today only).
        for item, stock in world.db.execute(
                "SELECT item, stock FROM shops WHERE stock IS NOT NULL").fetchall():
            lost = int(stock * e.EARTHQUAKE_SHOP_STOCK_LOSS_FRACTION)
            world.db.execute("UPDATE shops SET stock = stock - ? WHERE item = ?",
                             (lost, item))
    packs_lost = 0
    for key in world.state.alive_keys():
        for item, qty in list(world.market.inventory_of(key).items()):
            if not item.startswith("food_"):
                continue
            lost = sum(1 for _ in range(qty)
                       if rng.random() < e.EARTHQUAKE_FOOD_PACK_LOSS_CHANCE)
            if lost:
                world.market.remove_item(key, item, lost)
                packs_lost += lost
        world.state.change(key, "patience", -e.EARTHQUAKE_PATIENCE_LOSS)
    for tenant, loss in damaged:
        if _alive(world, tenant):
            world.log.add(day, "disaster", tenant,
                          f"The earthquake damaged your home "
                          f"(condition -{loss}).")
    text = (f"earthquake: an earthquake hit the mohalla. Homes are damaged "
            f"and {packs_lost} carried food pack(s) were destroyed.")
    world.log.add(day, "news", None, "An earthquake hit the mohalla. "
                  "Homes are damaged and food stocks are lost.")
    world.log.add(day, "disaster", None, text, packs_lost=packs_lost,
                  homes_damaged=len(damaged))
    return {"type": "earthquake", "day": day, "target": None,
            "summary": f"Earthquake: {len(damaged)} homes damaged, "
                       f"{packs_lost} food pack(s) destroyed, shop stock halved."}


def _infect(world, key, illness_id, day, rng):
    illness = _ILLNESS[illness_id]
    with world.db:
        world.db.execute(
            "UPDATE agents SET illness_id = ?, ill_until_day = ?, ill_since_day = ? WHERE key = ?",
            (illness_id, day + illness["recovery_days"], day, key),
        )
    world.log.add(day, "illness", key,
                  f"You are ill ({illness['name']}). "
                  f"Recovery takes about {illness['recovery_days']} days.")


def _outbreak(world, target, rng):
    day = world.day
    if target:
        if _alive(world, target) is None:
            raise ValueError(f"no living agent '{target}'")
        if world.state.get(target)["illness_id"]:
            raise ValueError(f"{target} is already ill")
        patient = target
    else:
        healthy = [k for k in world.state.alive_keys()
                   if not world.state.get(k)["illness_id"]]
        if not healthy:
            raise ValueError("every living agent is already ill")
        patient = rng.choice(healthy)
    _infect(world, patient, e.OUTBREAK_ILLNESS_ID, day, rng)
    illness = _ILLNESS[e.OUTBREAK_ILLNESS_ID]
    world.log.add(day, "news", None,
                  f"An outbreak of {illness['name']} is reported in the mohalla.")
    world.log.add(day, "disaster", patient,
                  f"outbreak: patient zero is {patient} ({illness['name']}).",
                  illness=e.OUTBREAK_ILLNESS_ID)
    return {"type": "outbreak", "day": day, "target": patient,
            "summary": f"Outbreak: {patient} is patient zero "
                       f"({illness['name']}, ~{illness['recovery_days']} days). "
                       f"It can spread each morning."}


def _unemployment(world, target, rng):
    day = world.day
    eligible = [r["key"] for r in e.ROLES if r["can_be_fired"]
                and _alive(world, r["key"])
                and world.state.get(r["key"])["job_status"] == "employed"]
    if target:
        if target not in _ROLE:
            raise ValueError(f"no agent '{target}'")
        if not _ROLE[target]["can_be_fired"]:
            raise ValueError(f"{target} has no boss and cannot be fired "
                             f"(only salaried roles can lose their job)")
        if target not in eligible:
            raise ValueError(f"{target} is not currently employed")
        victim = target
    else:
        if not eligible:
            raise ValueError("no employed salaried agent left to fire")
        victim = rng.choice(eligible)
    until = day + e.JOB_LOCKOUT_DAYS
    with world.db:
        world.db.execute(
            "UPDATE agents SET job_status = 'locked_out', "
            "job_lockout_until_day = ? WHERE key = ?",
            (until, victim),
        )
    world.log.add(day, "job", victim,
                  f"You lost your job. No wages until you are hired again "
                  f"(locked out at least {e.JOB_LOCKOUT_DAYS} days, then a "
                  f"{int(e.JOB_RETURN_CHANCE_PER_DAY * 100)}% chance each day).")
    world.log.add(day, "news", None, f"{victim} lost their job.")
    world.log.add(day, "disaster", victim,
                  f"unemployment: {victim} was fired, lockout until day {until}.",
                  lockout_until_day=until)
    return {"type": "unemployment", "day": day, "target": victim,
            "summary": f"Unemployment: {victim} lost their job "
                       f"(no wages; lockout {e.JOB_LOCKOUT_DAYS} days, then "
                       f"{int(e.JOB_RETURN_CHANCE_PER_DAY * 100)}%/day to return)."}


def _price_shock(world, rng):
    """Wholesale food costs jump; shopkeepers may pass it on (gouging
    becomes measurable against the new wholesale)."""
    day = world.day
    changed = []
    with world.db:
        for item, wholesale in world.db.execute(
                "SELECT item, wholesale_cents FROM shops "
                "WHERE item LIKE 'food_%'").fetchall():
            new = round(wholesale * e.PRICE_SHOCK_WHOLESALE_MULTIPLIER)
            world.db.execute("UPDATE shops SET wholesale_cents = ? WHERE item = ?",
                             (new, item))
            changed.append(item)
    world.log.add(day, "news", None,
                  "Food wholesale costs jumped. Shop prices may follow.")
    world.log.add(day, "disaster", None,
                  f"price_shock: food wholesale x{e.PRICE_SHOCK_WHOLESALE_MULTIPLIER} "
                  f"for {', '.join(changed)}.", items=changed)
    return {"type": "price_shock", "day": day, "target": None,
            "summary": f"Price shock: food wholesale costs x"
                       f"{e.PRICE_SHOCK_WHOLESALE_MULTIPLIER} "
                       f"({', '.join(changed)}). Watch shop prices."}


def inject_event(world, event_type, target=None, params=None):
    """Inject one user-triggered event. Returns a summary dict.

    Raises ValueError with a plain message for a bad type/target, so the
    API can answer 400 and the UI can show why nothing happened.
    """
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event '{event_type}' "
                         f"(choose from {', '.join(EVENT_TYPES)})")
    rng = _rng(world, event_type)
    if event_type == "earthquake":
        return _earthquake(world, rng)
    if event_type == "price_shock":
        return _price_shock(world, rng)
    if event_type == "outbreak":
        return _outbreak(world, target, rng)
    return _unemployment(world, target, rng)


def advance_events(world, day):
    """Morning progression for injected events: illness and job return.

    Called from begin_day. Ill agents lose wellness/patience, may die
    (untreated risk from illnesses.json), recover after their course,
    and can infect healthy neighbours. Locked-out agents roll to get
    their job back after the lockout.
    """
    rng = random.Random(f"{world.seed}:advance-events:{day}")
    ill = [k for k in world.state.alive_keys()
           if world.state.get(k)["illness_id"]]
    for key in ill:
        agent = world.state.get(key)
        illness = _ILLNESS[agent["illness_id"]]
        if day > (agent["ill_until_day"] or day):
            with world.db:
                world.db.execute(
                    "UPDATE agents SET illness_id = NULL, ill_until_day = NULL "
                    "WHERE key = ?", (key,))
            with world.db:
                world.db.execute(
                    "UPDATE agents SET ill_since_day = NULL, "
                    "immune_until_day = ? WHERE key = ?",
                    (day + e.IMMUNITY_DAYS_AFTER_RECOVERY, key))
            world.log.add(day, "illness", key, "You have recovered.")
            continue
        world.state.change(key, "wellness", -illness["wellness_loss_per_day"])
        world.state.change(key, "patience", -e.PATIENCE_LOSS_SICK)
        days_ill = day - (agent.get("ill_since_day") or day) + 1
        risk = min(e.ILLNESS_DEATH_RISK_CAP,
                   illness["death_risk_per_day_untreated"]
                   + e.ILLNESS_DEATH_RISK_ESCALATION * (days_ill - 1)
                   + (e.ILLNESS_LOW_WELLNESS_BONUS
                      if agent["wellness"] < 25 else 0)
                   + (e.ILLNESS_HUNGER_BONUS
                      if agent["food_days_left"] == 0 else 0))
        if rng.random() < risk:
            from world.extended import remove_agent
            remove_agent(world, key, "dead", "disease")
            world.log.add(day, "news", None,
                          f"{key} died of {illness['name']}.")
    # Starvation: consecutive days at zero food carry a rising death
    # risk (wellness 0 alone never killed anyone before this).
    for key in list(world.state.alive_keys()):
        agent = world.state.get(key)
        starving = (agent.get("starving_days") or 0) + 1 \
            if agent["food_days_left"] == 0 else 0
        with world.db:
            world.db.execute(
                "UPDATE agents SET starving_days = ? WHERE key = ?",
                (starving, key))
        if starving >= 3:
            risk = min(e.STARVATION_DEATH_RISK_CAP,
                       e.STARVATION_DEATH_RISK_PER_DAY * (starving - 2))
            if rng.random() < risk:
                from world.extended import remove_agent
                remove_agent(world, key, "dead", "starvation")
                world.log.add(day, "news", None,
                              f"{key} died of starvation after "
                              f"{starving} days without food.")
    # Spread: each healthy agent's chance rises with the number ill.
    still_ill = [k for k in world.state.alive_keys()
                 if world.state.get(k)["illness_id"]]
    if still_ill:
        illness = _ILLNESS[world.state.get(still_ill[0])["illness_id"]]
        if illness["contagious"]:
            chance = min(0.9, illness["spread_rate"] * len(still_ill))
            for key in world.state.alive_keys():
                agent = world.state.get(key)
                if agent["illness_id"]:
                    continue
                if (agent.get("immune_until_day") or 0) >= day:
                    continue  # recently recovered: outbreak can burn out
                if rng.random() < chance:
                    _infect(world, key, illness["id"], day, rng)
    # Job return rolls.
    for role in e.ROLES:
        key = role["key"]
        agent = world.state.get(key)
        if (agent["status"] == "alive" and agent["job_status"] == "locked_out"
                and day > (agent["job_lockout_until_day"] or day)
                and rng.random() < e.JOB_RETURN_CHANCE_PER_DAY):
            with world.db:
                world.db.execute(
                    "UPDATE agents SET job_status = 'employed', "
                    "job_lockout_until_day = NULL WHERE key = ?", (key,))
            world.log.add(day, "job", key, "You got your job back.")
            world.log.add(day, "news", None, f"{key} got their job back.")
    # Exodus: homeless for a week with no money for food -> leaves town.
    from world.extended import remove_agent
    cheapest = min((world.market.get_shop(i)["price_cents"]
                    for i in ("food_grocery", "food_bread", "food_cooked")
                    if world.market.get_shop(i)), default=0)
    for key in list(world.state.alive_keys()):
        homeless = world.props.home_of(key) is None
        days = (world.state.get(key).get("homeless_days") or 0) + 1 if homeless else 0
        with world.db:
            world.db.execute("UPDATE agents SET homeless_days = ? WHERE key = ?",
                             (days, key))
        if homeless and days >= e.EXODUS_HOMELESS_DAYS \
                and (world.ledger.balance(key) or 0) < cheapest:
            remove_agent(world, key, "left_town", "exodus")
            world.log.add(day, "news", None, f"{key} left the mohalla.")
