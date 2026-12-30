"""Helpers for tests written before organizations (migration 0039): put people in an organization straight in the
database, find the signed-in person's own, or make an older project (no organization) as one made before."""

import time

from scene import refs
from scene.db import as_everyone


def user_id(client, email):
    with as_everyone():
        return client.app.state.db.one("SELECT id FROM users WHERE email = ?", (email.lower(),))["id"]


def my_org(client):
    """The signed-in person's first organization ({"ref", "name", "role", ...})."""
    return client.get("/api/orgs").json()["orgs"][0]


def org_id(client, ref):
    with as_everyone():
        return client.app.state.db.one("SELECT id FROM organizations WHERE ref = ?", (ref,))["id"]


def put_in_org(client, ref, *people, role="member"):
    """Put these people ({"email"} each, or emails) in the organization with `role`, straight in the database."""
    db = client.app.state.db
    org = org_id(client, ref)
    for person in people:
        email = person["email"] if isinstance(person, dict) else person
        with as_everyone():
            db.run("INSERT INTO organization_members (org_id, user_id, role, joined) VALUES (?, ?, ?, ?) "
                   "ON CONFLICT (org_id, user_id) DO UPDATE SET role = EXCLUDED.role", (org, user_id(client, email), role, time.time()))


def older_project(client, owner_email, name="Old film"):
    """A project made before organizations (org_id empty), owned by this person. Returns its id."""
    db = client.app.state.db
    with as_everyone():
        return db.run("INSERT INTO projects (user_id, name, created, canvas_name, ref) VALUES (?, ?, ?, 'Module 1', ?)",
                      (user_id(client, owner_email), name, time.time(), refs.new(refs.PROJECT)))


def quick_id(client):
    """The signed-in person's Quick creations project in the one organization they own (made on first use)."""
    from conftest import quick_of
    return quick_of(client)


def into_quick(client, *item_ids):
    """File these items (made for the test straight in the table, with no project) in the signed-in person's Quick
    creations, where the module's agent works since 0039 (it works only in a project). Returns the first id."""
    project = quick_id(client)
    with as_everyone():
        for item_id in item_ids:
            client.app.state.db.run("UPDATE generations SET project_id = ? WHERE id = ?", (project, item_id))
    return item_ids[0] if item_ids else None


def org_balance(client, ref=None):
    """The balance of an organization (by default the signed-in person's own one): since Task 5 credits are an
    organization's, never a person's (the tests' /api/auth/me "credits" of before)."""
    ref = ref or next((o["ref"] for o in client.get("/api/orgs").json()["orgs"] if o["role"] == "owner"), None)
    if ref is None:   # in no organization of their own: their own old credits (which nothing spends any more)
        return client.get("/api/auth/me").json()["credits"]
    return client.get("/api/orgs/{}/credits".format(ref)).json()["balance"]


def set_credits(db, amount, user_id=None):
    """Set the balance of every organization (or of those `user_id` is in), as the tests set a person's credits before
    Task 5 (credits belong to organizations now)."""
    with as_everyone():
        if user_id is None:
            db.run("UPDATE organizations SET credits = ?", (amount,))
        else:
            db.run("UPDATE organizations SET credits = ? WHERE id IN (SELECT org_id FROM organization_members WHERE user_id = ?)",
                   (amount, user_id))


def add_guest(client, project_id, person, role="viewer"):
    """Put someone in a project's people list straight in the database, as people from outside its organization were
    added before Task 33 (part 4): since then sharing.add adds only people in the organization, and those added before
    keep their place (a guest, a viewer at most)."""
    email = person["email"] if isinstance(person, dict) else person
    with as_everyone():
        client.app.state.db.run("INSERT INTO project_members (project_id, user_id, role, created) VALUES (?, ?, ?, ?) "
                                "ON CONFLICT (project_id, user_id) DO UPDATE SET role = EXCLUDED.role",
                                (project_id, user_id(client, email), role, time.time()))


def delete_for_good(client, project_id):
    """Delete a project or module as before Task 55: deleting moves it to Recently deleted (trash.py), and Delete now
    there removes it for good, which is what these older tests check. Returns Delete now's answer ({"items_deleted"})."""
    assert client.delete("/api/projects/{}".format(project_id)).status_code == 200
    return client.delete("/api/trash/projects/{}".format(project_id))
