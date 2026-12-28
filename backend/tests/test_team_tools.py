"""The console's roles an admin makes for the team (staff.py)."""

import json

from test_api import console, register

BOB = {"name": "Bob", "email": "bob@example.com", "password": "correct horse 2"}


def test_an_admin_makes_a_role_and_gives_it_to_someone(client):
    register(client)   # the first account is the admin
    bob = register(client, **BOB)
    desk = console(client)
    roles = {r["id"]: r for r in desk.get("/api/admin/roles").json()["roles"]}
    assert {"admin", "support", "finance", "moderator"} <= set(roles) and roles["admin"]["fixed"]
    made = desk.put("/api/admin/roles/new", json={"label": "QA testers", "about": "Tries the workflows",
                                                   "read": ["overview", "workflows", "roles", "settings"], "write": ["workflows", "users"]}).json()
    qa = next(r for r in made["roles"] if r["id"] == made["id"])
    assert made["id"] == "qa_testers" and qa["read"] == ["overview", "workflows"] and qa["write"] == ["workflows"]   # never Roles or Settings
    assert desk.put("/api/admin/users/{}".format(bob["id"]), json={"role": "qa_testers"}).status_code == 200
    assert desk.delete("/api/admin/roles/qa_testers").status_code == 400                                  # Bob has it

    bobs = console(client, BOB)
    me = bobs.get("/api/console/me").json()
    assert me["role_label"] == "QA testers" and me["sections"] == ["overview", "workflows"]
    assert bobs.get("/api/admin/workflows").status_code == 200
    assert bobs.get("/api/admin/users").status_code == 403
    assert bobs.get("/api/admin/roles").status_code == 403
    assert bobs.put("/api/admin/roles/qa_testers", json={"label": "QA", "read": ["users"]}).status_code == 403

    desk = console(client)
    desk.put("/api/admin/roles/support", json={"label": "Helpers", "read": ["overview", "users"], "write": []})
    assert next(r for r in desk.get("/api/admin/roles").json()["roles"] if r["id"] == "support")["label"] == "Helpers"
    desk.put("/api/admin/users/{}".format(bob["id"]), json={"role": "user"})
    assert desk.delete("/api/admin/roles/qa_testers").status_code == 200
    assert "qa_testers" not in [r["id"] for r in desk.get("/api/admin/roles").json()["roles"]]
