"""Every organization starts on "ComfyUI models only" (Task 34, 31-locked-paid-models.md item 6).

The user, 28 December 2026: "Already created organizations also get shifted to ComfyUI models only. I'll switch them
once they purchase the plan. If we don't do this they can use the paid models without paying."

- `organizations.model_source` gets the default `comfyui` (0048 made it `both`); orgs.create writes it too.
- Every existing organization is set to `comfyui`, those on `paid` too. Each one's value before is kept in a new column,
  `organizations.model_source_before_0049` (NULL for an organization made after this migration), which only the
  downgrade reads.
- Its waiting jobs on paid models are not touched here: the queue's first look after the start stops each one with
  "This model isn't available in …" and gives its credits back once (jobs._place_provider, Task 31's rule).

Row-level security: a column of `organizations`, whose forced `widened_only` rule stays as it is (the updates here
widen to 'all' for their own statement only). Downgrade: each organization that has a kept value gets it back (one made
after the upgrade keeps the one it has), the default is `both` again and the column goes. Revision 0049, after 0048.
Made 28 December 2026."""

from scene.schema import sql

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def _widened(statement):
    """Run an UPDATE of every organization: the table's forced rule (widened_only) shows the rows only with app.user_id
    'all', set for this statement alone and put back after."""
    sql("DO $$ DECLARE was text := current_setting('app.user_id', true); BEGIN "
        "PERFORM set_config('app.user_id', 'all', true); " + statement + "; "
        "PERFORM set_config('app.user_id', COALESCE(was, ''), true); END $$")


def upgrade():
    sql("ALTER TABLE organizations ADD COLUMN model_source_before_0049 text "
        "CONSTRAINT organizations_model_source_before_0049_check "
        "CHECK (model_source_before_0049 IS NULL OR model_source_before_0049 IN ('both', 'comfyui', 'paid'))")
    _widened("UPDATE organizations SET model_source_before_0049 = model_source, model_source = 'comfyui'")
    sql("ALTER TABLE organizations ALTER COLUMN model_source SET DEFAULT 'comfyui'")


def downgrade():
    _widened("UPDATE organizations SET model_source = model_source_before_0049 WHERE model_source_before_0049 IS NOT NULL")
    sql("ALTER TABLE organizations ALTER COLUMN model_source SET DEFAULT 'both'")
    sql("ALTER TABLE organizations DROP CONSTRAINT organizations_model_source_before_0049_check")
    sql("ALTER TABLE organizations DROP COLUMN model_source_before_0049")
