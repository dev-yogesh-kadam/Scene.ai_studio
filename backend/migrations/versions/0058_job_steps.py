"""Task 56 (53-where-the-time-went.md): where a generation's time went. revision 0058, after 0057 (numbered at go-live):
the master renumbers it at go-live.

- `jobs.steps` (JSONB, NULL for a job made before): the steps the job went through, each {"step", "start", "end"} and,
  when there are several, its clip and try (job_steps.py). Saved as each step ends, so a failed, cancelled or
  interrupted job shows how far it got. Never shown in Studio: the console's Jobs alone reads it.
- `jobs.slowest_step` (text, NULL when none is recorded): the recorded step that took longest, written with the steps,
  for the Jobs list's filter; indexed for it. `jobs_steps_done` (workflow, finished) of the done jobs with a record: the
  usual length of each step for a model (job_steps.usual).
- The setting `steps_recorded_from`: when recording began (this migration's moment), for the older jobs' line
  "Recorded from (date)".

Downgrade: the two columns, their index and the setting go. Made 29 December 2026."""

from scene.schema import sql

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE jobs ADD COLUMN steps JSONB")
    sql("ALTER TABLE jobs ADD COLUMN slowest_step text CHECK (slowest_step IS NULL OR length(slowest_step) <= 40)")
    sql("CREATE INDEX jobs_slowest_step ON jobs (slowest_step, created) WHERE slowest_step IS NOT NULL")
    sql("CREATE INDEX jobs_steps_done ON jobs (workflow, finished) WHERE status = 'done' AND steps IS NOT NULL")
    sql("INSERT INTO settings (key, value) VALUES ('steps_recorded_from', CAST(extract(epoch FROM now()) AS text)) "
        "ON CONFLICT (key) DO NOTHING")


def downgrade():
    sql("DELETE FROM settings WHERE key = 'steps_recorded_from'")
    sql("DROP INDEX IF EXISTS jobs_steps_done")
    sql("DROP INDEX IF EXISTS jobs_slowest_step")
    sql("ALTER TABLE jobs DROP COLUMN slowest_step")
    sql("ALTER TABLE jobs DROP COLUMN steps")
