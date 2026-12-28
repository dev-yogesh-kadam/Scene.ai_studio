"""3D models in the library (Task 21 Part 6): `generations.kind` may also be 'model', a binary glTF (.glb) the user brought
in for the 3D motion items (glb.py checks every one when it comes in and again before a render uses it).

Only the check constraint changes: 0008's generations_kind_known gets 'model'. Nothing is moved and no row changes.
Downgrade: rows of kind 'model' would break the old check, so it refuses while any is there (remove them first in the
library), then puts 0008's check back. Revision 0045, after 0044. Made 27 December 2026."""

from scene.schema import sql

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE generations DROP CONSTRAINT generations_kind_known")
    sql("ALTER TABLE generations ADD CONSTRAINT generations_kind_known CHECK (kind IN ('image', 'video', 'audio', 'text', 'model'))")


def downgrade():
    sql("DO $$ BEGIN IF EXISTS (SELECT 1 FROM generations WHERE kind = 'model') THEN "
        "RAISE EXCEPTION '3D models are in the library: remove them before going back past 0045'; END IF; END $$")
    sql("ALTER TABLE generations DROP CONSTRAINT generations_kind_known")
    sql("ALTER TABLE generations ADD CONSTRAINT generations_kind_known CHECK (kind IN ('image', 'video', 'audio', 'text'))")
