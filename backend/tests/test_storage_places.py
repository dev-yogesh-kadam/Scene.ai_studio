"""Task 55B: the console's System > Storage by organization and by project (generations.size), their totals equal to
the sum of the items, items without a size counted, and the size of Recently deleted with what goes within 7 days."""

import time

from scene.db import as_everyone
from test_api import console, register
from test_trash import BOB, DAY, as_, made, team


def test_storage_by_organization_and_project_adds_up_to_the_items(client):
    ada, film, ep = team(client)
    db = client.app.state.db
    a, b = made(client, ada, film, "a", data=b"x" * 100), made(client, ada, ep, "b", data=b"x" * 250)
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    c = made(client, ada, other, "c", data=b"x" * 40)
    loose = made(client, ada, None, "loose", data=b"x" * 7)   # in no project: "No organization", "No project"
    with as_everyone():
        db.run("UPDATE generations SET size = NULL WHERE id = ?", (loose,))   # an item without a size
    as_(client, BOB)   # Bob's work in Ada's project counts in its organization and project
    made(client, client.get("/api/auth/me").json()["id"], film, "bobs", data=b"x" * 3)
    as_(client, {"email": "ada@example.com", "password": "correct horse"})
    found = console(client).get("/api/admin/storage").json()
    with as_everyone():
        sizes = {r["id"]: r["size"] for r in db.all("SELECT id, size FROM generations")}
    total = sum(s or 0 for s in sizes.values())
    assert found["total"] == {"items": len(sizes), "bytes": total, "unsized": 1}
    assert sum(o["bytes"] for o in found["by_org"]) == total and sum(o["items"] for o in found["by_org"]) == len(sizes)
    assert sum(p["bytes"] for p in found["by_project"]) == total and sum(p["items"] for p in found["by_project"]) == len(sizes)
    projects = {p["name"]: p for p in found["by_project"]}
    assert projects["Film"]["bytes"] == sizes[a] + sizes[b] + 3 and projects["Film"]["items"] == 3   # its module and Bob's
    assert projects["Other"]["bytes"] == sizes[c] and projects["No project"]["unsized"] == 1
    orgs = {o["name"]: o for o in found["by_org"]}
    assert orgs["No organization"]["items"] == 1 and orgs["No organization"]["unsized"] == 1
    assert [o for o in found["by_org"] if o["ref"]][0]["bytes"] == total   # every other item is in Ada's organization
    assert found["bin"]["items"] == 0 and found["bin"]["bytes"] == 0


def test_the_bins_size_and_what_goes_within_seven_days(client):
    ada, film, ep = team(client)
    db = client.app.state.db
    old, young = made(client, ada, ep, "old", data=b"x" * 500), made(client, ada, ep, "young", data=b"x" * 30)
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    made(client, ada, other, "in_other", data=b"x" * 11)
    for item in (old, young):
        assert client.delete("/api/library/{}".format(item)).status_code == 200
    assert client.delete("/api/projects/{}".format(other)).status_code == 200
    with as_everyone():
        db.run("UPDATE deleted_items SET deleted = ? WHERE id = ?", (time.time() - 25 * DAY, old))   # goes in 5 days
        db.run("UPDATE projects SET deleted = ? WHERE id = ?", (time.time() - 26 * DAY, other))     # goes in 4 days
    found = console(client).get("/api/admin/storage").json()
    assert found["bin"]["items"] == 3 and found["bin"]["deleted_items"] == 2 and found["bin"]["in_deleted_projects"] == 1
    assert found["bin"]["bytes"] == 500 + 30 + 11 and found["bin"]["days"] == 30
    assert found["bin"]["soon_items"] == 2 and found["bin"]["soon_bytes"] == 500 + 11
    deleted = {p["name"]: p["deleted"] for p in found["by_project"]}
    assert deleted == {"Other": True}   # Film's two items are in the bin, not in generations
    assert client.get("/api/admin/storage").status_code in (401, 404)   # the console only, never the studio's address
