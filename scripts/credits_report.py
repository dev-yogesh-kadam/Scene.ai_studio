"""Print each person's own credits and the total, read only (Task 5): before and after the live migration, the numbers
must be the same. Organizations' balances are printed after them, apart, and the open invites that still carry credits
(made before Task 5: they work, but add none). Amounts are in credits as people see them (Task 8: 1 credit = ₹1), with
the stored units, the numbers compared, beside them (10 units = 1 credit).

    python scripts/credits_report.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from scene import personal_credits, units  # noqa: E402
from scene.config import load_settings  # noqa: E402
from scene.db import Database, as_everyone  # noqa: E402


def main(db=None):
    if db is None:
        settings = load_settings()
        db = Database(settings.database_url, seed=False, loop_guard="off", time_zone=settings.time_zone)
    rows, total = personal_credits.report(db)
    print("People's own credits:")
    for row in rows:
        print("  {:>6}  {:<40}  {:>14} credits  ({:,} units)".format(row["id"], row["email"], units.shown(row["credits"]), row["credits"]))
    print("  {} people with credits, total {} ({:,} units)".format(len(rows), units.credits_text(total), total))
    with as_everyone():
        orgs = db.all("SELECT ref, name, credits FROM organizations WHERE deleted IS NULL ORDER BY id")
    held = sum(o["credits"] for o in orgs)
    print("Organizations: {}, total {} ({:,} units)".format(len(orgs), units.credits_text(held), held))
    # Studio invites made before Task 5 that still carry credits or a daily limit: they still work, but add none
    with as_everyone():
        carried = db.all("SELECT id, email, credits, daily_cap, expires FROM invites WHERE used_at IS NULL AND revoked_at IS NULL "
                         "AND (credits > 0 OR daily_cap IS NOT NULL) ORDER BY id")
    print("Open invites that carry credits or a limit (they add none any more): {}".format(len(carried)))
    for row in carried:
        print("  invite {:>5}  {:<40}  {:>10} credits  limit {}".format(row["id"], row["email"], units.shown(row["credits"] or 0),
                                                                     "none" if row["daily_cap"] is None else units.credits_text(row["daily_cap"])))
    return rows, total


if __name__ == "__main__":
    main()
