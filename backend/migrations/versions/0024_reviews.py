"""Timeline review: a video of a project or module, its versions (v1, v2, ...) and the correction comments on each.

- `reviews`: one video under review in a project or module (`project_id`), named, made by `user_id`.
- `review_versions`: each upload of it, numbered inside its review (unique review and number, so two uploads at once
  can't both be v2). A version is a library item (`item_id`), never changed after it is made; while a version uses an
  item, the item can't be deleted (RESTRICT: the library says so first).
- `review_comments`: a comment on one version at a time in the video (whole milliseconds), with an optional end and an
  optional point on the picture (fractions of its width and height), a reply one level deep (`parent_id`), and Open or
  Fixed (with the version that fixed it). A deleted comment keeps its row (`deleted`) so its replies stay.

The rows are shared in a project: the routes ask `sharing.require` first and read them on everyone's behalf
(db.as_everyone), as for other shared project data. Each table still has the `own_rows` rule on its `user_id` (who made
the row), like every table of users' rows. A person's rows outlive them: `user_id` is SET NULL when a user goes, so one
member leaving never takes a team's review with them. A project or module deleted takes its reviews with it (CASCADE).

Revision 0024, after 0023. Made 2026-12-22."""

from scene.schema import sql

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

TABLES = ("reviews", "review_versions", "review_comments")


def upgrade():
    sql("""CREATE TABLE reviews (
        id bigserial PRIMARY KEY,
        user_id bigint REFERENCES users(id) ON DELETE SET NULL,
        project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        name text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
        created timestamptz NOT NULL,
        updated timestamptz NOT NULL)""")
    sql("CREATE INDEX reviews_project ON reviews (project_id, updated DESC)")
    sql("""CREATE TABLE review_versions (
        id bigserial PRIMARY KEY,
        review_id bigint NOT NULL REFERENCES reviews(id) ON DELETE CASCADE,
        number integer NOT NULL CHECK (number > 0),
        name text NOT NULL DEFAULT '' CHECK (length(name) <= 80),
        note text NOT NULL DEFAULT '' CHECK (length(note) <= 500),
        item_id bigint NOT NULL REFERENCES generations(id) ON DELETE RESTRICT,
        duration_ms integer NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
        fps double precision NOT NULL DEFAULT 0 CHECK (fps >= 0),
        width integer NOT NULL DEFAULT 0,
        height integer NOT NULL DEFAULT 0,
        user_id bigint REFERENCES users(id) ON DELETE SET NULL,
        created timestamptz NOT NULL,
        UNIQUE (review_id, number))""")
    sql("CREATE INDEX review_versions_item ON review_versions (item_id)")
    sql("""CREATE TABLE review_comments (
        id bigserial PRIMARY KEY,
        version_id bigint NOT NULL REFERENCES review_versions(id) ON DELETE CASCADE,
        parent_id bigint REFERENCES review_comments(id) ON DELETE CASCADE,
        user_id bigint REFERENCES users(id) ON DELETE SET NULL,
        body text NOT NULL CHECK (length(body) <= 2000),
        start_ms integer NOT NULL CHECK (start_ms >= 0),
        end_ms integer CHECK (end_ms IS NULL OR end_ms >= start_ms),
        x double precision CHECK (x IS NULL OR x BETWEEN 0 AND 1),
        y double precision CHECK (y IS NULL OR y BETWEEN 0 AND 1),
        status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'fixed')),
        fixed_in_version_id bigint REFERENCES review_versions(id) ON DELETE SET NULL,
        fixed_by bigint REFERENCES users(id) ON DELETE SET NULL,
        fixed_at timestamptz,
        created timestamptz NOT NULL,
        edited timestamptz,
        deleted timestamptz)""")
    sql("CREATE INDEX review_comments_version ON review_comments (version_id, start_ms)")
    sql("CREATE INDEX review_comments_parent ON review_comments (parent_id) WHERE parent_id IS NOT NULL")
    own = "current_setting('app.user_id',true) IN ('all',user_id::text)"
    for table in TABLES:
        sql("ALTER TABLE {} ENABLE ROW LEVEL SECURITY".format(table))
        sql("ALTER TABLE {} FORCE ROW LEVEL SECURITY".format(table))
        sql("CREATE POLICY own_rows ON {} USING ({}) WITH CHECK ({})".format(table, own, own))


def downgrade():
    for table in reversed(TABLES):
        sql("DROP TABLE {}".format(table))
