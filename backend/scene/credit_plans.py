"""Credit plans (Task 15, 12-plan-and-credits-page.md): the `credit_packages` the console's Pricing keeps, as people see
them on the Plan and credits page (/settings/plan). Nothing can be bought yet: no payment, order or request is made here.

- `active(db)`: the plans on offer, lowest price first, with only what a card shows. Credits stay stored units (Task 8:
  10 units = 1 credit = ₹1); the page shows them through format.ts.
- `SUGGESTED` and `add_suggested(db)`: the console's "Add suggested plans": made once, only while there are none, also
  with two clicks at once (the table is locked for the check and the insert).

A plan's price or switching it off never changes any balance: nothing here touches organizations or credit events.
"""

import time

from .db import as_everyone

# What a card shows, and nothing else (no "active", no "created").
CARD = ("id", "name", "price_inr", "credits", "bonus_credits", "description", "popular")
DESCRIPTION_MOST = 120

# The console's suggested plans, in stored units: shown credits = (credits + bonus) / 10. Prices before GST.
SUGGESTED = (
    {"name": "Starter", "price_inr": 499, "credits": 5000, "bonus_credits": 0, "popular": 0,
     "description": "To try Studio with a small team."},
    {"name": "Team", "price_inr": 1999, "credits": 20000, "bonus_credits": 1000, "popular": 1,
     "description": "For a team making videos every week."},
    {"name": "Studio", "price_inr": 4999, "credits": 50000, "bonus_credits": 5000, "popular": 0,
     "description": "For bigger projects and longer films."},
)


def _card(row):
    found = {key: row[key] for key in CARD}
    found["popular"] = bool(found["popular"])
    found["description"] = found["description"] or ""
    return found


def active(db):
    """The active plans, lowest price first, each only as its card shows it."""
    with as_everyone():
        rows = db.all("SELECT {} FROM credit_packages WHERE active = 1 ORDER BY price_inr, id".format(", ".join(CARD)))
    return [_card(row) for row in rows]


def add_suggested(db, now=None):
    """The three suggested plans, made only while there are no plans at all. Returns the ids made ([] when there were
    plans already: a second click, or two at once, makes nothing more)."""
    made = []
    with db.transaction(), as_everyone():
        # a second request waits here until the first has committed, then sees its plans
        db.run("LOCK TABLE credit_packages IN SHARE ROW EXCLUSIVE MODE")
        if db.one("SELECT 1 AS found FROM credit_packages LIMIT 1") is not None:
            return made
        for plan in SUGGESTED:
            row = dict(plan, active=1, created=now or time.time())
            made.append(db.run("INSERT INTO credit_packages ({}) VALUES ({})".format(", ".join(row), ", ".join("?" * len(row))),
                               tuple(row.values())))
    return made
