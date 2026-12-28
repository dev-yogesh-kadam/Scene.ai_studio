"""Project productions and their durable assignments."""
from scene.schema import sql

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade():
    sql("""CREATE TABLE director_runs (
        id text PRIMARY KEY, user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        created double precision NOT NULL, status text NOT NULL, data text NOT NULL)""")
    sql("CREATE INDEX director_project ON director_runs (project_id, created DESC)")
    sql("CREATE UNIQUE INDEX director_active ON director_runs (project_id) WHERE status NOT IN ('done','stopped')")
    sql("ALTER TABLE director_runs ENABLE ROW LEVEL SECURITY")
    sql("ALTER TABLE director_runs FORCE ROW LEVEL SECURITY")
    own = "current_setting('app.user_id',true) IN ('all',user_id::text)"
    sql(f"CREATE POLICY own_rows ON director_runs USING ({own}) WITH CHECK ({own})")


def downgrade():
    sql("DROP TABLE director_runs")
