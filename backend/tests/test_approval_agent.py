"""Task 57B: the agent respects shot approval (approval.remake_hit / check_remake / states_text / film_takes). With a fake
model and the stand-in render: a plan, a retake ("Another take"), an automatic fix and a Director step on an approved
shot are each refused without a yes; a step that is refused costs nothing; with the person's yes on the card it is
made and the approved take stays approved; a film uses the approved takes and names the shots not approved yet; the
agent is told the states briefly and has no way to set one. No real or paid model is called."""

import json
import time

import pytest

from scene import aftercare, agent_tools, approval, placement
from scene.api import workspace
from scene.db import as_everyone, offload
from test_plans import IMAGE, PROMPT, balance, hold, step, studio, wait_for  # noqa: F401 - the fixture
from conftest import quick_of

pytestmark = pytest.mark.usefixtures("in_quick")


def me(client):
    return client.app.state.db.one("SELECT id FROM users WHERE email = 'ada@example.com'")["id"]


def item(client, project, name, shot=4, kind="image", state="draft", board="Outputs", workflow=IMAGE):
    """A take put straight in the library (made by the test provider's picture model) and on its canvas stack."""
    db, owner = client.app.state.db, me(client)
    settings = {"workflow": workflow, "name": name, "values": {PROMPT: "A lighthouse at dusk"}, "prompt": "A lighthouse at dusk",
                "board": board, "shot_number": shot}
    with as_everyone():
        made = db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id, "
                      "approval, approval_at) VALUES (?, ?, ?, ?, ?, ?, '{}', ?, ?, ?, ?)",
                      (owner, workflow, kind, name, name + ".png", json.dumps(settings), time.time(), project, state,
                       time.time() if state != "draft" else None))
    placement.place(db, {"user_id": owner, "project_id": project, "workflow": workflow, "settings": settings}, made)
    return made


def shot(name, n, **extra):
    made = step(name, **extra)
    made["settings"].update(board="Outputs", shot_number=n)
    return made


def jobs(client):
    return client.app.state.db.one("SELECT COUNT(*) AS n FROM jobs")["n"]


# ---------------------------------------------------------------- a plan

def test_a_plan_step_on_an_approved_shot_is_held_without_a_yes_and_costs_nothing(studio):
    project = quick_of(studio)
    approved = item(studio, project, "take1", state="approved")
    plan = studio.post("/api/agent/plans", json={"steps": [shot("again", 4), shot("other", 5)]}).json()
    alone = studio.post("/api/agent/plans", json={"steps": [shot("other", 5)]}).json()
    assert plan["total"] == alone["total"]   # the held step is not priced
    held = plan["steps"][0]
    assert held["skipped"] and held["held"].startswith("Shot 4 is approved.") and held["approved"] == approved
    before = balance(studio)
    studio.post("/api/agent/plans/{}/approve".format(plan["id"]))
    done = wait_for(studio, plan["id"])
    assert done["state"] == "done" and done["steps"][0]["job"] is None and done["steps"][1]["made"]
    assert balance(studio) == before - alone["total"]   # the refused step cost nothing
    names = [r["name"] for r in studio.app.state.db.all("SELECT name FROM jobs")]
    assert "again" not in names


def test_with_the_persons_yes_on_the_card_it_is_made_and_the_approved_take_stays(studio):
    project = quick_of(studio)
    approved = item(studio, project, "take1", state="approved")
    wrong = studio.post("/api/agent/plans", json={"steps": [shot("again", 4, remake_yes=approved + 1000)]}).json()
    assert wrong["steps"][0]["skipped"]   # a yes to another take is no yes
    plan = studio.post("/api/agent/plans", json={"steps": [shot("again", 4, remake_yes=approved)]}).json()
    assert not plan["steps"][0]["skipped"] and plan["total"] > 0
    kept = json.loads(studio.app.state.db.one("SELECT steps FROM agent_plans WHERE id = ?", (plan["id"],))["steps"])
    assert "remake_yes" not in kept[0]   # the yes lives in the progress, which only plans.create writes
    studio.post("/api/agent/plans/{}/approve".format(plan["id"]))
    done = wait_for(studio, plan["id"])
    assert done["state"] == "done" and done["steps"][0]["made"]
    with as_everyone():
        rows = {r["id"]: r["approval"] for r in studio.app.state.db.all("SELECT id, approval FROM generations WHERE project_id = ?", (project,))}
    assert rows[approved] == "approved" and rows[done["steps"][0]["made"]] == "draft"


def test_a_shot_approved_after_the_plan_was_made_is_refused_at_its_step_and_given_back(studio):
    project = quick_of(studio)
    take = item(studio, project, "take1")
    plan = studio.post("/api/agent/plans", json={"steps": [shot("again", 4)]}).json()
    assert not plan["steps"][0]["skipped"] and plan["total"] > 0
    with as_everyone():
        studio.app.state.db.run("UPDATE generations SET approval = 'approved', approval_at = ? WHERE id = ?", (time.time(), take))
    before = balance(studio)
    studio.post("/api/agent/plans/{}/approve".format(plan["id"]))
    done = wait_for(studio, plan["id"])
    assert done["state"] == "done" and done["steps"][0]["held"] and done["steps"][0]["job"] is None
    assert done["reserved_left"] == 0 and balance(studio) == before   # reserved, refused, given back: nothing spent
    assert jobs(studio) == 0


# ---------------------------------------------------------------- a retake and "Another take"

def test_another_take_asks_first_and_a_retake_without_the_yes_is_refused_before_any_charge(studio):
    project = quick_of(studio)
    approved = item(studio, project, "take1", state="approved")
    rolled = studio.post("/api/agent/reroll", json={"item": approved})
    assert rolled.status_code == 200, rolled.text
    retake = rolled.json()["retake"]
    assert retake["ask"] == "Shot 4 is approved. Make another take?" and retake["approved"] == approved
    before = balance(studio)
    for settings in (retake["settings"], dict(retake["settings"], approved_ok=approved + 1)):
        refused = studio.post("/api/jobs", data={"settings": json.dumps(settings)})
        assert refused.status_code == 409 and refused.headers["X-Scene-Confirm"] == "approved-shot"
        assert refused.json()["detail"].startswith("Shot 4 is approved.")
    assert jobs(studio) == 0 and balance(studio) == before   # refused: nothing queued, nothing charged
    made = studio.post("/api/jobs", data={"settings": json.dumps(dict(retake["settings"], approved_ok=approved))})
    assert made.status_code == 200, made.text
    kept = json.loads(studio.app.state.db.one("SELECT settings FROM jobs WHERE id = ?", (made.json()["id"],))["settings"])
    assert approval.YES not in kept   # the yes is used, not kept
    # a draft shot and another shot's take are made as before, with no question
    other = item(studio, project, "five", shot=5)
    again = studio.post("/api/agent/reroll", json={"item": other}).json()["retake"]
    assert "ask" not in again
    assert studio.post("/api/jobs", data={"settings": json.dumps(again["settings"])}).status_code == 200


def test_a_video_that_starts_on_an_approved_picture_is_not_a_take_of_it(studio):
    project = quick_of(studio)
    db = studio.app.state.db
    picture = item(studio, project, "frame", state="approved")
    started = {"workflow": "video/x", "board": "Outputs", "shot_number": 4, "parent": picture}
    assert approval.remake_hit(db, project, started) is None   # used as its first frame: a reference, open
    assert approval.remake_hit(db, project, {"workflow": IMAGE, "board": "Outputs", "shot_number": 4})["id"] == picture
    assert approval.remake_hit(db, project, {"workflow": IMAGE, "shot_number": 4})["id"] == picture   # no board: its number
    assert approval.remake_hit(db, project, {"workflow": IMAGE, "board": "Outputs", "shot_number": 5}) is None
    retake = {"workflow": IMAGE, "board": "Styles", "parent": picture, "shot": {"id": "abc", "take": 2}}
    assert approval.remake_hit(db, project, retake)["id"] == picture   # a retake of it, wherever it goes


# ---------------------------------------------------------------- the automatic fix

def test_the_automatic_fix_never_makes_an_approved_shot_again(studio):
    project = quick_of(studio)
    approved = item(studio, project, "take1", state="approved")
    aftercare.set_retry(studio.app.state.db, me(studio), True)
    with as_everyone():
        row = studio.app.state.db.one("SELECT * FROM generations WHERE id = ?", (approved,))
    before, who = balance(studio), me(studio)

    async def fix():
        return await aftercare.retake_now(studio.app.state, who, dict(row), {"fix": {"prompt": "A lighthouse at night"}})
    said = studio.portal.call(fix)
    assert said == {"retake_not_made": "Shot 4 is approved. It is not made again without a yes on the card."}
    assert jobs(studio) == 0 and balance(studio) == before
    draft = item(studio, project, "six", shot=6)   # a shot not approved is still fixed
    with as_everyone():
        row = studio.app.state.db.one("SELECT * FROM generations WHERE id = ?", (draft,))
    assert "retake_job" in studio.portal.call(fix)


# ---------------------------------------------------------------- the Director

def test_a_director_step_on_an_approved_shot_is_refused_without_a_yes(studio, monkeypatch):
    planned = []

    async def agent_plan(body, request, user):   # the module agent, faked: it plans shot 4 again in its module
        module = body["project_id"]
        planned.append(await offload(item, studio, module, "approved", 4, "image", "approved"))
        return {"steps": [shot("again", 4)]}
    monkeypatch.setattr(workspace, "agent_plan", agent_plan)
    film = studio.post("/api/projects", json={"name": "Film"}).json()["id"]
    url = "/api/director/{}".format(film)
    started = studio.post(url + "/start", json={"brief": "Shot 4 again", "modules": [{"name": "One", "instruction": "Make shot 4 again"}]})
    assert started.status_code == 200, started.text
    before = balance(studio)
    for _ in range(160):
        run = studio.get(url).json()["run"]
        if any(m["status"] in ("done", "failed", "input") for m in run["modules"]):
            break
        if any(m["status"] == "review" for m in run["modules"]):
            studio.post(url + "/control", json={"id": run["id"], "action": "approve"})
        time.sleep(0.25)
    module = run["modules"][0]
    assert module["status"] == "input" and module["reply"].startswith("Shot 4 is approved. It is not made again"), module
    assert planned and jobs(studio) == 0 and balance(studio) == before   # nothing made, nothing spent
    plan = studio.app.state.db.one("SELECT progress FROM agent_plans ORDER BY id DESC LIMIT 1")
    assert json.loads(plan["progress"])[0]["held"].startswith("Shot 4 is approved.")


# ---------------------------------------------------------------- the film

def test_a_film_uses_the_approved_takes_and_says_which_shots_are_not_approved_yet(studio, monkeypatch):
    project = quick_of(studio)
    cuts = []

    async def assemble(body, request, user):
        cuts.append(body)
        return {"job": await offload(studio.app.state.jobs.add, user["id"], "cut", "edit/assemble", {"clips": body["clips"]}, "", None)}
    monkeypatch.setattr(workspace, "assemble", assemble)
    one = item(studio, project, "shot1", shot=1, state="approved")
    three_old = item(studio, project, "shot3a", shot=3, state="approved")
    three_new = item(studio, project, "shot3b", shot=3)   # a newer take of an approved shot, named in the cut
    cut = {"name": "Cut", "assemble": {"name": "Cut", "steps": [0, 1], "clips": [{"id": three_new}]}}
    plan = studio.post("/api/agent/plans", json={"steps": [shot("one", 1), shot("two", 2), cut]}).json()
    assert plan["steps"][0]["held"]   # shot 1 is approved: not made again, its approved take stands in
    studio.post("/api/agent/plans/{}/approve".format(plan["id"]))
    done = wait_for(studio, plan["id"])
    assert done["state"] == "done", (done, studio.app.state.db.one("SELECT error FROM agent_plans WHERE id = ?", (plan["id"],)))
    two = done["steps"][1]["made"]
    assert [c["id"] for c in cuts[0]["clips"]] == [one, two, three_old]   # Task 59: the plan's shots, then the named takes
    said = "Not approved yet: Shot 2. Shot 3: the approved take is used; the new take waits for approval."
    assert cuts[0]["not_approved"] == said and done["steps"][2]["note"] == said


def test_another_members_approved_take_is_named_and_left_out_never_a_failed_cut(studio, monkeypatch):
    project = quick_of(studio)
    db = studio.app.state.db
    cuts = []

    async def assemble(body, request, user):
        cuts.append(body)
        return {"job": await offload(studio.app.state.jobs.add, user["id"], "cut", "edit/assemble", {"clips": body["clips"]}, "", None)}
    monkeypatch.setattr(workspace, "assemble", assemble)
    studio.post("/api/auth/logout")
    studio.post("/api/auth/register", json={"name": "Bea", "email": "bea@example.com", "password": "correct horse 2"})
    bea = db.one("SELECT id FROM users WHERE email = 'bea@example.com'")["id"]
    studio.post("/api/auth/logout")
    assert studio.post("/api/auth/login", json={"email": "ada@example.com", "password": "correct horse"}).status_code == 200
    theirs = item(studio, project, "shot1", shot=1, state="approved")        # shot 1: only another member's approved take
    other3 = item(studio, project, "shot3a", shot=3, state="approved")       # shot 3: theirs approved, a take of today's mine
    mine3 = item(studio, project, "shot3b", shot=3)
    with as_everyone():
        db.run("UPDATE generations SET user_id = ? WHERE id IN (?, ?)", (bea, theirs, other3))
    cut = {"name": "Cut", "assemble": {"name": "Cut", "steps": [0, 1], "clips": [{"id": mine3}]}}
    plan = studio.post("/api/agent/plans", json={"steps": [shot("one", 1), shot("two", 2), cut]}).json()
    assert plan["steps"][0]["held"]
    studio.post("/api/agent/plans/{}/approve".format(plan["id"]))
    done = wait_for(studio, plan["id"])
    assert done["state"] == "done", done
    assert [c["id"] for c in cuts[0]["clips"]] == [done["steps"][1]["made"], mine3]   # shot 1 left out, the cut made (Task 59: shots, then takes)
    assert done["steps"][2]["note"] == ("Not approved yet: Shot 2, Shot 3. Shot 1: its approved take is another member's, so "
                                        "it is left out. Shot 3: its approved take is another member's, so today's take is used.")


def test_the_cut_planned_by_the_agent_says_it_uses_the_approved_takes(studio):
    project = quick_of(studio)
    item(studio, project, "shot1", shot=1, state="approved")
    steps = [shot("one", 1), shot("two", 2), {"name": "Cut", "facts": "2 shots", "assemble": {"steps": [0, 1]}}]
    asked = approval_asks(studio, project, steps)
    assert asked == ["Shot 1 is approved. Make another take?"]
    assert steps[0]["approved_shot"]["ask"] == asked[0] and "approved_shot" not in steps[1]
    assert steps[2]["facts"] == "2 shots · uses the approved takes · Not approved yet: two."


def approval_asks(client, project, steps):
    return workspace.approval_asks(client.app.state.db, project, steps)


# ---------------------------------------------------------------- what the agent is told, and what it can't do

def test_the_agent_is_told_only_the_states_that_are_not_draft_and_cannot_set_one(studio):
    project = quick_of(studio)
    db = studio.app.state.db
    item(studio, project, "draft1", shot=1)
    assert approval.states_text(db, project) == ""   # all Draft: not a word added
    item(studio, project, "a", shot=2, state="approved")
    changes = item(studio, project, "b", shot=3, state="changes")
    with as_everyone():
        db.run("UPDATE generations SET approval_note = 'Warmer   light' WHERE id = ?", (changes,))
    item(studio, project, "c", shot=None, state="review", board="Styles")
    told = approval.states_text(db, project)
    lines = told.splitlines()
    assert lines[1].startswith("- Shot 2 image #") and lines[1].endswith(": Approved")
    assert lines[2].endswith(": Changes requested (note below)") and lines[3].endswith('"c": Ready for review')
    assert '<external source="review notes">\n#{}: Warmer light\n</external>'.format(changes) in told   # people's words: data
    assert "use each shot's approved take (#id above)" in told
    assert "only people approve or unlock" in told and "draft1" not in told
    assert told in workspace.boards_text(studio.app.state, me(studio), project)
    # the agent has no tool that sets a state: only a person's request does (PUT /api/library/{id}/state)
    names = set(agent_tools.TOOLS)
    assert not any("approv" in n for n in names)   # (state_* are the run's state, not an item's)
    import inspect
    assert "set_state" not in inspect.getsource(workspace) and "set_state" not in inspect.getsource(agent_tools)


def test_the_states_told_stop_at_sixty_lines(studio):
    project = quick_of(studio)
    for n in range(1, 71):
        item(studio, project, "s{}".format(n), shot=n, state="approved")
    told = approval.states_text(studio.app.state.db, project).splitlines()
    assert sum(1 for line in told if line.startswith("- Shot ")) == 60 and "- and 10 more" in told


def test_the_added_words_for_forty_shots_stay_small(studio):
    project = quick_of(studio)
    for n in range(1, 41):
        item(studio, project, "s{}".format(n), shot=n, state=("approved", "review", "changes")[n % 3])
    with as_everyone():
        studio.app.state.db.run("UPDATE generations SET approval_note = 'The light is too cold; warm it up' WHERE approval = 'changes'")
    told = approval.states_text(studio.app.state.db, project)
    assert len(told) / 4 < 900   # about 4 characters a token: well under 900 tokens for 40 shots, all not Draft
    print("\n57B: 40 shots, all not Draft: {} characters, about {} tokens".format(len(told), round(len(told) / 4)))
