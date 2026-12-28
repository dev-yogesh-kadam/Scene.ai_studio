"""The Scene providers (Studio_automation, over the Scene Provider API v1) and On this PC (the tools the studio ran
itself, 0018) leave the studio, as ComfyUI did in 0019: the studio offers no model until a new provider kind is added.

- Their providers are deleted, and with them their keys and the models those keys unlocked (ON DELETE CASCADE).
  Past jobs keep the provider note they were made with (jobs.provider) and their library items.
- `providers.kind` may only be Claude's now: 'claude_local' or 'anthropic'.

The downgrade lets those kinds be used again; their providers are not put back (add one again to use it).

Revision 0022, after 0021. Made 2026-12-19."""

from scene.schema import sql

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

KINDS = "('claude_local', 'anthropic')"
KINDS_BEFORE = "('scene_provider_v1', 'claude_local', 'anthropic', 'local_tools')"


def _kinds(kinds):
    sql("ALTER TABLE providers DROP CONSTRAINT IF EXISTS providers_kind_known")
    sql("ALTER TABLE providers ADD CONSTRAINT providers_kind_known CHECK (kind IN {})".format(kinds))


def upgrade():
    gone = "(SELECT id FROM providers WHERE kind IN ('scene_provider_v1', 'local_tools'))"
    sql("DELETE FROM provider_models WHERE provider_id IN {}".format(gone))
    sql("DELETE FROM provider_keys WHERE provider_id IN {}".format(gone))
    sql("DELETE FROM providers WHERE kind IN ('scene_provider_v1', 'local_tools')")
    _kinds(KINDS)


def downgrade():
    _kinds(KINDS_BEFORE)
