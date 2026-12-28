"""Automatic takeover, Claude to Claude: the monthly budget of each Anthropic API key (docs/claude-on-this-pc.md,
"Takeover").

A chat whose account runs out (its usage limit, its billing, signed out) goes on on an API key, which is billed per use.
So a key takes over only once an admin gives it a monthly budget, and while that has room. With a budget, every call
the agent makes on the key counts against it (an estimate, from the tokens Claude reported and credits.CLAUDE_PRICES):
at 80% the admins are told, at 100% the key is not used for the agent until the month turns or the budget is raised.

- `claude_key_budgets`: one row per key with a budget. `monthly_usd` is the budget; `month` ("2026-12") the month
  `spent_usd` and `reserved_usd` count; a call reserves before it runs (so calls at once can't pass the budget
  together) and settles what it spent after. A key's row goes with the key.
- `claude_account_rests`: an account (a subscription or a key) that ran out rests until `until` (the reset time Claude
  reported, else 15 minutes), so later messages don't try it first; it survives a restart. Kept apart from
  provider_keys.cooldown_until, which the providers' refresh clears whenever a key's list of models reads again.

Whether takeover happens by itself or asks first, and whether a moved chat returns to its own account, are settings
rows (`claude_takeover`, `claude_takeover_return`), written by the console: no table change.

Revision 0030, after 0029 (OpenRouter). Made 2026-12-24."""

from scene.schema import sql

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade():
    sql("""
    CREATE TABLE IF NOT EXISTS claude_key_budgets (
        key_id BIGINT PRIMARY KEY REFERENCES provider_keys(id) ON DELETE CASCADE,
        monthly_usd NUMERIC(12, 2) NOT NULL CHECK (monthly_usd > 0),
        month TEXT NOT NULL DEFAULT '',
        spent_usd NUMERIC(16, 6) NOT NULL DEFAULT 0 CHECK (spent_usd >= 0),
        reserved_usd NUMERIC(16, 6) NOT NULL DEFAULT 0 CHECK (reserved_usd >= 0),
        changed DOUBLE PRECISION
    )""")
    sql("""
    CREATE TABLE IF NOT EXISTS claude_account_rests (
        key_id BIGINT PRIMARY KEY REFERENCES provider_keys(id) ON DELETE CASCADE,
        until DOUBLE PRECISION NOT NULL,
        reason TEXT NOT NULL DEFAULT ''
    )""")


def downgrade():
    sql("DROP TABLE IF EXISTS claude_account_rests")
    sql("DROP TABLE IF EXISTS claude_key_budgets")
    sql("DELETE FROM settings WHERE key IN ('claude_takeover', 'claude_takeover_return')")
