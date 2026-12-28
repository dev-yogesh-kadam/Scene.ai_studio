"""Close people's own old credits at GO LIVE (8-organization-credits-only.md, section 2; START-HERE.md section 5, step 7,
after the backup and the migration).

    python scripts/close_personal_credits.py            shows each person's balance and the total; changes nothing
    python scripts/close_personal_credits.py --apply    takes each balance to 0, one event each ("old credits closed"),
                                                        in one transaction; a second run does nothing

It never touches an organization's balance, the credit history, projects or files.

Amounts are shown in credits as people see them (Task 8: 1 credit = ₹1, scene/units.py), with the stored units beside
them (10 units = 1 credit), which the events hold.

Stop Studio while --apply runs (the scripts/start.bat window closed, no worker running): a job refunded at the same
moment would give credits back to a person after their balance was read. Run it again afterwards: it finds nothing.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from scene import personal_credits, units  # noqa: E402
from scene.config import load_settings  # noqa: E402
from scene.db import Database  # noqa: E402


def main(argv=None, db=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="close them (without it, only shows them). Stop Studio first.")
    args = parser.parse_args(argv)
    if db is None:
        settings = load_settings()
        db = Database(settings.database_url, seed=False, loop_guard="off", time_zone=settings.time_zone)
    rows, total = personal_credits.close(db, apply=args.apply)
    for row in rows:
        print("  {:>6}  {:<40}  {:>14} credits  ({:,} units)".format(row["id"], row["email"], units.shown(row["credits"]), row["credits"]))
    if args.apply:
        print("Closed: {} people, {} ({:,} units). Each has one \"old credits closed\" event.".format(
            len(rows), units.credits_text(total), total) if rows else "Nothing to close: everyone's own credits are at 0 already.")
    else:
        print("{} people have {} of their own ({:,} units). Nothing was changed: run with --apply to close them.".format(
            len([r for r in rows if r["credits"] > 0]), units.credits_text(total), total))
    return rows, total


if __name__ == "__main__":
    main()
