"""Task 41 (38-price-shown-and-no-double-charge.md, Part 3): one press of Generate makes one job.

The page makes a submission id (a UUID) when Generate is pressed and sends it with the job's settings. A request sent
again with it (its answer was lost, or two arrived at the same moment) is answered with the job the first one made:
nothing is made or charged twice (studio.create_job, JobManager.add).

Column `jobs.submission`: that id, '' for every job made before and for work no page asked for (a plan's step, the
agent's own tools, the console). A unique index on (user_id, submission) where it is set: two requests at the same
moment can't both write a job; the second's insert fails inside add's transaction, so its charge goes with it.
Column `jobs.submission_hash`: a hash of what that press sent (its settings and the content of its files), so the same
id sent with other settings is refused (409) and never answered with a job made for something else; '' where unset.

Downgrade: the index and the column go. TEMPORARY number 0056 (the master renumbers it at go-live), after 0055 (Task
37E). Made 29 December 2026."""

from scene.schema import sql

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE jobs ADD COLUMN submission text NOT NULL DEFAULT '' CHECK (length(submission) <= 64)")
    sql("ALTER TABLE jobs ADD COLUMN submission_hash text NOT NULL DEFAULT '' CHECK (length(submission_hash) <= 64)")
    sql("CREATE UNIQUE INDEX jobs_submission_once ON jobs (user_id, submission) WHERE submission <> ''")


def downgrade():
    sql("DROP INDEX IF EXISTS jobs_submission_once")
    sql("ALTER TABLE jobs DROP COLUMN submission_hash")
    sql("ALTER TABLE jobs DROP COLUMN submission")
