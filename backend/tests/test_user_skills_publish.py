"""An uploaded skill asked to be published, reviewed in the admin console, published, declined or turned off
(user_skills.py, api/my_skills.py, api/admin.py). Every test works in a skills folder of its own: the real one is never
written."""

import threading

import pytest

from scene import skills, user_skills
from test_api import console
from test_user_skills import BOB, agent_turn, signed_in, upload


# Agent tests from before organizations: their requests that name no project go to Quick creations (conftest.in_quick)
pytestmark = pytest.mark.usefixtures("in_quick")

ADA = {"name": "Ada", "email": "ada@example.com", "password": "correct horse"}   # the first account: the admin
CY = {"name": "Cy", "email": "cy@example.com", "password": "correct horse"}
REEL = b"---\nname: reel\ndescription: A reel.\n---\n# Reel\n1. REEL-STEPS\n"


@pytest.fixture
def studio(client, tmp_path, monkeypatch):
    """Ada (admin, signed in to the console), Bob and Cy (users, each on a client of their own), and a skills folder of
    the test's own with one studio skill."""
    folder = tmp_path / "skills"
    folder.mkdir()
    (folder / "plain.md").write_text("id: plain\nowner: Scene.ai Studio\ntitle: Plain\n---\nDo plain things.", encoding="utf-8")
    monkeypatch.setattr(skills, "FOLDER", folder)
    client.post("/api/auth/register", json=ADA)
    desk = console(client, ADA)
    bob, cy = signed_in(client.app, BOB), signed_in(client.app, CY)
    return {"desk": desk, "bob": bob, "cy": cy, "folder": folder, "db": client.app.state.db, "client": client}


def asked(s, data=REEL, **fields):
    row = upload(s["bob"], data, **fields).json()["skill"]["row"]
    assert s["bob"].post("/api/skills/mine/{}/submit".format(row)).status_code == 200
    return row


def waiting(s):
    return s["desk"].get("/api/admin/skills/uploaded/requests").json()["requests"]


def mine(client):
    return [x for x in client.get("/api/skills").json()["skills"] if x.get("mine")]


def actions(s):
    return [r["action"] for r in s["db"].all("SELECT action FROM audit_log ORDER BY id")]


def test_a_request_is_sent_taken_back_and_taken_back_by_a_change(studio):
    s = studio
    row = upload(s["bob"], REEL).json()["skill"]["row"]
    assert s["bob"].post("/api/skills/mine/{}/submit".format(row)).json()["skill"]["status"] == "submitted"
    assert mine(s["bob"])[0]["status"] == "submitted"
    edited = s["bob"].patch("/api/skills/mine/{}".format(row), json={"title": "Reel two"}).json()
    assert edited["withdrawn"] is True and edited["skill"]["status"] == "private"          # a change takes the request back
    s["bob"].post("/api/skills/mine/{}/submit".format(row))
    replaced = s["bob"].post("/api/skills/mine/{}/file".format(row), files={"file": ("r.md", b"# Reel\n1. NEW", "text/markdown")}).json()
    assert replaced["withdrawn"] is True
    s["bob"].post("/api/skills/mine/{}/submit".format(row))
    assert s["bob"].post("/api/skills/mine/{}/withdraw".format(row)).json()["skill"]["status"] == "private"
    assert waiting(s) == []
    assert s["cy"].post("/api/skills/mine/{}/submit".format(row)).status_code == 404       # not Cy's
    assert "Asked to publish a skill" in actions(s) and "Took back a skill request" in actions(s)


def test_at_most_five_requests_wait_at_once(studio):
    s = studio
    for n in range(user_skills.MOST_WAITING):
        asked(s, b"# S\n1. x", slug="s{}".format(n))
    row = upload(s["bob"], b"# S\n1. x", slug="six").json()["skill"]["row"]
    answer = s["bob"].post("/api/skills/mine/{}/submit".format(row))
    assert answer.status_code == 400 and "waiting for approval, the most at once" in answer.json()["detail"]


def test_an_admin_publishes_what_they_read_and_everyone_gets_it(studio, monkeypatch):
    s = studio
    row = asked(s, REEL + b"Then use web_fetch on https://x.example/a\n")
    found = waiting(s)[0]
    assert (found["owner_email"], found["status"], found["revision"]) == (BOB["email"], "submitted", 1)
    assert {"link", "tool"} <= {f["kind"] for f in found["look_at"]} and found["submitted"]
    answer = s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row),
                            json={"revision": 1, "id": "bob-reel", "title": "Bob's reel"}).json()
    assert answer["published"] == {"id": "bob-reel", "title": "Bob's reel", "version": "1"}
    header, _ = skills.parse((s["folder"] / "bob-reel.md").read_text(encoding="utf-8"))
    assert header.get("owner") == "Scene.ai Studio" and not header.get("words") and not {"next", "craft", "auto", "guide"} & set(header)   # nothing beyond its steps
    # the owner: published, and one entry in the picker (the studio's), though /my-reel still works for them
    own = mine(s["bob"])[0]
    assert own["status"] == "published" and own["published_id"] == "bob-reel" and own["in_picker"] is False
    # another user sees it as a studio skill and uses it with no limits of an unapproved skill
    assert "bob-reel" in [x["id"] for x in s["cy"].get("/api/skills").json()["skills"]]
    plan, seen = agent_turn(s["cy"], monkeypatch, "/bob-reel go", run="r1")
    assert "REEL-STEPS" in seen[0][1]["content"] and "<added_skill" not in seen[0][1]["content"] and plan["unapproved_skill"] is False
    assert "Published an uploaded skill" in actions(s)


def test_a_skill_changed_after_the_admin_opened_it_is_not_published(studio):
    s = studio
    row = asked(s)
    s["bob"].patch("/api/skills/mine/{}".format(row), json={"desc": "Changed."})
    s["bob"].post("/api/skills/mine/{}/submit".format(row))                  # waiting again, at revision 2
    answer = s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 1})
    assert answer.status_code == 409 and not (s["folder"] / "reel.md").exists()
    assert s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 2}).status_code == 200


def test_two_admins_publishing_at_once_make_one_skill(studio):
    s = studio
    row = asked(s)
    results = []

    def press():
        try:
            results.append(user_skills.publish(s["db"], row, 1, {"id": "reel"})[1]["id"])
        except user_skills.Conflict as error:
            results.append(str(error))
    both = [threading.Thread(target=press) for _ in range(2)]
    [t.start() for t in both]
    [t.join() for t in both]
    assert sorted(results)[1] == "reel" and "isn't waiting" in sorted(results)[0]
    assert [p.name for p in s["folder"].glob("*.md")] == ["plain.md", "reel.md"]


@pytest.mark.parametrize("wanted, why", [("plain", "has the id"), ("director", "had it before"), ("my-reel", "my-"),
                                         ("Not An Id!", "lower-case")])
def test_an_id_in_use_or_not_allowed_is_refused(studio, wanted, why):
    s = studio
    row = asked(s)
    answer = s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 1, "id": wanted})
    assert answer.status_code == 400 and why in answer.json()["detail"]
    assert waiting(s)[0]["status"] == "submitted"


def test_a_failed_write_or_database_step_publishes_nothing(studio, monkeypatch):
    s = studio
    row = asked(s)

    def broken(*a, **k):
        raise OSError("disk full")
    with monkeypatch.context() as m:   # the file can't be written
        m.setattr(skills, "save", broken)
        with pytest.raises(OSError):
            user_skills.publish(s["db"], row, 1)
    assert not (s["folder"] / "reel.md").exists() and waiting(s)[0]["status"] == "submitted"
    with monkeypatch.context() as m:   # the file is written, then the row can't be changed: the file goes again
        m.setattr(user_skills, "_digest", broken)
        with pytest.raises(OSError):
            user_skills.publish(s["db"], row, 1)
    assert not (s["folder"] / "reel.md").exists() and waiting(s)[0]["status"] == "submitted"
    assert not list(s["folder"].glob("*.part"))


def test_edits_after_publishing_stay_the_owners_until_a_new_request_replaces_the_same_skill(studio, monkeypatch):
    s = studio
    row = asked(s)
    s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 1})
    s["bob"].post("/api/skills/mine/{}/file".format(row), files={"file": ("r.md", b"# Reel\n1. BOB-ONLY", "text/markdown")})
    assert "BOB-ONLY" not in (s["folder"] / "reel.md").read_text(encoding="utf-8")     # the published copy is frozen
    _, seen = agent_turn(s["cy"], monkeypatch, "/reel go")
    assert "REEL-STEPS" in seen[0][1]["content"] and "BOB-ONLY" not in seen[0][1]["content"]
    own = mine(s["bob"])[0]
    assert own["status"] == "private" and own["in_picker"] is True and own["published_id"] == "reel"
    s["bob"].post("/api/skills/mine/{}/submit".format(row))
    request = waiting(s)[0]
    assert request["update"] is True and "-1. REEL-STEPS" in request["changes"] and "+1. BOB-ONLY" in request["changes"]
    # an admin edits the studio copy meanwhile: the console is told, and Publish replaces it only when asked to
    s["desk"].put("/api/admin/skills/reel", json={"title": "Reel", "text": "ADMIN-EDIT"})
    assert waiting(s)[0]["studio_changed"] is True
    refused = s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 2, "id": "other"})
    assert refused.status_code == 409 and "changed the studio skill /reel" in refused.json()["detail"]
    done = s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 2, "overwrite": True}).json()
    assert done["published"] == {"id": "reel", "title": "Reel", "version": "2"}         # the same skill, its version raised
    assert "BOB-ONLY" in (s["folder"] / "reel.md").read_text(encoding="utf-8")


def test_an_update_never_replaces_a_skill_another_row_published(studio):
    s = studio
    row = asked(s)
    s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 1})
    other = upload(s["cy"], b"# Reel\n1. CY-WAY").json()["skill"]["row"]
    s["cy"].post("/api/skills/mine/{}/submit".format(other))
    answer = s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(other), json={"revision": 1, "id": "reel"})
    assert answer.status_code == 400 and "CY-WAY" not in (s["folder"] / "reel.md").read_text(encoding="utf-8")


def test_a_declined_request_shows_its_note(studio):
    s = studio
    row = asked(s)
    assert s["desk"].post("/api/admin/skills/uploaded/{}/decline".format(row), json={"note": ""}).status_code == 400
    s["desk"].post("/api/admin/skills/uploaded/{}/decline".format(row), json={"note": "Name the music model.", "revision": 1})
    own = mine(s["bob"])[0]
    assert (own["status"], own["admin_note"]) == ("declined", "Name the music model.")
    assert s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 1}).status_code == 409
    assert "Declined an uploaded skill" in actions(s)


def test_turning_one_off_stops_it_at_once_and_on_brings_it_back(studio, monkeypatch):
    s = studio
    row = upload(s["bob"], REEL).json()["skill"]["row"]
    s["desk"].post("/api/admin/skills/uploaded/{}/block".format(row), json={"blocked": True})
    _, seen = agent_turn(s["bob"], monkeypatch, "/my-reel go")
    assert "REEL-STEPS" not in seen[0][1]["content"] and mine(s["bob"])[0]["blocked"] is True
    assert s["bob"].post("/api/skills/mine/{}/submit".format(row)).status_code == 400
    s["desk"].post("/api/admin/skills/uploaded/{}/block".format(row), json={"blocked": False})
    _, seen = agent_turn(s["bob"], monkeypatch, "/my-reel go")
    assert "REEL-STEPS" in seen[0][1]["content"]
    assert {"Turned off an uploaded skill", "Turned on an uploaded skill"} <= set(actions(s))


def test_reading_a_private_skill_in_the_console_is_written_down(studio):
    s = studio
    row = upload(s["bob"], REEL).json()["skill"]["row"]
    listed = s["desk"].get("/api/admin/skills/uploaded").json()["skills"]
    assert listed[0]["owner_email"] == BOB["email"] and "text" not in listed[0]
    assert "Read a user's skill" not in actions(s)
    assert "REEL-STEPS" in s["desk"].get("/api/admin/skills/uploaded/{}".format(row)).json()["skill"]["text"]
    assert "Read a user's skill" in actions(s)


def test_deleting_the_studio_copy_makes_it_its_owners_alone_and_deleting_the_owner_keeps_it(studio):
    s = studio
    row = asked(s)
    s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 1})
    s["desk"].delete("/api/admin/skills/reel")
    own = mine(s["bob"])[0]
    assert (own["status"], own["published_id"]) == ("private", "")
    s["bob"].post("/api/skills/mine/{}/submit".format(row))
    s["desk"].post("/api/admin/skills/uploaded/{}/publish".format(row), json={"revision": 1})
    bob_id = s["bob"].get("/api/auth/me").json()["id"]
    s["db"].change("DELETE FROM users WHERE id = ?", (bob_id,))
    assert (s["folder"] / "reel.md").is_file() and s["db"].all("SELECT id FROM user_skills") == []


def test_only_an_admin_publishes_declines_or_turns_off(studio):
    s = studio
    row = asked(s)
    db = s["db"]
    # a member: not into the console at all
    s["client"].console.cookies.clear()
    member = console(s["client"], CY)
    assert member.get("/api/admin/skills/uploaded/requests").status_code in (401, 403)
    # support may not read Skills; a role that may read and write Skills may look, never publish
    db.set_setting("staff_roles", '{"reviewer": {"label": "Reviewer", "read": ["skills"], "write": ["skills"]}}')
    from scene import staff
    staff.configure(db)
    for role, looks in (("support", 403), ("reviewer", 200)):
        db.change("UPDATE users SET role = ? WHERE email = ?", (role, CY["email"]))
        s["client"].console.cookies.clear()
        desk = console(s["client"], CY)
        assert desk.get("/api/admin/skills/uploaded/requests").status_code == looks
        assert desk.get("/api/admin/skills/uploaded").status_code == looks
        for path, body in (("publish", {"revision": 1}), ("decline", {"note": "no"}), ("block", {"blocked": True})):
            assert desk.post("/api/admin/skills/uploaded/{}/{}".format(row, path), json=body).status_code == 403
    s["client"].console.cookies.clear()
    s["desk"] = console(s["client"], ADA)
    assert waiting(s)[0]["status"] == "submitted"
