"""Credit plans on the Plan and credits page (Task 15, 12-plan-and-credits-page.md section 3): two optional fields on
`credit_packages`.

- `description`: one short line for the plan's card, at most 120 characters ('' for none).
- `popular`: the plan marked "Popular" (1) or not (0). One plan at most: a unique index on the marked rows. The console
  moves the mark (api/admin.py), the index refuses a second.

Nothing about a balance changes. Downgrade: the index and both columns go. Revision 0044, after 0043. Made 26 December
2026."""

from scene.schema import sql

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE credit_packages ADD COLUMN description TEXT NOT NULL DEFAULT '' "
        "CONSTRAINT credit_packages_description_short CHECK (char_length(description) <= 120)")
    sql("ALTER TABLE credit_packages ADD COLUMN popular INTEGER NOT NULL DEFAULT 0 "
        "CONSTRAINT credit_packages_popular_flag CHECK (popular IN (0, 1))")
    sql("CREATE UNIQUE INDEX credit_packages_one_popular ON credit_packages (popular) WHERE popular = 1")


def downgrade():
    sql("DROP INDEX credit_packages_one_popular")
    sql("ALTER TABLE credit_packages DROP COLUMN popular")
    sql("ALTER TABLE credit_packages DROP COLUMN description")
