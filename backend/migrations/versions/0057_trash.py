"""Task 55A (52-recycle-bin.md): deleted work can come back for 30 days (trash.py).

Items: deleting one moves its row out of `generations` into `deleted_items`, in one transaction with its files moving
to the bin folder (storage/bin, served by no route). Every query of `generations` then leaves it out by itself.
- `id`: the item's own id, kept, so a restore puts the row back with the same id (chats, plans and "Made from" name it).
- `user_id` (CASCADE): its maker, whose row it was. `project_id` (SET NULL): where it was, for the listing; a project
  deleted for good takes its deleted items with it first (trash.purge_project).
- `item`: the whole row as it was (to_jsonb of the generations row, without its generated search column).
- `links`: what the deletion unlinked that a restore puts back: {"assets": [ids whose made_from named it],
  "moderation": [ids of its moderation records]} (both SET NULL keys of 0007).
- `deleted_by` (SET NULL), `deleted`: who and when. `bin`: its folder inside the bin, relative.
Row-level security: the usual `own_rows` rule (the maker's rows); the console reads it widened.

Projects and modules: `projects.deleted` and `deleted_by` mark one as deleted. Nothing of it is moved or removed:
sharing.role_in answers as if nobody is in it, so every route closes it; a restore clears the two columns. A person's
Quick creations project keeps its `quick_of` in `deleted_quick_of` while it is deleted (the unique index
projects_one_quick stays as it is, so a new one can be made meanwhile); a restore gives it back when no other is there.

Downgrade: refused while anything is in the bin (a deleted item or a deleted project), so going back empties nothing:
restore or empty the bin first (55-notes.md, "Going back"). Then the table and the three columns go.

Revision 0057, after 0056 (numbered at go-live). Made 29 December 2026."""

from alembic import op

from scene.schema import sql

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE projects ADD COLUMN deleted timestamptz")
    sql("ALTER TABLE projects ADD COLUMN deleted_by bigint REFERENCES users(id) ON DELETE SET NULL")
    sql("ALTER TABLE projects ADD COLUMN deleted_quick_of bigint REFERENCES users(id) ON DELETE SET NULL")
    sql("CREATE INDEX projects_deleted ON projects (deleted) WHERE deleted IS NOT NULL")
    sql("""CREATE TABLE deleted_items (
        id bigint PRIMARY KEY,
        user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        project_id bigint REFERENCES projects(id) ON DELETE SET NULL,
        item jsonb NOT NULL,
        links jsonb NOT NULL DEFAULT '{}'::jsonb,
        bin text NOT NULL DEFAULT '' CHECK (length(bin) <= 200),
        deleted_by bigint REFERENCES users(id) ON DELETE SET NULL,
        deleted timestamptz NOT NULL)""")
    sql("CREATE INDEX deleted_items_user ON deleted_items (user_id, deleted)")
    sql("CREATE INDEX deleted_items_project ON deleted_items (project_id)")
    sql("CREATE INDEX deleted_items_deleted ON deleted_items (deleted)")
    own = "current_setting('app.user_id',true) IN ('all',user_id::text)"
    sql("ALTER TABLE deleted_items ENABLE ROW LEVEL SECURITY")
    sql("ALTER TABLE deleted_items FORCE ROW LEVEL SECURITY")
    sql("CREATE POLICY own_rows ON deleted_items USING ({}) WITH CHECK ({})".format(own, own))


def downgrade():
    conn = op.get_bind().connection.driver_connection
    conn.execute("SELECT set_config('app.user_id', 'all', true)")   # every user's rows (row-level security)
    items = conn.execute("SELECT COUNT(*) FROM deleted_items").fetchone()[0]
    projects = conn.execute("SELECT COUNT(*) FROM projects WHERE deleted IS NOT NULL").fetchone()[0]
    if items or projects:
        raise RuntimeError("0057: {} deleted items and {} deleted projects or modules are in the bin. Going back would lose "
                           "them: restore or empty them first (55-notes.md, Going back).".format(items, projects))
    sql("DROP TABLE deleted_items")
    sql("DROP INDEX projects_deleted")
    sql("ALTER TABLE projects DROP COLUMN deleted_quick_of")
    sql("ALTER TABLE projects DROP COLUMN deleted_by")
    sql("ALTER TABLE projects DROP COLUMN deleted")
