"""A project's Assets (Task 30, 27-project-assets.md): one place of its own under each project, apart from its modules,
for the characters, places, props, voices and scripts every module of the project can take a copy of.

- `projects.kind`: 'module' (every row there was: a project's own canvas, Module 1, and its modules) or 'assets' (the
  project's Assets place: a row under the project, so files, rights, conversations and credits work as in a module).
  An Assets row always has a project (`projects_assets_in_project`), and a project has one at most
  (`projects_one_assets`, a unique index: two people opening Assets at once make one row; project_assets.py inserts
  ON CONFLICT DO NOTHING, then reads it).
- `assets.source_asset_id`: the entry of the project's Assets a module's NeuralCore entry was copied from (ON DELETE SET
  NULL: deleting an asset leaves its copies in the modules). `assets.source_version`: the asset's `version` when it
  was copied. `assets.version`: an entry's version, 1 to start (Release B counts new looks with it and offers Update).
  A module holds one copy of an asset at most (`assets_one_copy`): the same asset taken twice is the copy it has.

Nothing that exists is moved: today's references stay in Module 1, and no Assets row is made here (it is made when a
project's Assets is first opened or added to).

Downgrade loses nothing: every row that names an Assets place (any column with a foreign key to projects, any
project_id or module_id column, and a module memory's run "ep-<id>" in run_state) is moved to its project's own canvas (Module 1)
before the Assets rows go. Where Module 1 already has a row under the same unique key, the moved one is kept beside it
under a distinct name: a board's kind becomes "assets-<kind>", a conversation's tab and a Claude session's run get
"-assets", a memory key and a memory note's path get an "assets/" prefix. A duplicate membership or invite (the same
grant twice) is left as Module 1's one. A row that may be one at a time while open (a running agent turn, an active
Director run, a waiting limit request, a pending access request) that would be a second one on Module 1 is closed
(interrupted, stopped, withdrawn, declined), never deleted. Then the indexes, the checks and the columns go.

Revision 0046, after 0045 (model kind). Chained by the lead at the merge; was written as 0047 on 0044 in its lane, re-chained
at the merge so there is one straight line. Made 27 December 2026."""

from scene.schema import sql

revision = "0046"
down_revision = "0045"   # after 0045 (model kind), re-chained by the lead at the merge
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE projects ADD COLUMN kind TEXT NOT NULL DEFAULT 'module' "
        "CONSTRAINT projects_kind_check CHECK (kind IN ('module', 'assets'))")
    sql("ALTER TABLE projects ADD CONSTRAINT projects_assets_in_project CHECK (kind <> 'assets' OR parent_id IS NOT NULL)")
    sql("CREATE UNIQUE INDEX projects_one_assets ON projects (parent_id) WHERE kind = 'assets'")

    sql("ALTER TABLE assets ADD COLUMN source_asset_id BIGINT REFERENCES assets(id) ON DELETE SET NULL")
    sql("ALTER TABLE assets ADD COLUMN source_version INTEGER")
    sql("ALTER TABLE assets ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CONSTRAINT assets_version_check CHECK (version >= 1)")
    sql("CREATE UNIQUE INDEX assets_one_copy ON assets (project_id, source_asset_id) WHERE source_asset_id IS NOT NULL")


# An Assets place's row of another table (x), and its project's own canvas (p.parent_id) where it goes on a downgrade.
OF_ASSETS = "FROM projects p WHERE p.id = x.project_id AND p.kind = 'assets'"

# Every column that names a project or module: one with a foreign key to projects (but projects.parent_id), or named
# project_id or module_id without one (credit_events.project_id has none). Moved to Module 1, whatever lane added it.
MOVE_ALL = """DO $$ DECLARE r record; BEGIN
    FOR r IN SELECT c.conrelid::regclass::text AS tab, a.attname AS col FROM pg_constraint c
             JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
             WHERE c.contype = 'f' AND c.confrelid = 'projects'::regclass AND c.conrelid <> 'projects'::regclass
             UNION SELECT quote_ident(k.table_name), k.column_name::name FROM information_schema.columns k
             JOIN information_schema.tables t ON t.table_schema = k.table_schema AND t.table_name = k.table_name
             WHERE k.table_schema = 'public' AND t.table_type = 'BASE TABLE' AND k.table_name <> 'projects'
             AND k.column_name IN ('project_id', 'module_id') LOOP
        EXECUTE format('UPDATE %s x SET %I = p.parent_id FROM projects p WHERE p.id = x.%I AND p.kind = %L',
                       r.tab, r.col, r.col, 'assets');
    END LOOP; END $$"""


def _if_table(table, statement):
    """Run `statement` only when `table` exists (another lane's migration before this one may add or drop tables)."""
    sql("DO $do$ BEGIN IF to_regclass('public.{}') IS NOT NULL THEN EXECUTE $q${}$q$; END IF; END $do$".format(table, statement))


def _rename_clashes(table, keys, column, new_value):
    """Before the move: an Assets row whose unique key (keys + column) Module 1 has already gets a name of its own."""
    same = " AND ".join("y.{0} IS NOT DISTINCT FROM x.{0}".format(k) for k in keys + [column])
    _if_table(table, "UPDATE {t} x SET {c} = {v} {f} AND EXISTS (SELECT 1 FROM {t} y WHERE y.project_id = p.parent_id AND {s})".format(
        t=table, c=column, v=new_value, f=OF_ASSETS, s=same))


def _close_clashes(table, keys, open_row, closed):
    """Before the move: an open Assets row that would be a second open one on Module 1 is closed (never deleted)."""
    same = "".join(" AND y.{0} IS NOT DISTINCT FROM x.{0}".format(k) for k in keys)
    _if_table(table, "UPDATE {t} x SET {c} {f} AND {ox} AND EXISTS (SELECT 1 FROM {t} y WHERE y.project_id = p.parent_id{s} AND {oy})".format(
        t=table, c=closed, f=OF_ASSETS, ox=open_row.format("x"), oy=open_row.format("y"), s=same))


def downgrade():
    # 1. What Module 1 has under the same unique key: the Assets one is kept beside it, under a name of its own.
    _rename_clashes("boards", ["user_id"], "kind", "'assets-' || x.kind")
    _rename_clashes("conversations", ["user_id"], "tab", "x.tab || '-assets'")
    _rename_clashes("claude_sessions", ["user_id"], "run", "x.run || '-assets'")
    _rename_clashes("user_memory", ["user_id"], "key", "'assets/' || x.key")
    sql("UPDATE run_state x SET path = 'assets/' || x.path FROM projects p WHERE p.kind = 'assets' AND x.run = 'ep-' || p.id "
        "AND EXISTS (SELECT 1 FROM run_state y WHERE y.user_id = x.user_id AND y.run = 'ep-' || p.parent_id AND y.path = x.path)")
    sql("UPDATE run_state x SET run = 'ep-' || p.parent_id FROM projects p WHERE p.kind = 'assets' AND x.run = 'ep-' || p.id")
    # 2. One open at a time: a second open one on Module 1 is closed.
    _close_clashes("agent_turns", ["user_id", "tab"], "{}.state = 'running'", "state = 'interrupted'")
    _close_clashes("director_runs", [], "{}.status NOT IN ('done', 'stopped')", "status = 'stopped'")
    _close_clashes("limit_requests", ["org_id", "user_id", "period"], "{}.state = 'waiting'", "state = 'withdrawn'")
    _close_clashes("access_requests", ["user_id", "item_id"], "{}.status = 'pending'", "status = 'declined'")
    # 3. The same grant twice (a membership, an invite): Module 1's one stands for both.
    for table, key in (("project_members", "user_id"), ("invite_projects", "invite_id")):
        _if_table(table, "DELETE FROM {t} x USING projects p WHERE p.id = x.project_id AND p.kind = 'assets' "
                         "AND EXISTS (SELECT 1 FROM {t} y WHERE y.project_id = p.parent_id AND y.{k} = x.{k})".format(t=table, k=key))
    # 4. Every row that names an Assets place, moved to Module 1.
    sql(MOVE_ALL)
    sql("DELETE FROM projects WHERE kind = 'assets'")
    sql("DROP INDEX assets_one_copy")
    sql("ALTER TABLE assets DROP COLUMN version")
    sql("ALTER TABLE assets DROP COLUMN source_version")
    sql("ALTER TABLE assets DROP COLUMN source_asset_id")

    sql("DROP INDEX projects_one_assets")
    sql("ALTER TABLE projects DROP CONSTRAINT projects_assets_in_project")
    sql("ALTER TABLE projects DROP COLUMN kind")
