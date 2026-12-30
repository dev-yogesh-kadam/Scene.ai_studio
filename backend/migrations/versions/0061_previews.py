"""Small preview videos (Task 48, Release B: 45-library-and-previews.md): what is known of a video's preview, the small
copy the canvas plays on hover and pin (previews.py; GET /api/library/{id}/preview).

- `generations.preview_bytes`: NULL while none was made or looked at; 0 when it gets none (the original is already
  that small, or it can't be read); otherwise the preview file's size. The page is told `has_preview` (> 0).
- `generations.preview_seconds`: how long making it took (the console's System storage adds them up).

Both are only facts about a file kept beside the poster (.posters/<name>.preview.mp4): the downgrade drops them, and
the preview files stay until their video goes (or can be deleted by hand: they are made again when asked).
Revision 0061, after 0060 (board versions). Made 30 December 2026."""

from scene.schema import sql

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE generations ADD COLUMN preview_bytes bigint CHECK (preview_bytes >= 0)")
    sql("ALTER TABLE generations ADD COLUMN preview_seconds real CHECK (preview_seconds >= 0)")


def downgrade():
    sql("ALTER TABLE generations DROP COLUMN preview_seconds")
    sql("ALTER TABLE generations DROP COLUMN preview_bytes")
