"""Which generation models an organization may use (Task 31, 28-organization-page-models.md).

One column of `organizations`, `model_source`:
- `both` (the default): ComfyUI models and paid API models, as before;
- `comfyui`: only models that run through ComfyUI;
- `paid`: only models at a paid provider (OpenRouter, ElevenLabs and any other).
The choice only narrows: a model off for the whole Studio stays off. Only a Studio admin changes it, on the console,
and the console writes the old and new value to the audit log. The rule itself is `model_rules.py`.

Every existing organization gets `both`, so everything keeps working exactly as before. Row-level security: a column of
`organizations`, whose forced `widened_only` rule stays as it is. Downgrade: the check and the column go (the choices
made are lost; nothing else changes). Revision 0048, after 0047. Made 28 December 2026."""

from scene.schema import sql

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE organizations ADD COLUMN model_source text NOT NULL DEFAULT 'both' "
        "CONSTRAINT organizations_model_source_check CHECK (model_source IN ('both', 'comfyui', 'paid'))")


def downgrade():
    sql("ALTER TABLE organizations DROP CONSTRAINT organizations_model_source_check")
    sql("ALTER TABLE organizations DROP COLUMN model_source")
