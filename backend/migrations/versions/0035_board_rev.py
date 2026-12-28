"""A version number for each saved board (`boards.rev`), so two people on one canvas don't overwrite each other.

The canvas layout (kind "canvas") is saved with the `rev` it started from; the server writes it only when that is still
the kept one, in one conditional statement, and adds 1 (api/workspace.py, save_board). An older copy is answered 409 and
changes nothing; the page merges its own changes onto the newest and saves again (useCanvasLayout.ts, merge.ts). Every
other board kind and writer (placement.py, api/director.py, the agent's index) keeps working as before: rev stays 0 for
them unless they set it.

Revision 0035, after 0034. Made 2026-12-24."""

from scene.schema import sql

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE boards ADD COLUMN rev integer NOT NULL DEFAULT 0 CHECK (rev >= 0)")


def downgrade():
    sql("ALTER TABLE boards DROP COLUMN rev")
