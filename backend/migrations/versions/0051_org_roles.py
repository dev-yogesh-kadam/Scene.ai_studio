"""Roles in an organization (Task 32, 29-organization-roles.md): `organization_members.role` and `invites.org_role` may
also be 'manager' and 'viewer'. Today's 'member' stays the stored name of a Creator; 'admin' stays allowed so no old row
breaks (orgs.py reads it as a Manager).

Only the two check constraints change (0039 made them inline, so Postgres named them `organization_members_role_check`
and `invites_org_role_check`). No row changes. Downgrade: rows with a new role would break the old checks, so it refuses
while any Manager or Viewer (or an open invite as one) is there, and says so, then puts 0039's checks back.

Revision 0051, after Task 33A's 0050 (organizations.started, bug offers). Made 28 December 2026."""

from scene.schema import sql

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade():
    sql("ALTER TABLE organization_members DROP CONSTRAINT organization_members_role_check")
    sql("ALTER TABLE organization_members ADD CONSTRAINT organization_members_role_check "
        "CHECK (role IN ('owner', 'admin', 'manager', 'member', 'viewer'))")
    sql("ALTER TABLE invites DROP CONSTRAINT invites_org_role_check")
    sql("ALTER TABLE invites ADD CONSTRAINT invites_org_role_check CHECK (org_role IN ('admin', 'manager', 'member', 'viewer'))")


def downgrade():
    sql("DO $$ BEGIN IF EXISTS (SELECT 1 FROM organization_members WHERE role IN ('manager', 'viewer')) "
        "OR EXISTS (SELECT 1 FROM invites WHERE org_role IN ('manager', 'viewer')) THEN "
        "RAISE EXCEPTION 'Organizations have Managers or Viewers (or invites as one): change their roles before going back "
        "past 0051'; END IF; END $$")
    sql("ALTER TABLE organization_members DROP CONSTRAINT organization_members_role_check")
    sql("ALTER TABLE organization_members ADD CONSTRAINT organization_members_role_check CHECK (role IN ('owner', 'admin', 'member'))")
    sql("ALTER TABLE invites DROP CONSTRAINT invites_org_role_check")
    sql("ALTER TABLE invites ADD CONSTRAINT invites_org_role_check CHECK (org_role IN ('admin', 'member'))")
