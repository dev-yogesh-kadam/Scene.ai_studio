"""Task 37E: which skill each agent turn used (skill_stats.py, table skill_uses), and the console's Agent section's
Skills view (GET /api/admin/skill-quality): how often each skill ran, its turns finished or failed, its jobs' failures
and retakes, its grade; by period and organization; an admin's only; never a skill's text, a user's own skill only as
one group."""

import asyncio
import json
import time

from orgs_help import quick_id
from scene import skill_stats, skills, staff
from test_agent_shots import hosted
from test_api import console, register
from test_staff_roles import staff_member
from test_user_skills import READY
from test_schema import scratch  # noqa: F401 (a fixture)


def _job(db, job_id, user_id, run, status="done", take=None, created=None):
    settings = {"turn": {"run": run, "name": "Agent turn"}, "prompt": "a dog"}
    if take:
        settings["shot"] = {"id": "s1", "take": take}
    db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) VALUES (?, ?, ?, 'video/x', 'video', ?, ?, ?)",
           (job_id, user_id, job_id, json.dumps(settings), status, created or time.time()))


def _studio(found, skill_id):
    return next(s for s in found if s["id"] == skill_id)


def test_counts_by_skill_period_and_organization(client):
    me = register(client)
    db = client.app.state.db
    client.post("/api/orgs", json={"name": "Second team"})
    orgs = [r["id"] for r in db.all("SELECT id FROM organizations ORDER BY id")]
    found = skills.load()
    reel, horror = _studio(found, "reel"), _studio(found, "director-horror")
    mine = {"id": "my-secret-sauce", "title": "Secret Sauce Steps", "private": True, "text": "Step one: the secret."}
    # turn a: reel + horror (craft) + a user's skill, finished, graded 0.8; two jobs, one failed, one a retake
    skill_stats.record(db, "runa", me["id"], None, orgs[0], [reel, mine])
    skill_stats.record(db, "runa", me["id"], None, orgs[0], [horror, reel])   # loaded later in the turn: once only
    skill_stats.finish(db, "runa", "done")
    skill_stats.graded(db, "runa", 0.8)
    _job(db, "ja1", me["id"], "runa", status="failed")
    _job(db, "ja2", me["id"], "runa", take=2)
    # turn b: reel, failed, in the second organization; a job of another turn is not counted
    skill_stats.record(db, "runb", me["id"], None, orgs[1], [reel])
    skill_stats.finish(db, "runb", "failed")
    skill_stats.finish(db, "runb", "done")   # an ended turn stays as it ended
    _job(db, "jx", me["id"], "other")
    # turn c: reel, 10 days ago: only in the 30-day period
    skill_stats.record(db, "runc", me["id"], None, orgs[0], [reel])
    db.run("UPDATE skill_uses SET at = to_timestamp(?) WHERE run = 'runc'", (time.time() - 10 * 86400,))

    desk = console(client)
    week = desk.get("/api/admin/skill-quality?days=7").json()
    rows = {(r["kind"], r["skill"]): r for r in week["skills"]}
    assert set(rows) == {("studio", "reel"), ("craft", "director-horror"), ("user", "")}
    r = rows[("studio", "reel")]
    assert (r["title"], r["turns"], r["people"], r["done"], r["failed"], r["open"]) == ("Reel and social video", 2, 1, 1, 1, 0)
    assert (r["jobs"], r["jobs_failed"], r["retakes"], r["graded"], r["grade"]) == (2, 1, 1, 1, 0.8)
    h = rows[("craft", "director-horror")]
    assert h["title"] == "Craft Director · Horror" and h["turns"] == 1 and h["jobs"] == 2 and h["grade"] == 0.8
    u = rows[("user", "")]
    assert u["title"] == skill_stats.USER_GROUP and u["turns"] == 1
    assert [x["kind"] for x in week["skills"]] == ["studio", "craft", "user"]   # Studio skills first, users' own last
    assert week["totals"] == {"turns": 2, "people": 1, "jobs": 2, "jobs_failed": 1, "retakes": 1}
    assert {o["id"] for o in week["organizations"]} == set(orgs)

    month = desk.get("/api/admin/skill-quality?days=30").json()
    assert next(x for x in month["skills"] if x["skill"] == "reel")["turns"] == 3
    second = desk.get("/api/admin/skill-quality?days=7&org={}".format(orgs[1])).json()
    assert [(x["skill"], x["turns"], x["failed"], x["jobs"]) for x in second["skills"]] == [("reel", 1, 1, 0)]
    assert desk.get("/api/admin/skill-quality?days=5").json()["days"] == 7   # only 1, 7 or 30

    # never a skill's text, its mark, nor a user's own skill's command, title or words
    said = json.dumps(month)
    for secret in ("my-secret-sauce", "Secret Sauce", "the secret", reel["mark"], horror["mark"]):
        assert secret not in said
    for skill in (reel, horror):
        lines = [l for l in skill["text"].splitlines() if len(l.strip()) > 30]
        assert lines and not any(l.strip() in said for l in lines)


def test_only_an_admin_sees_it(client):
    desk, _, _ = staff_member(client, "support")
    assert desk.get("/api/admin/agent").status_code == 200   # support reads the Agent section's report
    assert desk.get("/api/admin/skill-quality").status_code == 403   # but not its Skills view
    assert "skill-quality" in staff.ADMIN_ONLY and not staff.may("support", "/api/admin/skill-quality", "GET")
    assert staff.may("admin", "/api/admin/skill-quality", "GET")
    client.post("/api/auth/logout")
    assert client.get("/api/admin/skill-quality").status_code in (401, 403, 404)   # not on the Studio's address at all


def test_a_real_turn_writes_down_its_skill_and_how_it_ended(client, monkeypatch):
    me = register(client)
    db = client.app.state.db
    quick = quick_id(client)
    hosted(monkeypatch, client, {"tool": "finish", "reply": "Here is the reel plan.", "steps": []})
    monkeypatch.setattr(client.app.state.agent, "preflight", lambda *a, **k: asyncio.sleep(0, READY))   # the skill's check passes
    found = client.post("/api/agent/plan", json={"instruction": "/reel a reel about tea", "project_id": quick})
    assert found.status_code == 200, found.text
    rows = db.all("SELECT run, user_id, skill, kind, outcome, org_id FROM skill_uses")
    assert [(r["skill"], r["kind"], r["outcome"], r["user_id"]) for r in rows] == [("reel", "studio", "done", me["id"])]
    assert rows[0]["org_id"] is not None and rows[0]["run"]

    async def broken(messages, answer_format, **kwargs):
        raise RuntimeError("the model's server fell over")
    monkeypatch.setattr(client.app.state.agent, "chat", broken)
    answer = client.post("/api/agent/plan", json={"instruction": "/reel another reel", "project_id": quick}, headers={"Accept": "application/x-ndjson"})
    assert answer.status_code == 200
    rows = db.all("SELECT outcome FROM skill_uses WHERE skill = 'reel' ORDER BY id")
    assert [r["outcome"] for r in rows] == ["done", "failed"]
    # a message with no skill writes nothing
    hosted(monkeypatch, client, {"tool": "finish", "reply": "Hello!", "steps": []})
    assert client.post("/api/agent/plan", json={"instruction": "hello", "project_id": quick}).status_code == 200
    assert db.one("SELECT COUNT(*) AS n FROM skill_uses")["n"] == 2


def test_the_grade_is_kept_beside_the_score_langfuse_gets(client, monkeypatch):
    from scene import traces
    from scene.api import workspace
    me = register(client)
    state = client.app.state
    skill_stats.record(state.db, "rung", me["id"], None, None, [_studio(skills.load(), "reel")])
    sent = []

    class Sender:
        def score(self, run, name, value, comment=""):
            sent.append((run, name, value))

    async def grade(*args, **kwargs):
        return {"score": 0.6, "why": "fine", "marks": {}, "rubric": {}}
    monkeypatch.setattr(state.traces, "_langfuse", Sender())
    monkeypatch.setattr(state.agent, "grade", grade)

    async def go():
        traces.RUN.set("rung")
        await workspace._grade(state, "x", [], "reply", [], None, None)
    asyncio.run(go())
    assert sent == [("rung", "claude-grade", 0.6)]   # the grading goes on as it was
    assert abs(state.db.one("SELECT grade FROM skill_uses WHERE run = 'rung'")["grade"] - 0.6) < 1e-6


def test_the_migration_goes_up_down_and_up(scratch):  # noqa: F811
    import psycopg
    from scene import schema

    def table():
        with psycopg.connect(scratch) as conn:
            return conn.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'skill_uses'").fetchone()[0]
    schema.upgrade(scratch, "0055")
    assert table() == 1
    schema.downgrade(scratch, "0054")
    assert table() == 0
    schema.upgrade(scratch, "0055")
    assert table() == 1


def test_each_director_module_turn_is_a_run_of_its_own(client, monkeypatch):
    """The Director's supervisor works outside any request: each module's agent turn gets a run of its own, so the
    skills it uses are written down (skill_stats.record skips a turn with no run)."""
    from scene import traces
    from scene.api import workspace
    from test_director import VIDEO, setup_project, until
    url, project, video = setup_project(client)
    VIDEO[:] = [video]
    seen = []

    async def agent_plan(body, request, user):
        seen.append(traces.RUN.get())
        return {"steps": [{"name": "cut", "edit": {"clips": [{"id": video}]}, "credits": 0, "kind": "video"}]}
    monkeypatch.setattr(workspace, "agent_plan", agent_plan)
    body = {"brief": "Two cuts", "modules": [{"name": n, "instruction": "Cut the video"} for n in ("One", "Two")]}
    assert client.post(url + "/start", json=body).status_code == 200
    until(client, url, lambda r: r["status"] == "done", approve=True)
    assert len(seen) == 2 and all(seen) and len(set(seen)) == 2


def test_an_early_answer_ends_done_and_a_refusal_stays_open(client, monkeypatch):
    """A turn whose skill's readiness check asks for more answers early: its rows end done. A refusal (an
    HTTPException, such as no credits) is not the skill's failure: its rows stay open."""
    from fastapi import HTTPException
    from scene.api import workspace
    me = register(client)
    db = client.app.state.db
    quick = quick_id(client)
    hosted(monkeypatch, client, {"tool": "finish", "reply": "ok", "steps": []})
    asking = dict(READY, ready=False, missing=["the product's photo"], message="I need the product's photo.")
    monkeypatch.setattr(client.app.state.agent, "preflight", lambda *a, **k: asyncio.sleep(0, asking))
    plan = client.post("/api/agent/plan", json={"instruction": "/ad-film an ad for tea", "project_id": quick}).json()
    assert "photo" in plan["reply"] and plan["steps"] == []
    assert [(r["skill"], r["outcome"]) for r in db.all("SELECT skill, outcome FROM skill_uses")] == [("ad-film", "done")]

    monkeypatch.setattr(client.app.state.agent, "preflight", lambda *a, **k: asyncio.sleep(0, READY))

    async def refused(*a, **k):
        raise HTTPException(402, "Not enough credits.")
    monkeypatch.setattr(workspace, "_menu", refused)   # called after the skills are written down
    answer = client.post("/api/agent/plan", json={"instruction": "/reel a reel", "project_id": quick})
    assert answer.status_code == 402
    assert db.one("SELECT outcome FROM skill_uses WHERE skill = 'reel'")["outcome"] == ""
    assert me["id"]


def test_titles_are_read_once_a_minute(monkeypatch):
    calls = []
    real = skills.load
    monkeypatch.setattr(skills, "load", lambda *a, **k: calls.append(1) or real(*a, **k))
    monkeypatch.setitem(skill_stats._titles, "at", 0.0)
    assert skill_stats.titles()["reel"] == "Reel and social video"
    skill_stats.titles()
    assert len(calls) == 1
