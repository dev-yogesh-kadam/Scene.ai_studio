"""Shared video links (watch.py, api/watch.py, api/shares.py): one video opened at /v/<public id> by the people who may
watch it, and the choices of its public link.

- `item_access`: one row a person given one item to watch, and nothing else of its project (an access request approved
  as "This video only"). `item_id` (CASCADE: a deleted item takes it), `user_id` (CASCADE: a deleted person too),
  `given_by` (SET NULL when that person goes) and `created`. One row per item and person (the primary key).
- `access_requests.item_id`: the video a request asks for (CASCADE), empty for a request for the whole project. At
  most one waiting request per person, project and video: the partial unique index now has COALESCE(item_id, 0) in it,
  so a request for a video and one for the project don't collide.
- `shares.days` and `shares.show_prompt`: the choices of a public link (/s/<token>): how many days it lasts (7, 30 or
  90; the studio's share_days when not chosen) and whether its page shows the prompt and the model's name.
- `generations.allow_download`: whether people outside the item's project may download it (the /v page and the public
  link). On, as before, until someone in the project with the creator role or above turns it off.

Row-level security: `item_access` gets the usual `own_rows` rule on the person given access; the server reads other
people's rows for an item only after asking whether the person may watch it or manage its project (as_everyone).
Downgrade: requests for a single video are deleted first (the old index allows one waiting request per project).
Revision 0038, after 0037. Made 25 December 2026."""

from scene.schema import sql

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade():
    sql("""CREATE TABLE item_access (
        item_id bigint NOT NULL REFERENCES generations(id) ON DELETE CASCADE,
        user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        given_by bigint REFERENCES users(id) ON DELETE SET NULL,
        created timestamptz NOT NULL,
        PRIMARY KEY (item_id, user_id))""")
    sql("CREATE INDEX item_access_user ON item_access (user_id)")
    own = "current_setting('app.user_id',true) IN ('all',user_id::text)"
    sql("ALTER TABLE item_access ENABLE ROW LEVEL SECURITY")
    sql("ALTER TABLE item_access FORCE ROW LEVEL SECURITY")
    sql("CREATE POLICY own_rows ON item_access USING ({}) WITH CHECK ({})".format(own, own))

    sql("ALTER TABLE access_requests ADD COLUMN item_id bigint REFERENCES generations(id) ON DELETE CASCADE")
    sql("DROP INDEX access_requests_one_pending")
    sql("CREATE UNIQUE INDEX access_requests_one_pending ON access_requests (project_id, user_id, COALESCE(item_id, 0)) "
        "WHERE status = 'pending'")

    sql("ALTER TABLE shares ADD COLUMN days integer NOT NULL DEFAULT 30 CHECK (days BETWEEN 1 AND 365)")
    sql("ALTER TABLE shares ADD COLUMN show_prompt boolean NOT NULL DEFAULT false")
    sql("ALTER TABLE generations ADD COLUMN allow_download boolean NOT NULL DEFAULT true")


def downgrade():
    sql("ALTER TABLE generations DROP COLUMN allow_download")
    sql("ALTER TABLE shares DROP COLUMN show_prompt")
    sql("ALTER TABLE shares DROP COLUMN days")
    sql("DELETE FROM access_requests WHERE item_id IS NOT NULL")
    sql("DROP INDEX access_requests_one_pending")
    sql("ALTER TABLE access_requests DROP COLUMN item_id")
    sql("CREATE UNIQUE INDEX access_requests_one_pending ON access_requests (project_id, user_id) WHERE status = 'pending'")
    sql("DROP TABLE item_access")
