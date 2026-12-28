"""OpenRouter as a provider (kind 'openrouter', providers/openrouter.py): two paid video models, Seedance 2.6 Flash
(video/@seedance_2_6_flash) and Seedance 2.6 (video/@seedance_2_6).

- `providers.kind` may be 'openrouter'.
- One OpenRouter provider is added with no key (legacy 'openrouter:main'), so its card shows in the console before any
  key exists; the key is added on that card. Running this again never adds a second one.
- Each model gets its own price row in workflow_pricing, offered to admins only (admins_only = 1): our cost plus about
  30% at ₹88 a dollar and ₹100 per 1,000 credits (docs/pricing.md, "OpenRouter's video models"). A row that exists
  is never overwritten. The studio refuses a job on these models when its row has no credits_per_second: they never
  fall back to the video rate (20 credits a second, far below their cost).

The downgrade removes the price rows (only while they are this migration's: still admins only, at these prices), the
provider with its keys and models, and the kind.

Revision 0029, after 0028. Made 2026-12-24."""

import json

from scene.schema import sql

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

KINDS = "('claude_local', 'anthropic', 'comfyui', 'openrouter')"
KINDS_BEFORE = "('claude_local', 'anthropic', 'comfyui')"
# workflow -> (credits a second at 720p, the factor at 1080p)
PRICES = {"video/@seedance_2_6_flash": (120, 2.0), "video/@seedance_2_6": (290, 2.46)}


def _kinds(kinds):
    sql("ALTER TABLE providers DROP CONSTRAINT IF EXISTS providers_kind_known")
    sql("ALTER TABLE providers ADD CONSTRAINT providers_kind_known CHECK (kind IN {})".format(kinds))


def _factors(f1080):
    return json.dumps({"resolution": {"720": 1.0, "1080": f1080}})


def upgrade():
    _kinds(KINDS)
    sql("""
    INSERT INTO providers (kind, name, base_url, active, priority, legacy)
    SELECT 'openrouter', 'OpenRouter', '', 1, 0, 'openrouter:main'
    WHERE NOT EXISTS (SELECT 1 FROM providers WHERE kind = 'openrouter')
    ON CONFLICT (legacy) WHERE legacy <> '' DO NOTHING""")
    for workflow, (per_second, f1080) in PRICES.items():
        sql("""
        INSERT INTO workflow_pricing (workflow, credits_per_second, factors, enabled, admins_only)
        VALUES ('{}', {}, '{}', 1, 1)
        ON CONFLICT (workflow) DO NOTHING""".format(workflow, per_second, _factors(f1080)))


def downgrade():
    for workflow, (per_second, f1080) in PRICES.items():
        sql("""
        DELETE FROM workflow_pricing WHERE workflow = '{}' AND admins_only = 1 AND credits_per_second = {}
          AND base_credits IS NULL""".format(workflow, per_second))
    sql("DELETE FROM provider_models WHERE provider_id IN (SELECT id FROM providers WHERE kind = 'openrouter')")
    sql("DELETE FROM provider_keys WHERE provider_id IN (SELECT id FROM providers WHERE kind = 'openrouter')")
    sql("DELETE FROM providers WHERE kind = 'openrouter'")
    _kinds(KINDS_BEFORE)
