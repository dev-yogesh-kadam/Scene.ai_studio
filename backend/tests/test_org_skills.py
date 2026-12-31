"""Organization skills (Task 37D, org_skills.py, api/org_skills.py, migration 0054): each role allowed and refused,
straight to the server; never across organizations; withdraw; an edit after approval waits for approval again while
the approved copy goes on; the Studio text protections; the agent gets the approved copy, framed. The model is faked."""

import psycopg
import pytest

from orgs_help import put_in_org, user_id
from scene import internals, org_skills, schema, skills, user_skills
from scene.db import as_everyone
from test_api import ADMIN, register
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import as_
from test_user_skills import agent_turn, everything

OWEN = {"name": "Owen", "email": "owen@example.com", "password": "correct horse 11"}     # the Owner of North
MAX = {"name": "Max", "email": "max@example.com", "password": "correct horse 12"}        # a Manager
CY = {"name": "Cy", "email": "cy@example.com", "password": "correct horse 13"}           # a Creator: the sharer
CLEO = {"name": "Cleo", "email": "cleo@example.com", "password": "correct horse 14"}     # another Creator
VI = {"name": "Vi", "email": "vi@example.com", "password": "correct horse 15"}           # a Viewer
GUS = {"name": "Gus", "email": "gus@example.com", "password": "correct horse 16"}        # the Owner of South (and nothing in North)

REEL = b"---\nname: team-reel\ndescription: Our team's reel.\n---\n# Team reel\n1. Plan three shots. TEAM-STEPS-V1\n"
MARK = "SAI-TS-9ZZZ"
# the test folder's Studio skill text: long enough that a copy of it is a passage (skills.OVERLAP_CHARS)
LONG = ("Light every shot from the left with a warm key and a cool rim so the faces always read clearly. Keep the camera "
        "at eye level for dialogue and move it only when a character moves, so the cut never jumps across the line.\n")


@pytest.fixture
def world(client, tmp_path, monkeypatch):
    """Ada is the Studio admin (the first account) and in no organization. North: Owen its Owner, Max a Manager, Cy and
    Cleo Creators, Vi a Viewer; a project of Cy's and one of Cleo's. South: Gus's, with a project. The studio's skills
    from a folder of the test's own, one of them with a mark."""
    (tmp_path / "skills").mkdir()
    (tmp_path / "skills" / "plain.md").write_text(
        "id: plain\nowner: Scene.ai Studio\ntitle: Plain\nmark: {}\n---\n# Plain\nScene.ai Studio · {}\n"
        "{}".format(MARK, MARK, LONG),
        encoding="utf-8")
    shipped = skills.load
    monkeypatch.setattr(skills, "load", lambda folder=None: shipped(tmp_path / "skills"))
    client.app.state.settings.signups_per_day = 0
    for who in (ADMIN, OWEN, MAX, CY, CLEO, VI, GUS):
        register(client, **who, org=False)
    as_(client, GUS)
    south = client.post("/api/orgs", json={"name": "South Studio"}).json()["ref"]
    as_(client, OWEN)
    north = client.post("/api/orgs", json={"name": "North Films"}).json()["ref"]
    put_in_org(client, north, MAX, role="manager")
    put_in_org(client, north, CY, CLEO, VI, role="member")
    found = {"north": north, "south": south}
    for who, key, ref in ((CY, "cys", north), (CLEO, "cleos", north), (GUS, "souths", south)):
        as_(client, who)
        made = client.post("/api/projects", json={"name": key, "org": ref})
        assert made.status_code == 200, made.text
        found[key] = made.json()["id"]
    put_in_org(client, north, VI, role="viewer")
    with as_everyone():
        for ref in (north, south):
            org = client.app.state.db.one("SELECT id FROM organizations WHERE ref = ?", (ref,))["id"]
            client.app.state.credits.grant(org, 100000, user_id(client, ADMIN["email"]), "tests")
    return found


def my_skill(client, who, data=REEL):
    as_(client, who)
    made = client.post("/api/skills/mine", files={"file": ("reel.md", data, "text/markdown")})
    assert made.status_code == 200, made.text
    return made.json()["skill"]


def kept(client, row, text):
    """The skill's text written straight into its row, as one kept from before Task 37C's check on upload (which now
    refuses a Studio mark or passage there): sharing and approving must still refuse it."""
    with as_everyone():
        client.app.state.db.change("UPDATE user_skills SET text = ?, revision = revision + 1 WHERE id = ?", (text, row))


def share(client, row, ref):
    return client.post("/api/skills/mine/{}/share".format(row), json={"org": ref})


def org_page(client, ref):
    return next((o for o in client.get("/api/skills/org").json()["orgs"] if o["ref"] == ref), None)


def waiting_one(client, ref):
    return org_page(client, ref)["waiting"][0]


def approve(client, ref, item):
    return client.post("/api/orgs/{}/skills/{}/approve".format(ref, item["id"]), json={"revision": item["revision"]})


def shared_and_approved(client, w, data=REEL):
    """Cy shares a skill with North and Max approves it. Returns Cy's skill row."""
    skill = my_skill(client, CY, data)
    answer = share(client, skill["row"], w["north"])
    assert answer.status_code == 200 and answer.json()["share"]["state"] == "waiting", answer.text
    as_(client, MAX)
    assert approve(client, w["north"], waiting_one(client, w["north"])).status_code == 200
    return skill


def ids(client):
    return [s["id"] for s in client.get("/api/skills").json()["skills"]]


# ---------------------------------------------------------------- each role, allowed and refused


@pytest.mark.usefixtures("admin_everywhere")   # Task 32's rule, off since 31 Dec
def test_a_creator_shares_and_waits_and_only_owner_manager_and_studio_admin_approve(client, world):
    w = world
    skill = my_skill(client, CY)
    answer = share(client, skill["row"], w["north"])
    assert answer.status_code == 200 and answer.json()["share"]["state"] == "waiting"
    as_(client, CLEO)
    assert "org-team-reel" not in ids(client)                                  # waiting: nobody uses it yet
    assert "waiting" not in org_page(client, w["north"])                       # a Creator is not shown what waits
    as_(client, MAX)
    item = waiting_one(client, w["north"])
    assert item["text"].count("TEAM-STEPS-V1") == 1 and item["sharer"] == "Cy" and item["command"] == "/org-team-reel"
    # a Creator, a Viewer, the sharer, and the Owner of another organization are refused, straight to the server
    for who, status in ((CLEO, 403), (VI, 403), (CY, 403), (GUS, 404)):
        as_(client, who)
        assert approve(client, w["north"], item).status_code == status, who["name"]
        assert client.post("/api/orgs/{}/skills/{}/decline".format(w["north"], item["id"]), json={"note": "no", "revision": item["revision"]}).status_code == status
        assert client.delete("/api/orgs/{}/skills/{}".format(w["north"], item["id"])).status_code == status
    # South's Owner can't reach North's share through South either
    assert approve(client, w["south"], item).status_code == 404
    for who in (OWEN, MAX, ADMIN):   # each approver may; approving the same revision again changes nothing
        as_(client, who)
        answer = approve(client, w["north"], item)
        assert answer.status_code == 200, (who["name"], answer.text)
        assert answer.json()["skill"]["id"] == "org-team-reel"
    for who in (OWEN, MAX, CY, CLEO, VI):   # every member sees it (a Viewer too, without its text), names in the list
        as_(client, who)
        assert "org-team-reel" in ids(client), who["name"]
        assert org_page(client, w["north"])["skills"][0].get("text", "TEAM-STEPS-V1").count("TEAM-STEPS-V1") == 1


def test_a_viewer_cannot_share_and_someone_outside_is_told_no_such_organization(client, world):
    w = world
    put_in_org(client, w["north"], VI, role="viewer")
    row = my_skill(client, VI)["row"]
    refused = share(client, row, w["north"])
    assert refused.status_code == 403 and "view" in refused.json()["detail"].lower()
    assert org_page(client, w["north"])["may_share"] is False
    row = my_skill(client, GUS)["row"]
    assert share(client, row, w["north"]).status_code == 404               # Gus is not in North
    as_(client, CLEO)
    assert share(client, row, w["north"]).status_code == 404               # Gus's skill is not Cleo's: no such skill
    assert client.post("/api/skills/mine/{}/unshare".format(row), json={"org": w["north"]}).status_code == 404


def test_an_owners_or_managers_share_is_approved_at_once(client, world):
    w = world
    for who in (OWEN, MAX):
        skill = my_skill(client, who, REEL.replace(b"team-reel", ("reel-" + who["name"].lower()).encode()))
        answer = share(client, skill["row"], w["north"])
        assert answer.status_code == 200 and answer.json()["share"]["state"] == "approved", answer.text
    as_(client, CLEO)
    assert {"org-reel-owen", "org-reel-max"} <= set(ids(client))


def test_a_declined_share_says_why_and_can_be_asked_again(client, world):
    w = world
    skill = my_skill(client, CY)
    share(client, skill["row"], w["north"])
    as_(client, OWEN)
    item = waiting_one(client, w["north"])
    assert client.post("/api/orgs/{}/skills/{}/decline".format(w["north"], item["id"]),
                       json={"note": "Name the music", "revision": item["revision"]}).status_code == 200
    assert org_page(client, w["north"])["waiting"] == []
    assert approve(client, w["north"], item).status_code == 409             # declined: not waiting any more
    as_(client, CY)
    mine = client.get("/api/skills/org").json()["shares"]
    assert [(s["state"], s["note"]) for s in mine] == [("declined", "Name the music")]
    assert share(client, skill["row"], w["north"]).json()["share"]["state"] == "waiting"


# ---------------------------------------------------------------- never across organizations


def test_an_org_skill_never_reaches_another_organization_or_the_public(client, world, monkeypatch):
    w = world
    shared_and_approved(client, w)
    as_(client, GUS)
    assert "org-team-reel" not in ids(client)
    assert org_page(client, w["north"]) is None
    assert client.get("/api/skills/org").json()["orgs"][0]["skills"] == []
    for body in ({"instruction": "/org-team-reel make it"}, {"instruction": "make it", "skills": ["org-team-reel"]}):
        plan, seen = agent_turn(client, monkeypatch, project_id=w["souths"], **body)
        assert "TEAM-STEPS" not in everything(seen)
    plan, seen = agent_turn(client, monkeypatch, "go", [{"tool": "read_skill", "op": "org-team-reel", "query": "0"}],
                            project_id=w["souths"])
    assert "TEAM-STEPS" not in everything(seen)
    client.post("/api/auth/logout")
    assert client.get("/api/skills/org").status_code == 401
    assert client.get("/api/skills").status_code == 401


def test_a_member_s_agent_gets_the_approved_copy_framed_and_only_in_its_organization(client, world, monkeypatch):
    w = world
    shared_and_approved(client, w)
    as_(client, CLEO)
    plan, seen = agent_turn(client, monkeypatch, "/org-team-reel go", run="r1", project_id=w["cleos"])
    system, message = seen[0][0]["content"], seen[0][1]["content"]
    assert "TEAM-STEPS-V1" not in system and "TEAM-STEPS-V1" in message
    assert '<added_skill id="org-team-reel" title="Team reel" shared_by="Cy">' in message
    assert org_skills.FRAME in message and user_skills.FRAME not in message   # its own frame, not "the user uploaded"
    assert plan["unapproved_skill"] is True                                 # the limits of a skill no Studio admin read
    # a skill the studio has with that name is never shadowed: the studio refuses org- ids for its own
    with pytest.raises(ValueError, match="org-"):
        skills.save({"id": "org-team-reel", "text": "x"})


def test_a_viewer_sees_it_but_runs_no_work(client, world, monkeypatch):
    w = world
    shared_and_approved(client, w)
    as_(client, VI)
    assert "org-team-reel" in ids(client)
    answer = client.post("/api/agent/plan", json={"instruction": "/org-team-reel go", "project_id": w["cys"]})
    assert answer.status_code in (403, 404)
    with as_everyone():
        assert org_skills.of_project(client.app.state.db, user_id(client, VI["email"]), w["cys"]) == []


# ---------------------------------------------------------------- withdraw, and what stops it


def test_the_sharer_withdraws_and_it_stops_for_everyone(client, world, monkeypatch):
    w = world
    skill = shared_and_approved(client, w)
    as_(client, CLEO)
    agent_turn(client, monkeypatch, "/org-team-reel go", run="r1", project_id=w["cleos"])
    as_(client, MAX)   # nobody but the sharer takes it back as theirs
    assert client.post("/api/skills/mine/{}/unshare".format(skill["row"]), json={"org": w["north"]}).status_code == 404
    as_(client, CY)
    assert client.post("/api/skills/mine/{}/unshare".format(skill["row"]), json={"org": w["north"]}).json() == {"ok": True}
    as_(client, CLEO)
    assert "org-team-reel" not in ids(client)
    plan, seen = agent_turn(client, monkeypatch, "/org-team-reel go on", run="r1", project_id=w["cleos"])
    assert "TEAM-STEPS" not in seen[0][1]["content"]
    assert any("no longer an approved skill" in str(e.get("text")) for e in plan["activity"])


def test_a_sharer_made_a_viewer_stops_it_and_back_as_a_creator_it_needs_a_new_approval(client, world):
    w = world
    skill = shared_and_approved(client, w)
    as_(client, CLEO)
    assert "org-team-reel" in ids(client)
    cy = user_id(client, CY["email"])
    as_(client, OWEN)   # made a Viewer: it stops, and back as a Creator it waits for a new approval
    assert client.put("/api/orgs/{}/members/{}".format(w["north"], cy), json={"role": "viewer"}).status_code == 200
    as_(client, CLEO)
    assert "org-team-reel" not in ids(client)
    as_(client, OWEN)
    assert client.put("/api/orgs/{}/members/{}".format(w["north"], cy), json={"role": "member"}).status_code == 200
    as_(client, CLEO)
    assert "org-team-reel" not in ids(client)
    as_(client, CY)
    assert client.get("/api/skills/org").json()["shares"][0]["state"] == "waiting"
    as_(client, MAX)
    assert approve(client, w["north"], waiting_one(client, w["north"])).status_code == 200
    assert "org-team-reel" in ids(client)


def test_it_stops_when_an_approver_removes_it_or_the_sharer_deletes_the_skill(client, world):
    w = world
    skill = shared_and_approved(client, w)
    as_(client, OWEN)
    item = org_page(client, w["north"])["skills"][0]
    assert client.delete("/api/orgs/{}/skills/{}".format(w["north"], item["share"])).json() == {"ok": True}
    as_(client, CLEO)
    assert "org-team-reel" not in ids(client)
    as_(client, CY)
    share(client, skill["row"], w["north"])
    as_(client, MAX)
    approve(client, w["north"], waiting_one(client, w["north"]))
    as_(client, CY)
    assert client.delete("/api/skills/mine/{}".format(skill["row"])).json() == {"ok": True}
    as_(client, CLEO)
    assert "org-team-reel" not in ids(client)


# ---------------------------------------------------------------- an edit after approval


def test_an_edit_after_approval_waits_again_and_the_approved_copy_goes_on(client, world, monkeypatch):
    w = world
    skill = shared_and_approved(client, w)
    as_(client, CY)
    replaced = client.post("/api/skills/mine/{}/file".format(skill["row"]),
                           files={"file": ("reel.md", REEL.replace(b"TEAM-STEPS-V1", b"TEAM-STEPS-V2"), "text/markdown")})
    assert replaced.status_code == 200
    assert client.get("/api/skills/org").json()["shares"][0]["state"] == "update_waiting"
    as_(client, CLEO)
    assert org_page(client, w["north"])["skills"][0]["text"].count("TEAM-STEPS-V1") == 1
    _, seen = agent_turn(client, monkeypatch, "/org-team-reel go", project_id=w["cleos"])
    assert "TEAM-STEPS-V1" in everything(seen) and "TEAM-STEPS-V2" not in everything(seen)
    as_(client, MAX)
    item = waiting_one(client, w["north"])
    assert item["state"] == "update_waiting" and "+1. Plan three shots. TEAM-STEPS-V2" in item["changes"]
    stale = dict(item, revision=item["revision"] - 1)
    assert approve(client, w["north"], stale).status_code == 409           # not what was read: refused
    # declining the edit keeps the approved copy
    assert client.post("/api/orgs/{}/skills/{}/decline".format(w["north"], item["id"]), json={"note": "Keep v1"}).status_code == 400   # the revision read is needed
    assert client.post("/api/orgs/{}/skills/{}/decline".format(w["north"], item["id"]),
                       json={"note": "Keep v1", "revision": item["revision"] - 1}).status_code == 409
    assert client.post("/api/orgs/{}/skills/{}/decline".format(w["north"], item["id"]),
                       json={"note": "Keep v1", "revision": item["revision"]}).status_code == 200
    as_(client, CLEO)
    assert "TEAM-STEPS-V1" in org_page(client, w["north"])["skills"][0]["text"]
    as_(client, CY)
    client.patch("/api/skills/mine/{}".format(skill["row"]), json={"desc": "Our team's reel, v3."})
    as_(client, OWEN)
    assert approve(client, w["north"], waiting_one(client, w["north"])).status_code == 200
    as_(client, CLEO)
    found = org_page(client, w["north"])["skills"][0]
    assert "TEAM-STEPS-V2" in found["text"] and found["desc"] == "Our team's reel, v3."


# ---------------------------------------------------------------- the Studio text protections


def test_a_skill_with_a_studio_mark_or_copied_studio_text_is_never_shared_or_approved(client, world):
    w = world
    marked = my_skill(client, CY, REEL.replace(b"team-reel", b"marked"))
    kept(client, marked["row"], "# Mine\n1. Do it like " + MARK + " says.\n")
    refused = share(client, marked["row"], w["north"])
    assert refused.status_code == 400 and "Studio" in refused.json()["detail"]
    copied = my_skill(client, CY, REEL.replace(b"team-reel", b"copied"))
    kept(client, copied["row"], "# Copy\n1. " + LONG)
    assert share(client, copied["row"], w["north"]).status_code == 400
    # shared clean, then changed to copy before it was approved: the approval refuses it too
    skill = my_skill(client, CY, REEL.replace(b"team-reel", b"late-copy"))
    assert share(client, skill["row"], w["north"]).status_code == 200
    kept(client, skill["row"], "# Copy\n1. " + MARK + "\n")
    as_(client, MAX)
    assert approve(client, w["north"], waiting_one(client, w["north"])).status_code == 400
    as_(client, CLEO)
    assert "org-late-copy" not in ids(client)


def test_two_skills_with_one_command_in_an_organization_are_refused(client, world):
    w = world
    shared_and_approved(client, w)
    skill = my_skill(client, CLEO)   # Cleo's own /my-team-reel: fine for her, but /org-team-reel is taken in North
    share(client, skill["row"], w["north"])
    as_(client, MAX)
    answer = approve(client, w["north"], waiting_one(client, w["north"]))
    assert answer.status_code == 409 and "/org-team-reel" in answer.json()["detail"]


def test_an_admin_viewing_as_a_member_reads_names_only_and_changes_nothing(client, world):
    w = world
    skill = shared_and_approved(client, w)
    as_(client, CY)   # this session becomes the Studio admin's view of Cy's Studio (api/admin.view_as)
    ids_ = {u: user_id(client, u) for u in (ADMIN["email"], CY["email"])}
    with as_everyone():
        client.app.state.db.change("UPDATE sessions SET view_as = ? WHERE user_id = ?", (ids_[ADMIN["email"]], ids_[CY["email"]]))
    found = org_page(client, w["north"])
    assert found["skills"] and "text" not in found["skills"][0]
    assert client.post("/api/skills/mine/{}/unshare".format(skill["row"]), json={"org": w["north"]}).status_code == 403


# ---------------------------------------------------------------- the migration


def test_the_table_of_0054_comes_and_goes_with_it(scratch):  # noqa: F811
    def tables():
        with psycopg.connect(scratch) as conn:
            return {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    schema.upgrade(scratch, "0054")
    assert "org_skills" in tables()
    schema.downgrade(scratch, "0053")
    assert "org_skills" not in tables() and "user_skills" in tables()
    schema.upgrade(scratch, "0054")
    assert "org_skills" in tables()


def test_leaving_deletes_the_shares_and_coming_back_needs_a_new_share(client, world):
    w = world
    shared_and_approved(client, w)
    as_(client, OWEN)
    assert client.delete("/api/orgs/{}/members/{}".format(w["north"], user_id(client, CY["email"]))).status_code == 200
    put_in_org(client, w["north"], CY, role="member")   # back in, as a Creator
    as_(client, CLEO)
    assert "org-team-reel" not in ids(client)
    as_(client, CY)
    assert client.get("/api/skills/org").json()["shares"] == []


def test_a_viewer_reads_names_and_descriptions_only(client, world):
    w = world
    shared_and_approved(client, w)
    as_(client, VI)
    found = org_page(client, w["north"])["skills"][0]
    assert found["id"] == "org-team-reel" and found["desc"] == "Our team's reel." and "text" not in found
    as_(client, CLEO)
    assert "TEAM-STEPS-V1" in org_page(client, w["north"])["skills"][0]["text"]


def test_refused_shares_say_nothing_of_the_studio_text_are_audited_and_limited(client, world):
    w = world
    marked = my_skill(client, CY, REEL.replace(b"team-reel", b"marked"))
    kept(client, marked["row"], "# Mine\n1. Do it like " + MARK + " says.\n")
    for _ in range(5):
        refused = share(client, marked["row"], w["north"])
        assert refused.status_code == 400 and refused.json()["detail"] == org_skills.COPIES
        assert MARK not in refused.text and "Plain" not in refused.text
    assert share(client, marked["row"], w["north"]).status_code == 429
    with as_everyone():
        logged = client.app.state.db.one("SELECT count(*) AS n FROM audit_log WHERE action = 'Refused a skill share'")["n"]
    assert logged == 6


def test_a_guest_reading_a_shared_chat_sees_no_org_command_or_title(client, world):
    w = world
    shared_and_approved(client, w)
    db = client.app.state.db
    hidden = org_skills.hidden_names(db, user_id(client, GUS["email"]), w["cleos"])
    assert set(hidden) == {"org-team-reel", "Team reel"}
    assert org_skills.hidden_names(db, user_id(client, VI["email"]), w["cleos"]) == ()   # in the organization: shown
    text = internals._private("I used /org-team-reel, “Team reel”, for it.", hidden)
    assert "org-team-reel" not in text and "Team reel" not in text and text.count("a private skill") == 2
