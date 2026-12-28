"""Shared credits and limits (Task 5, credits.py, payer.py): one balance per organization, limits per person inside it.

- `organizations.credits`: the organization's balance (never below 0, a CHECK). A new one starts at 0; only a Studio
  admin adds or takes credits (the console), each change an event. `switched_off` / `switched_off_by`: a Studio admin
  turned it off (the console): nothing paid starts in it, and waiting work stops before its next paid call, until it is
  turned on again. `member_day`, `member_month`, `admin_day`, `admin_month`: the daily and monthly limits of its
  Members and of its Admins, in credits (empty: no limit; 0 is a real limit: nothing may be spent). The Owner has none.
- `organization_members.day_rule` / `day_limit`, `month_rule` / `month_limit`: a person's own limit in place of their
  role's: 'role' (follows the role, the default), 'none' (no limit) or 'own' (`*_limit`, a number; 0 a real limit).
- `credit_events.org_id`: the organization that paid (or got back) the credits; empty on a person's own events (old
  welcome, invite and admin grant rows, and refunds of work paid before this change). `user_id` stays the person who
  used them. `charged_at`: on a refund, when the credits it gives back were charged, so it lowers the use of that day
  and month. `plan_id`: the plan a reservation (or its unused part) belongs to. `model` and `cost_usd`: what the
  credits paid for and what it cost the studio, for the console. `project_id` loses its foreign key: an event keeps the
  module it was spent in after that module is deleted (its project's total, Task 14).
- `jobs.org_id`, `agent_plans.org_id`, `agent_turns.org_id`: the payer saved when the work started. A refund goes to it
  even after the person left, the project moved or the module was deleted.

Use (a person's day and month) is counted from the events, by the calendar day and month in settings.time_zone,
charges less refunds, each refund on the day of the charge it gives back. Nothing resets by a scheduled job.

No existing credit, balance or row is changed: old events keep an empty org_id (a person's own), every organization
starts at 0 and with no limits. Row-level security: credit_events keeps its own_rows rule (the person who used them);
the server reads an organization's events only after checking the reader's role in it (as_everyone).
Downgrade: the columns go; events of organizations are deleted first (a person's balance never held them), and
project ids of deleted modules are emptied before the foreign key comes back.
Revision 0040, after 0039. Made 26 December 2026."""

from scene.schema import sql

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None

RULES = "('role', 'none', 'own')"


def upgrade():
    sql("ALTER TABLE organizations ADD COLUMN credits bigint NOT NULL DEFAULT 0 CHECK (credits >= 0)")
    sql("ALTER TABLE organizations ADD COLUMN switched_off timestamptz")
    sql("ALTER TABLE organizations ADD COLUMN switched_off_by bigint REFERENCES users(id) ON DELETE SET NULL")
    for column in ("member_day", "member_month", "admin_day", "admin_month"):
        sql("ALTER TABLE organizations ADD COLUMN {} bigint CHECK ({} >= 0)".format(column, column))

    for period in ("day", "month"):
        sql("ALTER TABLE organization_members ADD COLUMN {p}_rule text NOT NULL DEFAULT 'role' CHECK ({p}_rule IN {r})".format(p=period, r=RULES))
        sql("ALTER TABLE organization_members ADD COLUMN {p}_limit bigint CHECK ({p}_limit >= 0)".format(p=period))
        sql("ALTER TABLE organization_members ADD CONSTRAINT organization_members_{p}_own CHECK (({p}_rule = 'own') = ({p}_limit IS NOT NULL))"
            .format(p=period))

    sql("ALTER TABLE credit_events ADD COLUMN org_id bigint REFERENCES organizations(id)")
    sql("ALTER TABLE credit_events ADD COLUMN charged_at timestamptz")
    sql("ALTER TABLE credit_events ADD COLUMN plan_id bigint")
    sql("ALTER TABLE credit_events ADD COLUMN model text")
    sql("ALTER TABLE credit_events ADD COLUMN cost_usd double precision")
    sql("ALTER TABLE credit_events DROP CONSTRAINT IF EXISTS credit_events_project_id_fkey")
    sql("CREATE INDEX credit_events_org_use ON credit_events (org_id, user_id, COALESCE(charged_at, created)) WHERE org_id IS NOT NULL")
    sql("CREATE INDEX credit_events_org ON credit_events (org_id, created) WHERE org_id IS NOT NULL")
    sql("CREATE INDEX credit_events_job ON credit_events (job_id) WHERE job_id IS NOT NULL")
    sql("CREATE INDEX credit_events_plan ON credit_events (plan_id) WHERE plan_id IS NOT NULL")

    sql("ALTER TABLE jobs ADD COLUMN org_id bigint REFERENCES organizations(id)")
    sql("CREATE INDEX jobs_org ON jobs (org_id, created) WHERE org_id IS NOT NULL")
    sql("ALTER TABLE agent_plans ADD COLUMN org_id bigint REFERENCES organizations(id)")
    sql("ALTER TABLE agent_turns ADD COLUMN org_id bigint REFERENCES organizations(id)")


def downgrade():
    sql("ALTER TABLE agent_turns DROP COLUMN org_id")
    sql("ALTER TABLE agent_plans DROP COLUMN org_id")
    sql("DROP INDEX jobs_org")
    sql("ALTER TABLE jobs DROP COLUMN org_id")
    sql("DELETE FROM credit_events WHERE org_id IS NOT NULL")
    sql("DROP INDEX credit_events_plan")
    sql("DROP INDEX credit_events_job")
    sql("DROP INDEX credit_events_org")
    sql("DROP INDEX credit_events_org_use")
    sql("UPDATE credit_events SET project_id = NULL WHERE project_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.id = credit_events.project_id)")
    sql("ALTER TABLE credit_events ADD CONSTRAINT credit_events_project_id_fkey FOREIGN KEY (project_id) "
        "REFERENCES projects(id) ON DELETE SET NULL")
    for column in ("cost_usd", "model", "plan_id", "charged_at", "org_id"):
        sql("ALTER TABLE credit_events DROP COLUMN {}".format(column))
    for period in ("day", "month"):
        sql("ALTER TABLE organization_members DROP CONSTRAINT organization_members_{}_own".format(period))
        sql("ALTER TABLE organization_members DROP COLUMN {}_limit".format(period))
        sql("ALTER TABLE organization_members DROP COLUMN {}_rule".format(period))
    for column in ("admin_month", "admin_day", "member_month", "member_day"):
        sql("ALTER TABLE organizations DROP COLUMN {}".format(column))
    sql("ALTER TABLE organizations DROP COLUMN switched_off_by")
    sql("ALTER TABLE organizations DROP COLUMN switched_off")
    sql("ALTER TABLE organizations DROP COLUMN credits")
