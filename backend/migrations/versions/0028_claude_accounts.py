"""Several Claude accounts for the agent (docs/claude-on-this-pc.md, "Accounts").

An account is a Claude subscription signed in on this PC, or an Anthropic API key. API keys stay what they were: keys
of the Anthropic provider. A subscription becomes a key row of the Claude on this PC provider, with no secret:

- `provider_keys.owner_id`: the Studio user a subscription serves (no one yet: only admins may use it). NULL on keys.
- `provider_keys.config_dir`: its Claude Code folder (CLAUDE_CONFIG_DIR); '' is Claude Code's own (~/.claude).
- `provider_keys.email`: the Claude account it is signed in as, so the same one is never added twice.
- `claude_sessions.account_id`: the account a tab's session runs on (the console's "chats using it").
- `users.claude_account`: the account a person's new chats take (the owner of subscriptions picks it in Settings).

The account Claude Code here is signed in with today becomes the first one, "Main account", keeping its folder (''),
so the sessions of every chat resume; its usage as last reported (`settings.claude_plan_limits`) moves into its row.

The downgrade removes the subscription rows and the columns, and puts the first account's usage back in `settings`.

Revision 0028, after 0027. Made 2026-12-24."""

from scene.schema import sql

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE provider_keys ADD COLUMN IF NOT EXISTS owner_id BIGINT REFERENCES users(id) ON DELETE SET NULL")
    sql("ALTER TABLE provider_keys ADD COLUMN IF NOT EXISTS config_dir TEXT NOT NULL DEFAULT ''")
    sql("ALTER TABLE provider_keys ADD COLUMN IF NOT EXISTS email TEXT NOT NULL DEFAULT ''")
    sql("CREATE UNIQUE INDEX IF NOT EXISTS provider_keys_email ON provider_keys (provider_id, lower(email)) WHERE email <> ''")
    sql("ALTER TABLE claude_sessions ADD COLUMN IF NOT EXISTS account_id BIGINT")
    sql("ALTER TABLE users ADD COLUMN IF NOT EXISTS claude_account BIGINT")
    sql("""
    INSERT INTO provider_keys (provider_id, label, secret, last4, active, priority, status, last_error, info, config_dir)
    SELECT p.id, 'Main account', '', '', 1, 0, 'unknown', '',
           jsonb_build_object('limits', COALESCE((SELECT s.value::jsonb FROM settings s
                                                  WHERE s.key = 'claude_plan_limits' AND s.value LIKE '{%'), '{}'::jsonb)), ''
    FROM providers p
    WHERE p.kind = 'claude_local' AND NOT EXISTS (SELECT 1 FROM provider_keys k WHERE k.provider_id = p.id)""")
    sql("""
    INSERT INTO settings (key, value) SELECT 'claude_first_account', '1'
    WHERE EXISTS (SELECT 1 FROM providers WHERE kind = 'claude_local')
    ON CONFLICT (key) DO NOTHING""")


def downgrade():
    sql("DELETE FROM settings WHERE key = 'claude_first_account'")
    sql("""
    INSERT INTO settings (key, value)
    SELECT 'claude_plan_limits', (k.info->'limits')::text FROM provider_keys k JOIN providers p ON p.id = k.provider_id
    WHERE p.kind = 'claude_local' AND k.config_dir = '' AND k.info ? 'limits'
    ORDER BY k.id LIMIT 1
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value""")
    sql("DELETE FROM provider_keys WHERE provider_id IN (SELECT id FROM providers WHERE kind = 'claude_local')")
    sql("ALTER TABLE users DROP COLUMN IF EXISTS claude_account")
    sql("ALTER TABLE claude_sessions DROP COLUMN IF EXISTS account_id")
    sql("DROP INDEX IF EXISTS provider_keys_email")
    sql("ALTER TABLE provider_keys DROP COLUMN IF EXISTS email")
    sql("ALTER TABLE provider_keys DROP COLUMN IF EXISTS config_dir")
    sql("ALTER TABLE provider_keys DROP COLUMN IF EXISTS owner_id")
