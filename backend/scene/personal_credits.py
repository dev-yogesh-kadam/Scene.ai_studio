"""People's own old credits (before organizations): read them, and close them at go-live (8-organization-credits-only.md,
section 2). scripts/credits_report.py and scripts/close_personal_credits.py are their command lines.

- `report`: each person's credits and the total, read only. Run before and after the live migration: the numbers must be
  the same (the migration changes no credit).
- `close`: each balance taken to 0 with one event per person (reason "old credits closed", the exact amount), and the
  setting credits.CLOSED_MARK written, in one transaction; never a number set without its event. A second run finds
  nothing to close and changes nothing. It never touches an organization's balance, the history, projects or files.
  Work already paid from old credits finishes; if it is refunded later, credits.refund writes the refund and a matching
  "old credits closed" event, so the person stays at 0."""

import time

from .credits import CLOSED, CLOSED_MARK
from .db import as_everyone


def report(db):
    """[(id, email, name, credits)] of everyone with credits of their own, by id, and the total."""
    with as_everyone():
        rows = db.all("SELECT id, email, name, credits FROM users WHERE credits <> 0 ORDER BY id")
        total = db.one("SELECT COALESCE(SUM(credits), 0) AS n FROM users")["n"]
    return rows, int(total)


def close(db, apply=False, now=None):
    """Without `apply`: what would be closed (report). With it: every person's old credits to 0, one event each, in one
    transaction. Returns (the rows closed, their total)."""
    if not apply:
        return report(db)
    now = time.time() if now is None else now
    with db.transaction(), as_everyone():
        rows = db.all("SELECT id, email, name, credits FROM users WHERE credits > 0 ORDER BY id FOR UPDATE")
        for row in rows:
            db.run("UPDATE users SET credits = 0 WHERE id = ? AND credits = ?", (row["id"], row["credits"]))
            db.run("INSERT INTO credit_events (user_id, amount, reason, note, created) VALUES (?, ?, ?, ?, ?)",
                   (row["id"], -row["credits"], CLOSED, "Credits belong to organizations now", now))
        db.run("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO NOTHING", (CLOSED_MARK, str(now)))
    if db.shared is not None:
        db.shared.changed("settings")
    return rows, sum(r["credits"] for r in rows)
