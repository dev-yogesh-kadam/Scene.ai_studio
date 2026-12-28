"""A credit limit for each module (Task 14, module_limits.py): an organization's Owner and Admins limit what a module,
and a whole project, may use in total, over all time and by everybody together. A limit is not a balance: nothing is
moved or reserved.

- `projects.credit_limit`: what this module may use in total (on a project's own row: what its own canvas may use, like
  a module). Empty: no limit (the default); 0: nothing more can be made there.
- `projects.project_limit` (a project's own row only): what the project, its own canvas and all its modules together,
  may use in total.
- `projects.new_module_limit` (a project's own row only): the limit each new module of the project starts with
  (empty: none).
- `credit_events.top_id`: the project the event's module (`project_id`) was in when it was written, so a deleted
  module's use stays in its project's total. Filled here for the events whose module still exists. No foreign key, as
  project_id has none.
- `limit_requests.period` may now be 'module' (a module's limit, `project_id` the module, or a project's own canvas)
  or 'project' (the whole project's, `project_id` the project). `limit_requests.project_id` gets its foreign key, ON
  DELETE CASCADE: a waiting request of a deleted module goes with it (rows naming no project left are deleted first).
  The one-waiting index `limit_requests_one_waiting` keys on the kind too, so a module's request and the whole
  project's on the same main canvas are two (a person's day and month request stays one).

Use is counted from the events, as for a person's day and month: charges less refunds (`generation`, `agent`,
`refund`) of the project's organization with that module (`project_id`) or project (`top_id`). Nothing resets.
Downgrade: module and project requests are deleted, the foreign key, the check and the columns go back as they were.
Revision 0042, after 0041. Made 26 December 2026."""

from scene.schema import sql

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade():
    for column in ("credit_limit", "project_limit", "new_module_limit"):
        sql("ALTER TABLE projects ADD COLUMN {0} bigint CHECK ({0} >= 0)".format(column))

    sql("ALTER TABLE credit_events ADD COLUMN top_id bigint")
    sql("UPDATE credit_events e SET top_id = COALESCE(p.parent_id, p.id) FROM projects p WHERE p.id = e.project_id")
    sql("CREATE INDEX credit_events_module_use ON credit_events (org_id, project_id) WHERE org_id IS NOT NULL AND project_id IS NOT NULL")
    sql("CREATE INDEX credit_events_project_use ON credit_events (org_id, top_id) WHERE org_id IS NOT NULL AND top_id IS NOT NULL")

    sql("ALTER TABLE limit_requests DROP CONSTRAINT IF EXISTS limit_requests_period_check")
    sql("ALTER TABLE limit_requests ADD CONSTRAINT limit_requests_period_check CHECK (period IN ('day', 'month', 'module', 'project'))")
    sql("ALTER TABLE limit_requests ADD CONSTRAINT limit_requests_scope CHECK ((period IN ('module', 'project')) = (project_id IS NOT NULL))")
    sql("DELETE FROM limit_requests r WHERE r.project_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.id = r.project_id)")
    sql("ALTER TABLE limit_requests ADD CONSTRAINT limit_requests_project_id_fkey FOREIGN KEY (project_id) "
        "REFERENCES projects(id) ON DELETE CASCADE")
    sql("DROP INDEX limit_requests_one_waiting")
    sql("CREATE UNIQUE INDEX limit_requests_one_waiting ON limit_requests (org_id, user_id, COALESCE(project_id, 0), "
        "(period = 'project')) WHERE state = 'waiting'")


def downgrade():
    sql("DROP INDEX limit_requests_one_waiting")
    sql("ALTER TABLE limit_requests DROP CONSTRAINT limit_requests_project_id_fkey")
    sql("ALTER TABLE limit_requests DROP CONSTRAINT limit_requests_scope")
    sql("DELETE FROM limit_requests WHERE period IN ('module', 'project')")
    sql("ALTER TABLE limit_requests DROP CONSTRAINT limit_requests_period_check")
    sql("ALTER TABLE limit_requests ADD CONSTRAINT limit_requests_period_check CHECK (period IN ('day', 'month'))")
    sql("CREATE UNIQUE INDEX limit_requests_one_waiting ON limit_requests (org_id, user_id, COALESCE(project_id, 0)) "
        "WHERE state = 'waiting'")

    sql("DROP INDEX credit_events_project_use")
    sql("DROP INDEX credit_events_module_use")
    sql("ALTER TABLE credit_events DROP COLUMN top_id")
    for column in ("new_module_limit", "project_limit", "credit_limit"):
        sql("ALTER TABLE projects DROP COLUMN {}".format(column))
