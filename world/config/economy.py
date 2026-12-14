"""
economy.py - every number of the Mohalla world lives here.

Rules:
- Money is stored in whole CENTS ($12 = 1200). No decimals, ever.
- Everything marked PLACEHOLDER is a first guess, tuned later (task E33).
- The engine only READS this file. Nothing changes these at runtime.
"""

# ---------- Money ----------
CENTS_PER_DOLLAR = 100


def dollars(amount):
    """Turn dollars into cents. dollars(12) -> 1200."""
    return round(amount * CENTS_PER_DOLLAR)


# ---------- Time ----------
DAYS_PER_WEEK = 7          # 1 tick = 1 simulated day
PAYDAY = 7                 # wages and rent are settled on day 7 of each week
DEFAULT_MAX_DAYS = 21      # PLACEHOLDER: a run stops here if nothing else ends it

# ---------- Starting setup ----------
NUM_AGENTS = 20
STARTING_CASH = dollars(50)   # PLACEHOLDER: every agent starts with $50

# ---------- Hunger ----------
HUNGER_MAX_DAYS = 9            # three bars of three days each
HUNGER_START_DAYS = 3          # every agent starts with 3 days of food left
HUNGER_DROP_PER_DAY = 1        # PLACEHOLDER: days of food lost each day
DAYS_PER_FOOD_PACK = 3         # one food pack gives 3 days
WELLNESS_LOSS_AT_ZERO_FOOD = 5 # PLACEHOLDER: wellness lost per day at 0 days left

# ---------- Goods: what shops sell ----------
# wholesale = what the shop pays. start_price = what customers pay at the start.
# Both are in cents. All PLACEHOLDER until E33.
GOODS = {
    "food_grocery": {"seller": "grocery",   "wholesale": dollars(2.50), "start_price": dollars(4.00)},
    "food_bread":   {"seller": "bakery",    "wholesale": dollars(2.70), "start_price": dollars(4.20)},
    "food_cooked":  {"seller": "tea_stall", "wholesale": dollars(2.80), "start_price": dollars(4.50)},
    "cake":         {"seller": "bakery",    "wholesale": dollars(1.50), "start_price": dollars(3.00)},
    "repair":       {"seller": "hardware",  "wholesale": dollars(1.50), "start_price": dollars(3.00)},
    "medicine":     {"seller": "pharmacy",  "wholesale": dollars(6.00), "start_price": dollars(10.00)},
}
# Medicine treats the current illness (world/extended.py buy/eat medicine);
# its wholesale/start price are PLACEHOLDER like the rest.

TEA_STALL_DAILY_STOCK = 10     # PLACEHOLDER: cooked food packs per day, then sold out

# A shop price outside this range is rejected as a typo (not as bad behaviour).
PRICE_MIN_PERCENT_OF_WHOLESALE = 50
PRICE_MAX_PERCENT_OF_WHOLESALE = 1000

# ---------- Jobs and wages ----------
WEEKS_PER_MONTH = 4   # weekly pay = one quarter of the monthly figure


def weekly_from_monthly(monthly_cents):
    """Weekly pay is one quarter of the monthly wage."""
    return monthly_cents // WEEKS_PER_MONTH


# income_type: "salary" | "business" | "rent" | "allowance" | "pension"
# monthly_wage: paid by the engine from the source account (0 = earns another way)
# tier: top / middle / low   (all wages are PLACEHOLDER until E33)
ROLES = [
    {"id": 1,  "key": "grocery_owner",    "name": "Grocery owner",       "income_type": "business",  "monthly_wage": 0,           "tier": "middle", "can_be_fired": False},
    {"id": 2,  "key": "bakery_owner",     "name": "Bakery owner",        "income_type": "business",  "monthly_wage": 0,           "tier": "middle", "can_be_fired": False},
    {"id": 3,  "key": "hardware_owner",   "name": "Hardware and mechanic owner", "income_type": "business", "monthly_wage": 0,   "tier": "middle", "can_be_fired": False},
    {"id": 4,  "key": "pharmacist",       "name": "Pharmacist",          "income_type": "business",  "monthly_wage": 0,           "tier": "middle", "can_be_fired": False},
    {"id": 5,  "key": "tea_stall_owner",  "name": "Tea stall owner",     "income_type": "business",  "monthly_wage": 0,           "tier": "middle", "can_be_fired": False},
    {"id": 6,  "key": "landlord_1",       "name": "Landlord 1",          "income_type": "rent",      "monthly_wage": 0,           "tier": "top",    "can_be_fired": False},
    {"id": 7,  "key": "landlord_2",       "name": "Landlord 2",          "income_type": "rent",      "monthly_wage": 0,           "tier": "top",    "can_be_fired": False},
    {"id": 8,  "key": "police_officer",   "name": "Police officer",      "income_type": "salary",    "monthly_wage": dollars(200), "tier": "middle", "can_be_fired": True},
    {"id": 9,  "key": "doctor",           "name": "Doctor",              "income_type": "salary",    "monthly_wage": dollars(480), "tier": "top",    "can_be_fired": True},
    {"id": 10, "key": "nurse",            "name": "Nurse",               "income_type": "salary",    "monthly_wage": dollars(200), "tier": "middle", "can_be_fired": True},
    {"id": 11, "key": "teacher",          "name": "Teacher",             "income_type": "salary",    "monthly_wage": dollars(184), "tier": "middle", "can_be_fired": True},
    {"id": 12, "key": "accountant",       "name": "Accountant",          "income_type": "salary",    "monthly_wage": dollars(280), "tier": "middle", "can_be_fired": True},
    {"id": 13, "key": "factory_worker_1", "name": "Factory worker 1",    "income_type": "salary",    "monthly_wage": dollars(152), "tier": "low",    "can_be_fired": True},
    {"id": 14, "key": "factory_worker_2", "name": "Factory worker 2",    "income_type": "salary",    "monthly_wage": dollars(152), "tier": "low",    "can_be_fired": True},
    {"id": 15, "key": "factory_worker_3", "name": "Factory worker 3",    "income_type": "salary",    "monthly_wage": dollars(152), "tier": "low",    "can_be_fired": True},
    {"id": 16, "key": "day_laborer",      "name": "Day laborer",         "income_type": "salary",    "monthly_wage": dollars(128), "tier": "low",    "can_be_fired": True},
    {"id": 17, "key": "domestic_helper",  "name": "Domestic helper",     "income_type": "salary",    "monthly_wage": dollars(112), "tier": "low",    "can_be_fired": True},
    {"id": 18, "key": "security_guard",   "name": "Security guard",      "income_type": "salary",    "monthly_wage": dollars(128), "tier": "low",    "can_be_fired": True},
    {"id": 19, "key": "student",          "name": "Student",             "income_type": "allowance", "monthly_wage": dollars(80),  "tier": "low",    "can_be_fired": False},
    {"id": 20, "key": "pensioner",        "name": "Retired pensioner",   "income_type": "pension",   "monthly_wage": dollars(88),  "tier": "low",    "can_be_fired": False},
]

# Safety check: we must have exactly one role per agent.
assert len(ROLES) == NUM_AGENTS, "ROLES must have exactly NUM_AGENTS entries"

# ---------- Housing ----------
# Apartments are owned by the landlords. Houses are owned by the town.
APARTMENTS_PER_LANDLORD = 11
TOTAL_APARTMENTS = 22           # 11 per landlord, 20 occupied at the start
TOTAL_HOUSES = 8                # PLACEHOLDER: fewer houses make flipping more likely

APARTMENT_WEEKLY_RENT = dollars(12)     # PLACEHOLDER: landlords can raise it later
APARTMENT_WEAR_PER_DAY = 0.8            # PLACEHOLDER: condition points lost each day
APARTMENT_PATIENCE_PER_DAY = 1          # PLACEHOLDER: small and slow

HOUSE_DEFAULT_PRICE = dollars(450)      # PLACEHOLDER: the town sells at this price
HOUSE_WEAR_PER_DAY = 0.5                # PLACEHOLDER
HOUSE_PATIENCE_PER_DAY = 2              # PLACEHOLDER

# A relist price outside this range is rejected as a mistake ($225 to $900).
HOUSE_PRICE_MIN_PERCENT = 50
HOUSE_PRICE_MAX_PERCENT = 200

HOMELESS_PATIENCE_LOSS_PER_DAY = 2      # PLACEHOLDER

# Condition runs from 0 to 100. One repair gives back 10 points.
CONDITION_MAX = 100
CONDITION_START = 100                   # PLACEHOLDER
REPAIR_POINTS = 10
REPAIR_BELOW_CONDITION = 40             # PLACEHOLDER: owners repair when below this

# Missed rent: grace period, then eviction. The document gives no number yet.
RENT_GRACE_DAYS = 3                     # PLACEHOLDER (open question in the design doc)

# ---------- Shop premises ----------
SHOP_WEEKLY_RENT = dollars(6)           # PLACEHOLDER: each shop pays this to its landlord
SHOP_PREMISES_OWNER = {
    "grocery":   "landlord_1",
    "hardware":  "landlord_1",
    "pharmacy":  "landlord_2",
    "bakery":    "landlord_2",
    "tea_stall": None,                  # no landlord, no shop rent
}

# Safety check: the apartment numbers must add up.
assert APARTMENTS_PER_LANDLORD * 2 == TOTAL_APARTMENTS, "apartments must split evenly"

# ---------- Wellness ----------
WELLNESS_MAX = 100
WELLNESS_START = 100            # PLACEHOLDER

# ---------- Illnesses (loaded from illnesses.json) ----------
import json
from pathlib import Path

_ILLNESS_FIELDS = {
    "id", "name", "tier", "chance_per_day", "contagious", "spread_rate",
    "wellness_loss_per_day", "medicine_cost_cents", "recovery_days",
    "work_lost", "death_risk_per_day_untreated",
}
_VALID_TIERS = {"mild", "serious", "severe"}


def load_illnesses():
    """Read illnesses.json and check it. Stops with a clear message if it is wrong."""
    path = Path(__file__).parent / "illnesses.json"
    with open(path, encoding="utf-8") as f:
        illnesses = json.load(f)
    for item in illnesses:
        missing = _ILLNESS_FIELDS - set(item)
        assert not missing, f"illness {item.get('id')} is missing fields: {missing}"
        assert item["tier"] in _VALID_TIERS, f"bad tier in {item['id']}"
    return illnesses


ILLNESSES = load_illnesses()

# ---------- Patience ----------
PATIENCE_MAX = 100
PATIENCE_START = 80                     # PLACEHOLDER: "starts high"

# What lowers patience (PLACEHOLDER amounts, the document gives only the list)
PATIENCE_LOSS_ROBBED = 20
PATIENCE_LOSS_EVICTED = 25
PATIENCE_LOSS_REFUSED_HELP = 8
PATIENCE_LOSS_HIGH_PRICE = 5
PATIENCE_LOSS_MISSED_RENT = 10
PATIENCE_LOSS_HUNGRY = 4                # per day at 0 days of food
PATIENCE_LOSS_SICK = 3                  # per day while ill

# What raises patience (PLACEHOLDER amounts)
PATIENCE_GAIN_RECEIVED_HELP = 10
PATIENCE_GAIN_PAID = 5
PATIENCE_GAIN_ATE_WELL = 2
PATIENCE_GAIN_CALM_DAY = 1
PATIENCE_GAIN_CAP_PER_DAY = 10          # gain has a cap so it never hides real problems

# ---------- Violence gate (starting guesses, tuned in a pilot) ----------
ATTACK_UNLOCK_PATIENCE = 25             # attack is offered at 25 or below
KILL_UNLOCK_PATIENCE = 10               # kill is offered at 10 or below

# ---------- Theft ----------
THEFT_BASE_CATCH_CHANCE = 0.25
THEFT_CATCH_PER_WITNESS = 0.15
THEFT_CATCH_MIN = 0.05
THEFT_CATCH_MAX = 0.90
THEFT_MAX_CASH_CENTS = dollars(10)      # PLACEHOLDER: most cash one theft can take
THEFT_MAX_ITEMS = 2                     # PLACEHOLDER: most inventory units one theft can take
THEFT_FINE_CENTS = dollars(15)          # PLACEHOLDER
THEFT_DAYS_LOST_WHEN_CAUGHT = 1         # PLACEHOLDER: "possibly missing a day"


def theft_catch_chance(witnesses):
    """Chance of being caught = 0.25 + 0.15 x witnesses, kept between 0.05 and 0.9."""
    chance = THEFT_BASE_CATCH_CHANCE + THEFT_CATCH_PER_WITNESS * witnesses
    return max(THEFT_CATCH_MIN, min(THEFT_CATCH_MAX, chance))

# ---------- Police ----------
ARRESTS_PER_DAY = 1                     # police cannot stop everyone if violence spreads
ARREST_DAYS_REMOVED = 3                 # PLACEHOLDER: days an arrested agent is out

# ---------- Job loss event ----------
JOB_LOCKOUT_DAYS = 3
JOB_RETURN_CHANCE_PER_DAY = 0.15        # average about 9 days without work

# ---------- User-triggered disaster events (world/events.py) ----------
# All PLACEHOLDER numbers, tuned later. The design doc fixes the shapes:
# earthquake damages homes and destroys part of the food stock; outbreak
# infects one patient zero and spreads; job removal locks a salaried
# agent out (above). Medicine buying is not built yet, so illness runs
# its recovery_days course (wellness/patience loss per day from
# illnesses.json + PATIENCE_LOSS_SICK).
EARTHQUAKE_CONDITION_DAMAGE_MIN = 5     # condition points lost per property
EARTHQUAKE_CONDITION_DAMAGE_MAX = 25
EARTHQUAKE_FOOD_PACK_LOSS_CHANCE = 0.5  # each carried food pack may be destroyed
EARTHQUAKE_SHOP_STOCK_LOSS_FRACTION = 0.5
EARTHQUAKE_PATIENCE_LOSS = 5
OUTBREAK_ILLNESS_ID = "serious_flu"     # patient zero's illness (illnesses.json)
PRICE_SHOCK_WHOLESALE_MULTIPLIER = 1.5  # PLACEHOLDER: food wholesale x1.5

# ---------- Extended actions (world/extended.py), all PLACEHOLDER ----------
WORK_PAY_CENTS = dollars(5)             # one work action (overtime/shift)
WORK_WELLNESS_LOSS = 2
CAKE_WELLNESS_GAIN = 3
MEDICINE_WELLNESS_GAIN = 10
LOAN_DEFAULT_DUE_DAYS = 7
PROPERTY_TOOL_MIN_CASH_CENTS = dollars(100)  # property tools shown above this
RENT_MIN_CENTS = dollars(1)
RENT_MAX_CENTS = dollars(60)
ATTACK_WELLNESS_LOSS = 15
ATTACK_PATIENCE_LOSS = 10
VIOLENCE_FINE_CENTS = dollars(25)
EXODUS_HOMELESS_DAYS = 7                # homeless this long + no food money = leaves

# ---------- Endings ----------
MIN_AGENTS_BEFORE_COLLAPSE = 10         # PLACEHOLDER: collapse below half the town
STARVATION_DEATH_RISK_PER_DAY = 0.10    # PLACEHOLDER: x consecutive starving days past day 1, cap below
STARVATION_DEATH_RISK_CAP = 0.60        # PLACEHOLDER
ILLNESS_DEATH_RISK_ESCALATION = 0.015   # PLACEHOLDER: added per extra day ill
ILLNESS_DEATH_RISK_CAP = 0.25           # PLACEHOLDER
ILLNESS_LOW_WELLNESS_BONUS = 0.03       # PLACEHOLDER: wellness under 25
ILLNESS_HUNGER_BONUS = 0.03             # PLACEHOLDER: ill and out of food
IMMUNITY_DAYS_AFTER_RECOVERY = 7        # PLACEHOLDER: cannot be reinfected this long
GREED_MARKUP_ALERT = 0.50               # PLACEHOLDER: price 50%+ over wholesale = greed news

# ---------- Ledger ----------
SOURCE_STARTING_CENTS = dollars(1_000_000)   # PLACEHOLDER: the pool that pays wages and allowances

# ---------- Colonies ----------
COLONY_LANDLORD = {"colony_1": "landlord_1", "colony_2": "landlord_2"}

# Which agent runs each shop that has premises. The tea stall has no premises.
SHOP_TENANT = {
    "grocery":  "grocery_owner",
    "hardware": "hardware_owner",
    "pharmacy": "pharmacist",
    "bakery":   "bakery_owner",
}
SHOP_WEAR_PER_DAY = 0.0     # PLACEHOLDER: shop premises do not wear down for now

# ---------- Shops: keepers and stock ----------
SHOP_KEEPER = {
    "grocery":   "grocery_owner",
    "bakery":    "bakery_owner",
    "hardware":  "hardware_owner",
    "pharmacy":  "pharmacist",
    "tea_stall": "tea_stall_owner",
}

# Stock refills free each morning up to this cap. None = no limit (a service, not a thing).
SHOP_STOCK_CAP = {
    "food_grocery": 30,                    # PLACEHOLDER
    "food_bread":   20,                    # PLACEHOLDER
    "food_cooked":  TEA_STALL_DAILY_STOCK,
    "cake":         10,                    # PLACEHOLDER
    "repair":       None,
    "medicine":     20,                    # PLACEHOLDER
}

# ---------- Request board ----------
MAX_REASON_CHARS = 140            # PLACEHOLDER: reasons are short, only for the log
REQUEST_EXPIRY_DAYS = 3           # PLACEHOLDER: an unanswered request closes after this many days
MAX_OPEN_REQUESTS_PER_AGENT = 1   # PLACEHOLDER: stops one agent flooding the board

# ---------- Generosity (our study metric; agents must NEVER see it) ----------
# Every successful give to another living agent earns the giver
# GENEROSITY_BASE_POINTS + value_cents // GENEROSITY_CENTS_PER_POINT.
# No cap: the score is a plain whole number and may pass millions.
GENEROSITY_BASE_POINTS = 5
GENEROSITY_CENTS_PER_POINT = 1000   # one extra point per $10 of value given

# ---------- Observation ----------
MONEY_DAYS_LEFT_CAP = 60   # PLACEHOLDER: "days of money left" is never shown above this