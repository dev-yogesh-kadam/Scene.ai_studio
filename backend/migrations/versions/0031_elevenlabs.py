"""ElevenLabs as a provider (kind 'elevenlabs', providers/elevenlabs.py): voiceovers, Eleven v4 (audio/@speech), and
sound effects, Eleven Sound Effects (audio/@eleven_sound_effects), for every Studio user.

- `providers.kind` may be 'elevenlabs'.
- One ElevenLabs provider is added with no key (legacy 'elevenlabs:main'), so its card shows in the console before any
  key exists; the key is added on that card. Running this again never adds a second one.
- `workflow_pricing` gets `credits_per_1000_chars` and `min_credits`: a voiceover is priced by its characters (credits
  for each 1,000, rounded up, at least min_credits), not as 5 seconds whatever its length. Both are edited in Pricing.
- The price rows, for everyone (admins_only = 0), at ₹88 a dollar and ₹100 per 1,000 credits (docs/pricing.md,
  "ElevenLabs"): Eleven v4 95 credits per 1,000 characters, at least 10; Eleven Sound Effects 45 credits a job. A row
  that exists is never overwritten: only its new, empty character price is filled in.

The downgrade removes the price rows (only while they are this migration's), the two columns, the provider with its
keys and models, and the kind.

Revision 0031, after 0030 (Claude takeover). Made 2026-12-24."""

from scene.schema import sql

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

KINDS = "('claude_local', 'anthropic', 'comfyui', 'openrouter', 'elevenlabs')"
KINDS_BEFORE = "('claude_local', 'anthropic', 'comfyui', 'openrouter')"
SPEECH, SOUND = "audio/@speech", "audio/@eleven_sound_effects"
PER_1000, LEAST, SOUND_CREDITS = 95, 10, 45


def _kinds(kinds):
    sql("ALTER TABLE providers DROP CONSTRAINT IF EXISTS providers_kind_known")
    sql("ALTER TABLE providers ADD CONSTRAINT providers_kind_known CHECK (kind IN {})".format(kinds))


def upgrade():
    _kinds(KINDS)
    sql("ALTER TABLE workflow_pricing ADD COLUMN IF NOT EXISTS credits_per_1000_chars REAL")
    sql("ALTER TABLE workflow_pricing ADD COLUMN IF NOT EXISTS min_credits REAL")
    sql("""
    INSERT INTO providers (kind, name, base_url, active, priority, legacy)
    SELECT 'elevenlabs', 'ElevenLabs', '', 1, 0, 'elevenlabs:main'
    WHERE NOT EXISTS (SELECT 1 FROM providers WHERE kind = 'elevenlabs')
    ON CONFLICT (legacy) WHERE legacy <> '' DO NOTHING""")
    sql("""
    INSERT INTO workflow_pricing (workflow, credits_per_1000_chars, min_credits, enabled, admins_only)
    VALUES ('{}', {}, {}, 1, 0)
    ON CONFLICT (workflow) DO NOTHING""".format(SPEECH, PER_1000, LEAST))
    sql("""
    UPDATE workflow_pricing SET credits_per_1000_chars = {}, min_credits = {}
    WHERE workflow = '{}' AND credits_per_1000_chars IS NULL""".format(PER_1000, LEAST, SPEECH))
    sql("""
    INSERT INTO workflow_pricing (workflow, base_credits, credits_per_second, enabled, admins_only)
    VALUES ('{}', {}, 0, 1, 0)
    ON CONFLICT (workflow) DO NOTHING""".format(SOUND, SOUND_CREDITS))


def downgrade():
    sql("""
    DELETE FROM workflow_pricing WHERE workflow = '{}' AND credits_per_1000_chars = {} AND min_credits = {}
      AND base_credits IS NULL AND credits_per_second IS NULL""".format(SPEECH, PER_1000, LEAST))
    sql("""
    DELETE FROM workflow_pricing WHERE workflow = '{}' AND base_credits = {} AND credits_per_second = 0
      AND admins_only = 0""".format(SOUND, SOUND_CREDITS))
    sql("ALTER TABLE workflow_pricing DROP COLUMN IF EXISTS credits_per_1000_chars")
    sql("ALTER TABLE workflow_pricing DROP COLUMN IF EXISTS min_credits")
    sql("DELETE FROM provider_models WHERE provider_id IN (SELECT id FROM providers WHERE kind = 'elevenlabs')")
    sql("DELETE FROM provider_keys WHERE provider_id IN (SELECT id FROM providers WHERE kind = 'elevenlabs')")
    sql("DELETE FROM providers WHERE kind = 'elevenlabs'")
    _kinds(KINDS_BEFORE)
