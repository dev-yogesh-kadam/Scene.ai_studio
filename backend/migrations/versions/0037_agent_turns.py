"""The agent's turns (turns.py): a message to the agent runs on the server, not in the page's request, so a refresh or a
closed page neither loses it nor stops it.

- `agent_turns`: one row a message, owned by the person who sent it (`user_id`, CASCADE). `id` is the turn's id, made by
  the page (8 to 64 letters, digits, - or _), so the same message sent twice is one turn. `project_id` (CASCADE, NULL
  for work in no project) and `tab` (the agent tab's id, "main" when none) say which conversation it is in.
- The message as the page shows it: `instruction` (the words shown), `parts`, `auto` (the studio sent it to carry a run
  on), `changes` (the `at` of the plan it changes, from "change this plan"). Never the model's prompt or the history.
- `state`: running, done, error, stopped or interrupted (the studio stopped while it ran; never run again by itself).
  At most one running turn a tab (a partial unique index).
- What came of it, as the user may see it (internals.for_user): `answer` (the plan line), or `error` and `out` (an
  account that ran out). `started`, `finished`; `kept` once the page has kept it in the conversation.
- `holder` and `beat`: the process that runs it and when it last said so. A running turn whose beat is old is one a
  process that stopped left behind: interrupted. `watched`: when a page last asked another process about it (it
  counts as watching, so the holder does not stop it as unwatched).

Row-level security: the usual `own_rows` rule. Rows kept 10 minutes ago, or older than 7 days, are deleted by turns.py.
Revision 0037, after 0036. Made 25 December 2026."""

from scene.schema import sql

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade():
    sql("""CREATE TABLE agent_turns (
        id text PRIMARY KEY CHECK (id ~ '^[A-Za-z0-9_-]{8,64}$'),
        user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        project_id bigint REFERENCES projects(id) ON DELETE CASCADE,
        tab text NOT NULL,
        instruction text NOT NULL DEFAULT '',
        parts jsonb,
        auto boolean NOT NULL DEFAULT false,
        changes double precision,
        state text NOT NULL DEFAULT 'running' CHECK (state IN ('running', 'done', 'error', 'stopped', 'interrupted')),
        answer jsonb,
        error text,
        out jsonb,
        holder text NOT NULL DEFAULT '',
        beat timestamptz,
        watched timestamptz,
        started timestamptz NOT NULL,
        finished timestamptz,
        kept timestamptz)""")
    sql("CREATE UNIQUE INDEX agent_turns_one_running ON agent_turns (user_id, COALESCE(project_id, 0), tab) "
        "WHERE state = 'running'")
    sql("CREATE INDEX agent_turns_tab ON agent_turns (user_id, project_id, tab, started)")
    sql("CREATE INDEX agent_turns_running ON agent_turns (beat) WHERE state = 'running'")
    own = "current_setting('app.user_id',true) IN ('all',user_id::text)"
    sql("ALTER TABLE agent_turns ENABLE ROW LEVEL SECURITY")
    sql("ALTER TABLE agent_turns FORCE ROW LEVEL SECURITY")
    sql("CREATE POLICY own_rows ON agent_turns USING ({}) WITH CHECK ({})".format(own, own))


def downgrade():
    sql("DROP TABLE agent_turns")
