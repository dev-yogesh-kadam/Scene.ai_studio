"""When a person last used a Studio session (Task 36, 33-auto-logout.md): `sessions.active`.

A Studio sign-in ends after `idle_minutes` (config, 120) without a person at the keyboard. `sessions.seen` can't say
that: any request writes it, the live connection and polling too. `active` is written only when the session starts
and by the page's activity ping (POST /api/auth/active), and every request compares it (api/deps.user_for_token).

Existing sessions: one used in the last 2 hours (`seen`) gets `active` = now, the full 2 hours from the go-live; any
other gets `seen` (else `created`), so a session unused for over 2 hours is signed out once, at its next request.
Console and "view as" sessions get it too but never read it (their own 12 hours and 1 hour still apply).

Tabs opened before the go-live run the old page, which sends no activity ping. So the go-live moment is kept in
`settings` (`idle_signout_from`, seconds since 1970): for the first idle_minutes after it, a request that changes
something (not a GET) also counts as use (deps.session_user), and someone typing in an old tab isn't cut off. Once a
tab is reloaded it pings like any other.

Row-level security: a column of `sessions`, whose forced own_rows rule stays as it is (the backfill widens to 'all'
for its own statement only). Downgrade: the column and the setting go; nothing else changes. Revision 0053, after 0052 (renumbered
at deploy). Made 28 December 2026."""

from scene.schema import sql

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE sessions ADD COLUMN active timestamptz")
    sql("DO $$ DECLARE was text := current_setting('app.user_id', true); BEGIN "
        "PERFORM set_config('app.user_id', 'all', true); "
        "UPDATE sessions SET active = CASE WHEN seen > now() - interval '2 hours' THEN now() "
        "ELSE COALESCE(seen, created) END; "
        "PERFORM set_config('app.user_id', COALESCE(was, ''), true); END $$")
    sql("INSERT INTO settings (key, value) VALUES ('idle_signout_from', extract(epoch FROM now())::text) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value")


def downgrade():
    sql("DELETE FROM settings WHERE key = 'idle_signout_from'")
    sql("ALTER TABLE sessions DROP COLUMN active")
