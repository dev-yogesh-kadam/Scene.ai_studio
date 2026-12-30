"""Task 35A (docs/tasks/2026-12-25/32-console-and-org-pages.md, fixes 6 to 16): a tidier admin console.

The console's new pages are answered at their own addresses on its port and never on the studio's; the sections that
went (Credits, Library, Projects, Home page, Sessions, Servers' old name) are still answered there and open their new
place on the page; staff roles read exactly the areas they read before (only the menu item an area sits under
changed); the credit log filters by reason, person or organization and dates in the studio's time zone, pages, and its
totals and export follow the filter; an organization's person shows their use there; the Jobs list and its export
filter by organization and project; "Made on Scene.ai" is filled by upload; the agent's runs link to their session and
a session lists its runs."""

import csv
import io
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from orgs_help import my_org, org_id, put_in_org
from scene import sessions, showcase, staff
from scene.db import as_everyone
from test_api import ADMIN, console, register
from test_staff_roles import BOB, staff_member


# ---------------------------------------------------------------- addresses

NEW_PAGES = ("/users/12", "/users/12?org=ORGabcdefghijklm", "/workflows/video%2F%40seedance_2_5", "/workflows/video/@x",
             "/endpoints/7", "/endpoints/claude", "/endpoints/langfuse", "/sessions/SESabcdefghijklm",
             "/organizations?tab=log", "/agent?tab=runs", "/sitemedia?tab=home")
OLD_ADDRESSES = ("/credits", "/library", "/projects", "/showcase", "/sessions", "/servers")


def test_every_new_page_and_old_address_is_the_consoles_own(client):
    register(client)
    desk = console(client)
    for path in NEW_PAGES + OLD_ADDRESSES:
        page = desk.get(path)
        assert page.status_code == 200 and "<html" in page.text.lower(), path
    for path in ("/users/12", "/workflows/video%2F%40seedance_2_5", "/endpoints/7", "/endpoints/claude"):
        assert client.get(path).status_code == 404, path   # never on the studio's port


# ---------------------------------------------------------------- staff roles: the same access, a new menu

MENU = ["overview", "jobs", "system", "users", "organizations", "moderation", "pricing", "economics", "workflows",
        "agent", "skills", "sitemedia", "endpoints", "roles", "audit", "settings"]


def test_the_menu_after_35a_and_each_staff_role_sees_what_it_read_before():
    assert staff.sections("admin") == MENU
    # Credits is the Organizations section's Credit log tab: Finance and Support still read it there; Library and
    # Projects left the menu (their areas stay: a user's items, moderation); nobody gains a section's data
    assert staff.sections("finance") == ["overview", "jobs", "users", "organizations", "pricing", "economics"]
    assert staff.sections("support") == ["overview", "jobs", "system", "users", "organizations", "workflows", "agent", "audit"]
    assert staff.sections("moderator") == ["overview", "jobs", "users", "moderation"]
    assert staff.sections("insider") == []
    for role, built in staff.BUILT_IN.items():
        assert set(staff.reads(role)) == built["read"], role   # exactly the areas of before
        for area in set(staff.AREAS) | staff.ADMIN_ONLY:
            path = "/api/admin/{}/x".format(area)
            assert staff.may(role, path, "GET") == (area in built["read"] and area not in staff.ADMIN_ONLY), (role, area)
            assert staff.may(role, path, "PUT") == (area in built["write"] and area not in staff.ADMIN_ONLY), (role, area)
    assert set(staff.reads("admin")) >= set(staff.AREAS) | staff.ADMIN_ONLY


def test_a_custom_role_with_the_home_page_sees_site_media_for_it_only(client):
    register(client)
    desk = console(client)
    assert desk.put("/api/admin/roles/curator", json={"label": "Curator", "read": ["showcase"], "write": ["showcase"]}).status_code == 200
    assert staff.sections("curator") == ["sitemedia"] and staff.reads("curator") == ["showcase"]
    assert not staff.may("curator", "/api/admin/site-media", "GET")   # the landing's places stay an admin's


def test_finance_reads_the_credit_log_but_not_the_organizations_list(client):
    desk, _, _ = staff_member(client, "finance")
    me = desk.get("/api/console/me").json()
    assert "organizations" in me["sections"] and "credits" in me["areas"] and "organizations" not in me["areas"]
    assert desk.get("/api/admin/credits").status_code == 200
    assert desk.get("/api/admin/credits?only=summary").json().keys() == {"summary"}
    assert desk.get("/api/admin/organizations").status_code == 403
    assert desk.get("/api/admin/organizations/deleted").status_code == 403


# ---------------------------------------------------------------- the credit log (fixes 7 and 11)

def _org(client):
    """Ada's organization with Bob in it, a few charges, a refund, an admin's grant, an old row of no organization,
    and one charge 40 days ago. Returns (ref, Ada's id, Bob's id)."""
    me = register(client)
    ref = my_org(client)["ref"]
    client.post("/api/auth/logout")
    bob = client.post("/api/auth/register", json=dict(BOB, name="Bob")).json()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]})
    put_in_org(client, ref, BOB["email"])
    org = org_id(client, ref)
    db = client.app.state.db
    now = time.time()
    with as_everyone():
        for user, amount, reason, created, model in (
                (bob["id"], -30, "generation", now - 60, "Seedance 2.5"), (bob["id"], -20, "agent", now - 50, "claude/sonnet"),
                (bob["id"], 30, "refund", now - 40, "Seedance 2.5"), (me["id"], -7, "generation", now - 40 * 86400, "Flux"),
                (me["id"], 5, "welcome", now - 50 * 86400, None)):
            db.run("INSERT INTO credit_events (user_id, amount, reason, created, org_id, model, cost_usd) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (user, amount, reason, created, None if reason == "welcome" else org, model, 0.5 if amount < 0 else None))
    assert console(client).post("/api/admin/organizations/{}/credits".format(ref), json={"amount": 100, "note": "Gift"}).status_code == 200
    return ref, me["id"], bob["id"]


def _log(desk, **params):
    got = desk.get("/api/admin/credits", params=params)
    assert got.status_code == 200, got.text
    return got.json()


def test_the_credit_log_filters_by_reason_person_organization_and_dates_and_pages(client):
    ref, ada, bob = _org(client)
    desk = console(client)
    db = client.app.state.db
    every = _log(desk)
    with as_everyone():
        count = db.one("SELECT COUNT(*) n, SUM(amount) s FROM credit_events")
    assert every["total"] == count["n"] and every["matched"] == count["s"] and every["page"] == 50
    # the tiles are the whole studio's, whatever the filter, as the Credits page said them
    assert _log(desk, reason="refund")["summary"] == every["summary"]
    assert {e["reason"] for e in _log(desk, reason="generation")["events"]} == {"generation"}
    assert [e["amount"] for e in _log(desk, reason="refund")["events"]] == [30]
    before = _log(desk, reason="before")["events"]
    assert before and all(e["org_ref"] is None for e in before) and "welcome" in {e["reason"] for e in before}
    # a person, or an organization by name or ref
    assert {e["user_name"] for e in _log(desk, q="Bob")["events"]} == {"Bob"}
    assert _log(desk, q="ada's team")["total"] == _log(desk, org=ref)["total"] == _log(desk, q=ref)["total"]
    # dates, in the studio's time zone
    today = _log(desk, org=ref, period="today")
    assert -7 not in [e["amount"] for e in today["events"]] and 100 in [e["amount"] for e in today["events"]]
    assert -7 not in [e["amount"] for e in _log(desk, org=ref, period="7d")["events"]]
    assert -7 in [e["amount"] for e in _log(desk, org=ref, period="all")["events"]]
    zone = ZoneInfo(db.time_zone)
    old = datetime.fromtimestamp(time.time() - 40 * 86400, zone).date()
    custom = _log(desk, org=ref, start=old.isoformat(), end=old.isoformat())
    assert [e["amount"] for e in custom["events"]] == [-7]
    assert desk.get("/api/admin/credits", params={"start": "28-12-2026"}).status_code == 400
    assert desk.get("/api/admin/credits", params={"start": "2026-12-28", "end": "2026-12-01"}).status_code == 400
    # pages of 50
    with as_everyone():
        for n in range(60):
            db.run("INSERT INTO credit_events (user_id, amount, reason, created, org_id) VALUES (?, -1, 'generation', ?, ?)",
                   (bob, time.time() - n, org_id(client, ref)))
    first, second = _log(desk, org=ref), _log(desk, org=ref, offset=50)
    assert len(first["events"]) == 50 and first["total"] == second["total"] > 50
    assert not {e["id"] for e in first["events"]} & {e["id"] for e in second["events"]}


def test_the_credit_logs_export_follows_its_filter(client):
    ref, _, _ = _org(client)
    desk = console(client)
    wanted = _log(desk, org=ref, reason="generation", period="7d")
    got = desk.get("/api/admin/export/credits.csv", params={"org": ref, "reason": "generation", "period": "7d"})
    assert got.status_code == 200
    rows = list(csv.DictReader(io.StringIO(got.text)))
    assert len(rows) == wanted["total"] == 1 and rows[0]["reason"] == "generation" and rows[0]["organization"] == ref
    assert len(list(csv.DictReader(io.StringIO(desk.get("/api/admin/export/credits.csv").text)))) == _log(desk)["total"]


def test_a_persons_use_in_an_organization(client):
    ref, _, bob = _org(client)
    desk = console(client)
    found = desk.get("/api/admin/organizations/{}/people/{}".format(ref, bob)).json()
    assert found["role"] == "member" and found["person"]["name"] == "Bob" and found["organization"]["ref"] == ref
    by_model = {u["model"]: u for u in found["usage"]}
    assert by_model["Seedance 2.5"]["credits"] == 0 and by_model["Seedance 2.5"]["events"] == 2
    assert by_model["claude/sonnet"]["credits"] == 20 and by_model["claude/sonnet"]["cost_usd"] == 0.5
    assert desk.get("/api/admin/organizations/ORGnope000000000/people/{}".format(bob)).status_code == 404
    assert desk.get("/api/admin/organizations/{}/people/999999".format(ref)).status_code == 404


def test_only_an_admin_sees_a_persons_use_in_an_organization(client):
    desk, bob, _ = staff_member(client, "support")
    with as_everyone():
        ref = client.app.state.db.one("SELECT ref FROM organizations ORDER BY id LIMIT 1")["ref"]   # Ada's
    assert desk.get("/api/admin/organizations/{}/people/{}".format(ref, bob)).status_code == 403


# ---------------------------------------------------------------- jobs (fix 16)

def _job(db, job_id, user, org=None, project=None):
    with as_everyone():
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, org_id, project_id) "
               "VALUES (?, ?, ?, 'image/x', 'image', '{}', 'done', ?, ?, ?)", (job_id, user, "job " + job_id, time.time(), org, project))


def test_jobs_filter_by_organization_and_project_and_the_export_follows(client):
    me = register(client)
    ref = my_org(client)["ref"]
    film = client.post("/api/projects", json={"name": "Film", "org": ref}).json()
    module = client.post("/api/projects", json={"name": "Scene 1", "parent_id": film["id"]}).json()
    other = client.post("/api/projects", json={"name": "Ad", "org": ref}).json()
    db = client.app.state.db
    org = org_id(client, ref)
    _job(db, "j-old", me["id"])
    _job(db, "j-film", me["id"], org, film["id"])
    _job(db, "j-scene", me["id"], org, module["id"])
    _job(db, "j-ad", me["id"], org, other["id"])
    desk = console(client)

    def ids(**params):
        got = desk.get("/api/admin/jobs", params=dict(status="", **params)).json()
        return {j["id"] for j in got["jobs"]}, got
    assert ids(org="none")[0] == {"j-old"}
    assert ids(org=ref)[0] == {"j-film", "j-scene", "j-ad"}
    found, got = ids(org=ref, project=str(film["id"]))
    assert found == {"j-film", "j-scene"}
    assert {(j["org_ref"], j["project_name"]) for j in got["jobs"]} == {(ref, "Film")}
    filters = desk.get("/api/admin/jobs/filters", params={"org": ref}).json()
    assert ref in [o["ref"] for o in filters["organizations"]]
    assert {p["name"]: p["jobs"] for p in filters["projects"]} == {"Film": 2, "Ad": 1}
    rows = list(csv.DictReader(io.StringIO(desk.get("/api/admin/export/jobs.csv", params={"org": ref, "project": film["id"]}).text)))
    assert {r["id"] for r in rows} == {"j-film", "j-scene"} and {r["project"] for r in rows} == {"Film"}


# ---------------------------------------------------------------- Made on Scene.ai, by upload (fix 14)

def _png():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 40, 40)).save(out, "PNG")
    return out.getvalue()


def test_made_on_scene_ai_is_filled_by_upload(client):
    register(client)
    desk = console(client)
    got = desk.post("/api/admin/showcase/upload", files={"file": ("poster.png", _png(), "image/png")},
                    data={"section": "Microdrama"})
    assert got.status_code == 200, got.text
    item = got.json()["items"][-1]
    assert item["kind"] == "image" and item["uploaded"] is True and item["section"] == "Microdrama" and item["from"] is None
    assert "Microdrama" in got.json()["sections"]
    assert (client.app.state.showcase_dir / (item["key"] + ".webp")).is_file()
    assert desk.get("/api/admin/showcase/{}/file".format(item["key"])).status_code == 200
    # everyone signed in sees it on Home, with no prompt and no owner
    home = client.get("/api/showcase").json()["items"]
    assert [(i["id"], i["settings"]) for i in home if i["id"] == item["key"]] == [(item["key"], {"workflow_title": ""})]
    assert desk.post("/api/admin/showcase/upload", files={"file": ("notes.txt", b"hello", "text/plain")}).status_code == 400
    assert desk.delete("/api/admin/showcase/" + item["key"]).status_code == 200
    assert not (client.app.state.showcase_dir / (item["key"] + ".webp")).exists()


def test_a_full_home_page_refuses_an_upload_before_reading_it(client, monkeypatch):
    register(client)
    monkeypatch.setattr(showcase, "MAX_ITEMS", 0)
    got = console(client).post("/api/admin/showcase/upload", files={"file": ("poster.png", _png(), "image/png")})
    assert got.status_code == 400 and "at most" in got.json()["detail"]


# ---------------------------------------------------------------- the agent's runs and sessions (fix 15)

def test_a_run_links_to_its_session_and_a_session_lists_its_runs(client):
    me = register(client)
    db = client.app.state.db
    row = sessions.open_row(db, me["id"], 0, "tab1", "claude/sonnet", 1_000_000)
    other = sessions.open_row(db, me["id"], 0, "tab2", "claude/sonnet", 1_000_000)
    now = time.time()
    with as_everyone():
        for at, session in ((now - 100, row), (now - 99, row), (now - 20, other)):
            db.run("INSERT INTO claude_events (session_id, at, kind, text) VALUES (?, ?, 'text', 'x')", (session["id"], at))
        for run, started in (("r-one", now - 101), ("r-two", now - 21)):
            db.run("INSERT INTO agent_calls (run, user_id, purpose, model, started, seconds, error) VALUES (?, ?, 'agent', 'claude/sonnet', ?, 3, ?)",
                   (run, me["id"], started, "boom" if run == "r-two" else ""))
        db.run("INSERT INTO agent_calls (run, user_id, purpose, model, started, seconds) VALUES ('r-none', NULL, 'caption', 'x', ?, 1)", (now - 5,))
        db.run("UPDATE claude_sessions SET started = ?, active = ? WHERE id IN (?, ?)", (now - 200, now, row["id"], other["id"]))
    desk = console(client)
    report = desk.get("/api/admin/agent?days=1").json()
    by_run = {r["run"]: r for r in report["runs"]}
    assert by_run["r-one"]["session"] == row["ref"] and by_run["r-two"]["session"] == other["ref"]
    assert by_run["r-none"]["session"] is None
    assert [c["run"] for c in report["failed_calls"]] == ["r-two"] and "failed" not in report   # "failed": a late error to the page
    story = desk.get("/api/admin/sessions/" + row["ref"]).json()
    assert [r["run"] for r in story["runs"]] == ["r-one"]
    assert desk.get("/api/admin/sessions/{}?after=1".format(row["ref"])).json()["runs"] is None


def test_support_sees_the_agent_report_but_no_session_links(client):
    desk, _, _ = staff_member(client, "support")
    report = desk.get("/api/admin/agent?days=1").json()
    assert all("session" not in r for r in report["runs"])
    assert desk.get("/api/admin/sessions").status_code == 403


# ---------------------------------------------------------------- the access review of 35A

def test_a_moderator_sees_no_organization_in_jobs_or_search(client):
    desk, bob, _ = staff_member(client, "moderator")
    db = client.app.state.db
    with as_everyone():
        ada = db.one("SELECT id FROM users WHERE email = ?", (ADMIN["email"],))["id"]
        org = db.one("SELECT id, ref, name FROM organizations ORDER BY id LIMIT 1")
    _job(db, "j-mod", ada, org["id"])
    found = desk.get("/api/admin/jobs", params={"status": ""}).json()
    assert found["orgs_shown"] is False and found["jobs"]
    assert all("org_ref" not in j and "org_name" not in j for j in found["jobs"])
    # filtering by an organization is not offered, and asking for one changes nothing
    assert desk.get("/api/admin/jobs/filters", params={"org": org["ref"]}).json() == {"organizations": [], "projects": []}
    assert desk.get("/api/admin/jobs", params={"status": "", "org": "none"}).json()["total"] == found["total"]
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": ADMIN["email"], "password": ADMIN["password"]})
    assert client.post("/api/projects", json={"name": "Moonlit", "org": org["ref"]}).status_code == 200
    projects = desk.get("/api/admin/search", params={"q": "moonlit"}).json()["projects"]
    assert projects and all("org_ref" not in p for p in projects)
    assert all(p["org_ref"] == org["ref"] for p in console(client).get("/api/admin/search", params={"q": "moonlit"}).json()["projects"])


def test_support_sees_organizations_in_jobs_but_not_the_deleted_ones(client):
    desk, _, _ = staff_member(client, "support")
    db = client.app.state.db
    with as_everyone():
        org = db.one("SELECT id, ref FROM organizations ORDER BY id LIMIT 1")
        db.run("UPDATE organizations SET deleted = now() WHERE id = ?", (org["id"],))
    try:
        listed = desk.get("/api/admin/jobs/filters").json()["organizations"]
        assert org["ref"] not in [o["ref"] for o in listed]
        assert org["ref"] in [o["ref"] for o in console(client).get("/api/admin/jobs/filters").json()["organizations"]]
        assert desk.get("/api/admin/jobs", params={"status": ""}).json()["orgs_shown"] is True
        rows = list(csv.DictReader(io.StringIO(desk.get("/api/admin/export/jobs.csv").text)))
        assert rows == [] or "organization" in rows[0]
    finally:
        with as_everyone():
            db.run("UPDATE organizations SET deleted = NULL WHERE id = ?", (org["id"],))


def test_the_jobs_export_has_no_organization_for_a_role_that_does_not_see_them(client):
    from scene.api import admin
    me = register(client)
    assert console(client).put("/api/admin/roles/exporter", json={"label": "Exporter", "read": ["jobs", "export"]}).status_code == 200
    assert not admin.sees_orgs({"role": "exporter"}) and admin.sees_orgs({"role": "finance"}) and admin.sees_orgs({"role": "admin"})
    _job(client.app.state.db, "j-exp", me["id"])
    desk, _, _ = staff_member(client, "exporter")
    rows = list(csv.DictReader(io.StringIO(desk.get("/api/admin/export/jobs.csv", params={"org": "none"}).text)))
    assert rows and all("organization" not in r and "organization_name" not in r for r in rows)
    assert "j-exp" in {r["id"] for r in rows}
