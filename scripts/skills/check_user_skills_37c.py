"""Task 37C, once before its go-live: which skills users already keep, and which drafts wait in the console, hold a
Studio skill's mark, its text or the title of a hidden (craft) skill (user_skills.studio_copy, the check every save
makes since 37C). Read only, unless --apply.

    python scripts/skills/check_user_skills_37c.py [--out report.txt] [--test] [--apply]

--out     where the report is written as well as printed (default: printed only)
--test    the test database (SCENE_TEST_DATABASE_URL) instead of the studio's own
--apply   only flags: writes "Task 37C check: <reason>" into the admin note of each user skill found. Nothing is turned
          off, changed or deleted, and drafts are never touched (an admin can't publish one that fails the check).
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from scene import skills, user_skills  # noqa: E402
from scene.db import Database, as_everyone  # noqa: E402

FLAG = "Task 37C check: "


def check(db, skills_folder=None, apply=False):
    """[(kind, id, owner, title, reason)] of what fails the check, and the counts read. kind: "skill" or "draft"."""
    found = skills.load()
    out = []
    with as_everyone():
        rows = db.all("SELECT k.id, k.user_id, k.title, k.description, k.text, k.admin_note, u.email FROM user_skills k "
                      "LEFT JOIN users u ON u.id = k.user_id ORDER BY k.id")
    for row in rows:
        reason = user_skills.studio_copy(row["text"], row["title"], row["description"], found)
        if reason:
            out.append(("skill", row["id"], row["email"] or str(row["user_id"]), row["title"], reason))
            if apply and not str(row["admin_note"] or "").startswith(FLAG):
                with as_everyone():
                    db.change("UPDATE user_skills SET admin_note = ? WHERE id = ?", ((FLAG + reason)[:1000], row["id"]))
    drafts = skills.drafts(skills_folder)
    for draft in drafts:
        reason = user_skills.studio_copy(draft["text"], draft["title"], draft["desc"], found)
        if reason:
            out.append(("draft", draft["id"], draft["by_name"] or str(draft["by"]), draft["title"], reason))
    return out, len(rows), len(drafts)


def main(argv=None):
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--out")
    args.add_argument("--test", action="store_true")
    args.add_argument("--apply", action="store_true")
    args.add_argument("--skills", help="the skills folder whose drafts/ is read (default: the studio's)")
    opts = args.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if opts.test:
        db = Database(os.environ["SCENE_TEST_DATABASE_URL"], seed=False, loop_guard="off")
    else:
        from scene.config import load_settings
        settings = load_settings()
        db = Database(settings.database_url, seed=False, loop_guard="off", time_zone=settings.time_zone)
    failed, n_rows, n_drafts = check(db, opts.skills, opts.apply)
    lines = ["Task 37C copy check: {} user skills and {} drafts read; {} fail{}.".format(
        n_rows, n_drafts, len(failed), " (admin notes written)" if opts.apply and failed else "")]
    for kind, ident, owner, title, reason in failed:
        lines.append("  {} {}  {}  “{}”: {}".format(kind, ident, owner, title, reason))
    report = "\n".join(lines) + "\n"
    print(report, end="")
    if opts.out:
        Path(opts.out).write_text(report, encoding="utf-8")
    return failed


if __name__ == "__main__":
    main()
