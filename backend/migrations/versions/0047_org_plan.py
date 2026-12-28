"""Which plan an organization has (Task 29 Fix 7, 26-studio-fixes-27-dec.md): the last credit plan a Studio admin gave it
in the console's Add credits, "From a plan" (org_plan.py). Plans are bought once, not subscriptions: nothing renews.

Columns of `organizations`, kept as they were on the day the plan was given, so a plan renamed, repriced, switched off
or deleted later never rewrites them:
- `plan_id`: the credit package it was (SET NULL when that package is deleted; the rest stays).
- `plan_name`, `plan_price_inr` (before GST), `plan_credits`, `plan_bonus` (stored units, Task 8), `plan_given` (when),
  `plan_given_by` (the Studio admin; SET NULL when that account goes).
- `plan_seq`: counts each time the plan was given or cleared. The console sends the number it saw, so two clicks at once
  (or two admins) give a plan once: the second is refused.
All of the plan's fields are set together or none (`organizations_plan_whole`). The plan and the credits it adds are
written in one transaction, with the credit event; the console writes it to the audit log.

Existing organizations start with no plan (every column empty, plan_seq 0): none is guessed from old notes.
Row-level security: these are columns of `organizations`, whose forced `widened_only` rule stays as it is (readable only
after the server checked the reader's membership). Downgrade: the check and the columns go (the plans given are lost;
balances and credit events stay). Revision 0047, after 0046. Made 27 December 2026."""

from scene.schema import sql

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

SNAPSHOT = ("plan_name", "plan_price_inr", "plan_credits", "plan_bonus", "plan_given")


def upgrade():
    # every check and foreign key named by hand (as 0044), so the downgrade and later migrations can name them
    sql("ALTER TABLE organizations ADD COLUMN plan_id bigint "
        "CONSTRAINT organizations_plan_id_fkey REFERENCES credit_packages(id) ON DELETE SET NULL")
    sql("ALTER TABLE organizations ADD COLUMN plan_name text "
        "CONSTRAINT organizations_plan_name_length CHECK (length(plan_name) BETWEEN 1 AND 300)")
    sql("ALTER TABLE organizations ADD COLUMN plan_price_inr double precision "
        "CONSTRAINT organizations_plan_price_inr_check CHECK (plan_price_inr >= 0)")
    sql("ALTER TABLE organizations ADD COLUMN plan_credits bigint CONSTRAINT organizations_plan_credits_check CHECK (plan_credits >= 0)")
    sql("ALTER TABLE organizations ADD COLUMN plan_bonus bigint CONSTRAINT organizations_plan_bonus_check CHECK (plan_bonus >= 0)")
    sql("ALTER TABLE organizations ADD COLUMN plan_given timestamptz")
    sql("ALTER TABLE organizations ADD COLUMN plan_given_by bigint "
        "CONSTRAINT organizations_plan_given_by_fkey REFERENCES users(id) ON DELETE SET NULL")
    sql("ALTER TABLE organizations ADD COLUMN plan_seq integer NOT NULL DEFAULT 0 CONSTRAINT organizations_plan_seq_check CHECK (plan_seq >= 0)")
    whole = " AND ".join("({} IS NULL) = (plan_name IS NULL)".format(c) for c in SNAPSHOT[1:])
    sql("ALTER TABLE organizations ADD CONSTRAINT organizations_plan_whole CHECK ({} AND (plan_name IS NOT NULL OR plan_id IS NULL))"
        .format(whole))


NAMED = ("organizations_plan_whole", "organizations_plan_seq_check", "organizations_plan_given_by_fkey",
         "organizations_plan_bonus_check", "organizations_plan_credits_check", "organizations_plan_price_inr_check",
         "organizations_plan_name_length", "organizations_plan_id_fkey")


def downgrade():
    for name in NAMED:
        sql("ALTER TABLE organizations DROP CONSTRAINT {}".format(name))
    for column in ("plan_seq", "plan_given_by", "plan_given", "plan_bonus", "plan_credits", "plan_price_inr", "plan_name", "plan_id"):
        sql("ALTER TABLE organizations DROP COLUMN {}".format(column))
