"""ComfyUI comes back as a provider (kind 'comfyui', providers/comfyui.py): the workflows saved in a ComfyUI server
(backend/comfy_workflows/, from scripts/comfy_import.mjs) are its models, each offered while the server can run it.

- `providers.kind` may be 'comfyui' again (0022 left only Claude's kinds).
- One such provider is added, "ComfyUI" (legacy 'comfyui:main'), at SCENE_COMFYUI_URL when it is set, else
  http://192.168.1.38:8188 (Zoro on the LAN); the console can change its address.
- It gets one key with no secret ("No key", one job at a time): the router counts its jobs by key. Its models are read
  from it when the studio starts (router.refresh), like any key's.

The downgrade deletes it (its key and models go with it) and takes the kind away again.

Revision 0023, after 0022. Made 2026-12-19."""

import os
import re

from scene.schema import sql

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

KINDS = "('claude_local', 'anthropic', 'comfyui')"
KINDS_BEFORE = "('claude_local', 'anthropic')"
DEFAULT_URL = "http://192.168.1.38:8188"


def _kinds(kinds):
    sql("ALTER TABLE providers DROP CONSTRAINT IF EXISTS providers_kind_known")
    sql("ALTER TABLE providers ADD CONSTRAINT providers_kind_known CHECK (kind IN {})".format(kinds))


def _address():
    """SCENE_COMFYUI_URL as an address (no quotes or spaces: the SQL here takes no placeholders), else the default."""
    said = "".join(str(os.environ.get("SCENE_COMFYUI_URL") or "").split()).rstrip("/")
    if said and "://" not in said:
        said = "http://" + said
    return said if re.fullmatch(r"https?://[\w.\-\[\]:]+(/[\w.\-/]*)?", said or "") else DEFAULT_URL


def upgrade():
    _kinds(KINDS)
    sql("""
    INSERT INTO providers (kind, name, base_url, active, priority, legacy)
    VALUES ('comfyui', 'ComfyUI', '{}', 1, 0, 'comfyui:main')
    ON CONFLICT (legacy) WHERE legacy <> '' DO NOTHING""".format(_address()))
    sql("""
    INSERT INTO provider_keys (provider_id, label, secret, last4, active, priority, max_concurrent, status)
    SELECT p.id, 'No key', '', '', 1, 0, 1, 'unknown' FROM providers p
    WHERE p.legacy = 'comfyui:main' AND NOT EXISTS (SELECT 1 FROM provider_keys k WHERE k.provider_id = p.id)""")


def downgrade():
    sql("DELETE FROM provider_models WHERE provider_id IN (SELECT id FROM providers WHERE kind = 'comfyui')")
    sql("DELETE FROM provider_keys WHERE provider_id IN (SELECT id FROM providers WHERE kind = 'comfyui')")
    sql("DELETE FROM providers WHERE kind = 'comfyui'")
    _kinds(KINDS_BEFORE)
