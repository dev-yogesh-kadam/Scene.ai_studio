"""Ideogram 4.6 takes Ideogram 4's place on the ComfyUI provider (backend/comfy_workflows/image/).

- `image/@image_ideogram_4_6_text_to_image` (Ideogram 4.6) is offered to admins only: its model (Ideogram 4.6 dev) is
  gated, and stays with admins until its license is confirmed for commercial use. The console's Workflows section
  offers it to everyone later (versions.set_audience).
- `image/@image_ideogram4_t2i_int8` (Ideogram 4) is offered to nobody. Its graph, presets and model files are kept.

Both rows keep any price an admin set; only who is offered the model changes. The downgrade puts back what was there:
no row for Ideogram 4.6 unless it had a price, Ideogram 4 offered again.

Revision 0027, after 0026. Made 2026-12-23."""

from scene.schema import sql

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

NEW = "image/@image_ideogram_4_6_text_to_image"
OLD = "image/@image_ideogram4_t2i_int8"


def upgrade():
    sql("""
    INSERT INTO workflow_pricing (workflow, enabled, admins_only) VALUES ('{}', 1, 1)
    ON CONFLICT (workflow) DO UPDATE SET enabled = 1, admins_only = 1""".format(NEW))
    sql("""
    INSERT INTO workflow_pricing (workflow, enabled, admins_only) VALUES ('{}', 0, 0)
    ON CONFLICT (workflow) DO UPDATE SET enabled = 0""".format(OLD))


def downgrade():
    sql("""
    DELETE FROM workflow_pricing WHERE workflow = '{}' AND base_credits IS NULL AND credits_per_second IS NULL
      AND factors IS NULL""".format(NEW))
    sql("UPDATE workflow_pricing SET admins_only = 0 WHERE workflow = '{}'".format(NEW))
    sql("UPDATE workflow_pricing SET enabled = 1 WHERE workflow = '{}'".format(OLD))
