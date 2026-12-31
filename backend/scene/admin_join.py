"""The console's Join for one Studio admin (31 Dec 2026, user's choice): the accounts in org_join_emails (users.role
'admin' too) may join any organization, and any of its projects, as a real member, listed like anyone added: the
organization then shows in their Studio switcher and its projects in their list. Leave takes the rows away again.

Never as Owner (an organization has exactly one), and in a project only while in its organization (anyone else is a
guest there, a viewer at most). Leaving takes only their own rows: as a Studio admin they keep the Owner's rights in
every organization anyway, so nothing of orgs._forget is needed, and their work stays where it is."""

import time

from fastapi import HTTPException

from . import orgs, sharing
from .db import as_everyone

ORG_ROLES = ("manager", "member", "viewer")   # 'member' is shown as Creator
PROJECT_ROLES = sharing.ROLES                 # viewer, creator, manager


def allowed(settings, user):
    """Whether this account may join: a Studio admin whose email is in org_join_emails."""
    emails = {e.strip().lower() for e in str(getattr(settings, "org_join_emails", "") or "").split(",") if e.strip()}
    return bool(user) and user.get("role") == "admin" and str(user.get("email") or "").lower() in emails


def require(settings, user):
    if not allowed(settings, user):
        raise HTTPException(404, "Not found.")


def _org(db, ref):
    with as_everyone():
        org = db.one("SELECT id, ref, name FROM organizations WHERE ref = ? AND deleted IS NULL", (str(ref or ""),))
    if org is None:
        raise HTTPException(404, orgs.NO_SUCH)
    return org


def _project(db, org, project_id):
    with as_everyone():
        found = db.one("SELECT id, name FROM projects WHERE id = ? AND org_id = ? AND parent_id IS NULL AND deleted IS NULL",
                       (project_id, org["id"]))
    if found is None:
        raise HTTPException(404, "No such project in this organization.")
    return found


def state(db, ref, user_id):
    """The admin's place in an organization: their role there (None when not in it) and its projects with theirs."""
    org = _org(db, ref)
    with as_everyone():
        role = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], user_id))
        projects = db.all("SELECT p.id, p.name, m.role FROM projects p LEFT JOIN project_members m ON m.project_id = p.id "
                          "AND m.user_id = ? WHERE p.org_id = ? AND p.parent_id IS NULL AND p.deleted IS NULL "
                          "ORDER BY lower(p.name), p.id", (user_id, org["id"]))
    return {"allowed": True, "role": orgs.effective(role["role"]) if role else None,
            "projects": [{"id": p["id"], "name": p["name"], "role": p["role"]} for p in projects]}


def join(db, ref, user, role):
    """Into the organization with `role`, or to that role when already in it. Returns (org, role it was)."""
    if role not in ORG_ROLES:
        raise HTTPException(400, "Pick Manager, Creator or Viewer.")
    org = _org(db, ref)
    with as_everyone():
        was = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], user["id"]))
        if was and was["role"] == "owner":
            raise HTTPException(409, "You are its Owner already.")
        if was:
            db.run("UPDATE organization_members SET role = ? WHERE org_id = ? AND user_id = ?", (role, org["id"], user["id"]))
        else:
            db.run("INSERT INTO organization_members (org_id, user_id, role, added_by, joined) VALUES (?, ?, ?, ?, ?) "
                   "ON CONFLICT (org_id, user_id) DO UPDATE SET role = EXCLUDED.role",
                   (org["id"], user["id"], role, user["id"], time.time()))
    return org, (orgs.effective(was["role"]) if was else None)


def leave(db, ref, user_id):
    """Out of the organization and every one of its projects (their own rows only). Returns the organization."""
    org = _org(db, ref)
    with as_everyone():
        was = db.one("SELECT role FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], user_id))
        if was is None:
            raise HTTPException(409, "You are not in this organization.")
        if was["role"] == "owner":
            raise HTTPException(409, "You are its Owner: hand it over first, in Studio.")
        db.run("DELETE FROM project_members WHERE user_id = ? AND project_id IN (SELECT id FROM projects WHERE org_id = ?)",
               (user_id, org["id"]))
        db.run("DELETE FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], user_id))
    return org


def join_project(db, ref, project_id, user, role):
    """Into one of the organization's projects with `role` (only while in the organization). Returns (org, project)."""
    if role not in PROJECT_ROLES:
        raise HTTPException(400, "Pick Manager, Creator or Viewer.")
    org = _org(db, ref)
    project = _project(db, org, project_id)
    with as_everyone():
        if db.one("SELECT 1 FROM organization_members WHERE org_id = ? AND user_id = ?", (org["id"], user["id"])) is None:
            raise HTTPException(409, "Join the organization first.")
        db.run("INSERT INTO project_members (project_id, user_id, role, added_by, created) VALUES (?, ?, ?, ?, ?) "
               "ON CONFLICT (project_id, user_id) DO UPDATE SET role = EXCLUDED.role",
               (project["id"], user["id"], role, user["id"], time.time()))
    return org, project


def leave_project(db, ref, project_id, user_id):
    org = _org(db, ref)
    project = _project(db, org, project_id)
    with as_everyone():
        db.run("DELETE FROM project_members WHERE project_id = ? AND user_id = ?", (project["id"], user_id))
    return org, project
