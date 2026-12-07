"""
world/rent.py - collect apartment rent, run the grace period, evict.
Shop rent comes later, with the shops.
"""
from world.config import economy as e


def collect_rent(ledger, state, props, day, payday):
    """Rent is due on payday. A tenant who could not pay is retried every day during the grace period."""
    paid, overdue, evicted = [], [], []
    rows = props.db.execute(
        "SELECT id, tenant, owner, weekly_rent_cents, rent_missed_days FROM properties "
        "WHERE kind = 'apartment' AND tenant IS NOT NULL AND weekly_rent_cents > 0 ORDER BY id"
    ).fetchall()

    for prop_id, tenant, owner, rent, missed in rows:
        if state.get(tenant)["status"] != "alive":
            continue                                   # dead or gone: not charged
        if missed == 0 and not payday:
            continue                                   # nothing is due today

        result = ledger.transfer(tenant, owner, rent, day, "rent")
        if result.ok:
            props.set_missed_days(prop_id, 0)
            paid.append(tenant)
        elif missed == 0:
            # Payday and they could not pay: the grace period starts.
            props.set_missed_days(prop_id, 1)
            state.change(tenant, "patience", -e.PATIENCE_LOSS_MISSED_RENT)
            overdue.append(tenant)
        else:
            # A retry during the grace period failed.
            missed += 1
            if missed > e.RENT_GRACE_DAYS:
                props.evict(prop_id)
                state.change(tenant, "patience", -e.PATIENCE_LOSS_EVICTED)
                evicted.append(tenant)
            else:
                props.set_missed_days(prop_id, missed)
                overdue.append(tenant)

    return {"paid": paid, "overdue": overdue, "evicted": evicted}


def apply_homeless(state, props):
    """Agents with no home lose patience every day. Returns their keys."""
    homeless = []
    for key in state.alive_keys():
        if props.home_of(key) is None:
            state.change(key, "patience", -e.HOMELESS_PATIENCE_LOSS_PER_DAY)
            homeless.append(key)
    return homeless