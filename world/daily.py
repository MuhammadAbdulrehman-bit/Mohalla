"""
world/daily.py - the automatic part of every day. No LLM is involved.
"""
from contracts.schemas import success
from world.config import economy as e
from world.ledger import SOURCE
from world.rent import apply_homeless, collect_rent

def is_payday(day):
    """True on day 7, 14, 21 ... (PAYDAY is the day of the week)."""
    return (day - 1) % e.DAYS_PER_WEEK + 1 == e.PAYDAY


def apply_hunger(state):
    """Food days drop by one. At zero food days, wellness and patience fall.
    Returns the keys of agents who are at zero food days today."""
    hungry = []
    for key in state.alive_keys():
        state.change(key, "food_days_left", -e.HUNGER_DROP_PER_DAY)
        if state.get(key)["food_days_left"] == 0:
            state.change(key, "wellness", -e.WELLNESS_LOSS_AT_ZERO_FOOD)
            state.change(key, "patience", -e.PATIENCE_LOSS_HUNGRY)
            hungry.append(key)
    return hungry


def pay_wages(ledger, state, day):
    """On payday, pay weekly wages, allowances and pensions from the source."""
    if not is_payday(day):
        return {"paid": 0, "total_cents": 0, "failed": []}

    paid, total, failed = 0, 0, []
    for role in e.ROLES:
        if role["monthly_wage"] <= 0:
            continue                                   # owners and landlords earn another way
        agent = state.get(role["key"])
        if agent["status"] != "alive":
            continue                                   # dead, arrested, or left town
        if role["income_type"] == "salary" and agent["job_status"] != "employed":
            continue                                   # locked out: no wage

        weekly = e.weekly_from_monthly(role["monthly_wage"])
        result = ledger.transfer(SOURCE, role["key"], weekly, day, role["income_type"])
        if result.ok:
            paid += 1
            total += weekly
            state.change(role["key"], "patience", e.PATIENCE_GAIN_PAID)
        else:
            failed.append(role["key"])
    return {"paid": paid, "total_cents": total, "failed": failed}

def apply_wear(state, props):
    """Homes wear down daily; a home in poor condition wears patience."""
    worn = []
    rows = props.db.execute(
        "SELECT id, tenant, condition_points, wear_per_day FROM properties "
        "WHERE kind IN ('apartment', 'house')").fetchall()
    with props.db:
        for prop_id, tenant, condition, wear in rows:
            new = max(0.0, condition - wear)
            props.db.execute(
                "UPDATE properties SET condition_points = ? WHERE id = ?",
                (new, prop_id))
            if tenant and new < e.REPAIR_BELOW_CONDITION:
                worn.append(tenant)
    for key in worn:
        if state.get(key)["status"] == "alive":
            state.change(key, "patience", -1)
    return worn


def start_of_day(ledger, state, day, props=None):
    """Everything the engine does by itself before agents decide."""
    hungry = apply_hunger(state)
    wages = pay_wages(ledger, state, day)
    data = {"day": day, "hungry": hungry, "wages": wages}
    if props is not None:      # homes exist: wear, rent, homelessness
        data["worn_homes"] = apply_wear(state, props)
        data["rent"] = collect_rent(ledger, state, props, day, is_payday(day))
        data["homeless"] = apply_homeless(state, props)
    return success("start of day done", **data)

