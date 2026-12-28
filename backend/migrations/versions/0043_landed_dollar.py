"""The dollar a studio already used stays until an admin changes it (Task 9, 5-credit-prices.md section 1).

The code's default for `inr_per_usd` became 100 (the landed dollar: exchange rate, OpenRouter's fee and card charges),
but a studio that never saved the setting ran on the old default, ₹88. So that nothing moves the dollar without the
console's Rates save, this stores 88 where no value is stored yet, on a studio that has accounts (one in use). A new,
empty installation stores nothing and starts at 100. A value already stored is never touched.

What this wrote is marked (`inr_per_usd_0043`); the downgrade removes the value only when it wrote it and nobody changed
it since, and the mark.

Revision 0043, after 0042. Made 26 December 2026."""

from scene.schema import sql

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

OLD_DEFAULT = "88"
MARK = "inr_per_usd_0043"


def upgrade():
    sql("""
    WITH written AS (
        INSERT INTO settings (key, value) SELECT 'inr_per_usd', '{v}' WHERE EXISTS (SELECT 1 FROM users)
        ON CONFLICT (key) DO NOTHING RETURNING key)
    INSERT INTO settings (key, value) SELECT '{m}', '{v}' FROM written
    ON CONFLICT (key) DO UPDATE SET value = excluded.value""".format(v=OLD_DEFAULT, m=MARK))


def downgrade():
    sql("""DELETE FROM settings WHERE key = 'inr_per_usd' AND value = '{v}'
           AND EXISTS (SELECT 1 FROM settings WHERE key = '{m}')""".format(v=OLD_DEFAULT, m=MARK))
    sql("DELETE FROM settings WHERE key = '{}'".format(MARK))
