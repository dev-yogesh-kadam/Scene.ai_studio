"""Task 50: checks that compare. The agent's own review compares a result with its references and the shot before,
a product is checked against its reference, and the user answers a clear problem (keep it, make it again, or use the
result as the new reference). No model and no render server: the frames and the model's answer are given."""

import json

import pytest

from orgs_help import add_guest, into_quick
from scene import aftercare, kit, review, shot_check
from scene.db import as_everyone
from test_agent_review import FAILED, PASSED, made, model_says
from conftest import a_job
from test_api import register
from test_sharing import BOB, CAT, as_, setup

pytestmark = pytest.mark.usefixtures("in_quick")

PRODUCT_WRONG = {"checks": [{"check": "product", "level": "major", "note": "The cap is silver, not black."},
                            {"check": "who", "level": "fine", "note": "fine"}],
                 "problem": "The cap is silver. The approved product has a black cap.",
                 "fix": {"prompt": "The steel bottle with its black cap.", "start_from_previous": False, "why": "the cap"}}


def entry(client, owner_id, project, name, tag, always=True):
    state = client.app.state
    with as_everyone():
        return kit.add(state.db, state.assets_dir / str(owner_id), owner_id, project, b"\x89PNG" + name.encode() * 8,
                       name.lower().replace(" ", "_") + ".png", "image", name, tag, always=always)


def planned(client, item, **settings):
    """The item as a step the agent planned (a shot id), with these settings besides."""
    db = client.app.state.db
    with as_everyone():
        now = json.loads(db.one("SELECT settings FROM generations WHERE id = ?", (item,))["settings"])
        now.update({"shot": {"id": "s{}".format(item), "take": 1}}, **settings)
        db.run("UPDATE generations SET settings = ? WHERE id = ?", (json.dumps(now), item))


def row(client, item):
    with as_everyone():
        return dict(client.app.state.db.one("SELECT * FROM generations WHERE id = ?", (item,)))


def tool(client, user_id, project, call):
    """The agent's "review" tool, as _planning's review_it calls it."""
    said = []
    answer = client.portal.call(shot_check.review_tool, client.app.state, {"id": user_id}, project, call, None,
                                lambda glyph, text, kind="note": said.append(text))
    return answer, said


def counting(monkeypatch, client, answer):
    seen = {"calls": 0}
    model_says(monkeypatch, client, answer, seen)
    real = client.app.state.agent.review

    async def counted(*a, **k):
        seen["calls"] += 1
        return await real(*a, **k)
    monkeypatch.setattr(client.app.state.agent, "review", counted)
    return seen


# ---------------------------------------------------------------- Part 1: the agent's review compares

def test_the_agent_review_is_given_the_references_and_the_last_frame_of_the_shot_before(client, monkeypatch):
    me = register(client)
    before = into_quick(client, made(client, me["id"], "Lane"))
    shot = into_quick(client, made(client, me["id"], "Walk home"))
    module = row(client, shot)["project_id"]
    meera = entry(client, me["id"], module, "Meera", "character", always=False)
    bottle = entry(client, me["id"], module, "Steel bottle", "prop")   # always on: counts as used
    planned(client, shot, review_refs=[{"asset": meera}], parent=before, continues=before)
    seen = counting(monkeypatch, client, PASSED)
    answer, said = tool(client, me["id"], module, {"item": shot})
    assert seen["labels"] == ["reference, a character: Meera", "reference, a product or prop: Steel bottle",
                              "the last frame of the shot before", "the result at 0.5 s", "the result at 2.0 s"]
    assert answer.startswith("Passed the review") and said == ["Checked “Walk home”"]
    kept = review.load(row(client, shot))
    assert kept["compared"] == [{"asset": meera, "name": "Meera", "type": "character"},
                                {"asset": bottle, "name": "Steel bottle", "type": "prop"}] and kept["previous"] == before
    # asked again with nothing changed: the verdict kept is given again, free
    assert tool(client, me["id"], module, {"item": shot})[0] == answer and seen["calls"] == 1
    # "fresh", or a prompt changed since: checked again
    tool(client, me["id"], module, {"item": shot, "fresh": True})
    assert seen["calls"] == 2
    planned(client, shot, prompt="The girl runs home.")
    tool(client, me["id"], module, {"item": shot})
    assert seen["calls"] == 3


def test_a_shot_with_no_references_and_no_shot_before_is_checked_as_before(client, monkeypatch):
    me = register(client)
    shot = into_quick(client, made(client, me["id"], "Walk home"))
    seen = counting(monkeypatch, client, PASSED)
    answer, _ = tool(client, me["id"], row(client, shot)["project_id"], {"item": shot})
    assert seen["labels"] == ["the result at 0.5 s", "the result at 2.0 s"] and seen["prompt"] == "The girl walks home in the rain."
    assert answer.startswith("Passed the review")
    # a retake's "parent" is the failed take, never the shot before
    retake = into_quick(client, made(client, me["id"], "Walk home · retake"))
    planned(client, retake, parent=shot)
    with as_everyone():
        settings = json.loads(row(client, retake)["settings"])
        settings["shot"]["take"] = 2
        client.app.state.db.run("UPDATE generations SET settings = ? WHERE id = ?", (json.dumps(settings), retake))
    tool(client, me["id"], row(client, retake)["project_id"], {"item": retake})
    assert "the last frame of the shot before" not in seen["labels"]


def test_the_tool_uses_the_background_verdict_and_does_not_pay_for_a_second(client, monkeypatch):
    me = register(client)
    shot = into_quick(client, made(client, me["id"], "Walk home", kind="image"))   # the background checks pictures only
    module = row(client, shot)["project_id"]
    entry(client, me["id"], module, "Meera", "character")
    planned(client, shot)
    seen = counting(monkeypatch, client, FAILED)
    job = {"id": "j50", "user_id": me["id"], "settings": json.loads(row(client, shot)["settings"]), "project_id": module,
           "seconds_requested": None, "org_id": None}
    a_job(client.app.state.db, "j50", me["id"], "video/@seedance_2_5")
    with as_everyone():
        client.app.state.db.run("UPDATE generations SET job_id = 'j50' WHERE id = ?", (shot,))
    assert client.portal.call(aftercare.after, client.app.state, job, 0)["by"] == "auto"
    answer, _ = tool(client, me["id"], module, {"item": shot})
    assert seen["calls"] == 1 and answer.startswith("Failed the review (not answered by the user yet)")


def test_in_a_shared_project_a_reference_is_read_from_its_owners_folder(client, monkeypatch):
    """Bob, a creator in Ada's film, made a shot with Ada's NeuralCore entry: its file is in Ada's folder. Cat, a
    viewer, answers nothing. An entry of another module is never used."""
    _, film = setup(client)
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": BOB["email"], "role": "creator"}]})
    add_guest(client, film, CAT, "viewer")
    ada_id = client.get("/api/auth/me").json()["id"]
    bottle = entry(client, ada_id, film, "Steel bottle", "prop")
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    elsewhere = entry(client, ada_id, other, "Old bottle", "prop", always=False)
    as_(client, BOB)
    bob_id = client.get("/api/auth/me").json()["id"]
    shot = made(client, bob_id, "Bottle on the table", kind="image")
    with as_everyone():
        client.app.state.db.run("UPDATE generations SET project_id = ? WHERE id = ?", (film, shot))
    planned(client, shot, review_refs=[{"asset": elsewhere}])
    assert shot_check.comparable(client.app.state, bob_id, film, row(client, shot))   # Ada's always-on bottle
    found = shot_check.references(client.app.state, bob_id, film, row(client, shot))
    assert [(f["name"], f["path"].parent.name) for f in found] == [("Steel bottle", str(ada_id))]
    seen = counting(monkeypatch, client, PRODUCT_WRONG)
    answer, _ = tool(client, bob_id, film, {"item": shot})
    assert seen["labels"][0] == "reference, a product or prop: Steel bottle"
    kept = review.load(row(client, shot))
    assert kept["passed"] is False and kept["compared"][0]["asset"] == bottle and "black cap" in answer
    # Bob reviews a shot Ada made in her film: the verdict is kept on Ada's row, her file read from her folder
    ada_shot = made(client, ada_id, "Ada's bottle", kind="image")
    with as_everyone():
        client.app.state.db.run("UPDATE generations SET project_id = ? WHERE id = ?", (film, ada_shot))
    tool(client, bob_id, film, {"item": ada_shot})
    assert seen["calls"] == 2 and review.load(row(client, ada_shot))["passed"] is False
    # Cat, a viewer, sees the note but answers nothing
    as_(client, CAT)
    assert client.post("/api/agent/review/answer", json={"item": shot, "answer": "keep"}).status_code in (403, 404)
    assert client.post("/api/agent/review/reference", json={"item": shot, "asset": bottle}).status_code in (403, 404)
    # Bob may: he keeps it, and the agent is told not to raise it again
    as_(client, BOB)
    kept = client.post("/api/agent/review/answer", json={"item": shot, "answer": "keep"}).json()["verdict"]
    assert kept["answer"]["word"] == "keep" and "do not raise it again" in review.summary(kept)


# ---------------------------------------------------------------- Part 2: a product check

def test_with_no_product_reference_the_product_check_is_fine(client, monkeypatch):
    me = register(client)
    shot = into_quick(client, made(client, me["id"], "Walk home"))
    entry(client, me["id"], row(client, shot)["project_id"], "Meera", "character")
    counting(monkeypatch, client, PRODUCT_WRONG)   # the model says the product is wrong, with nothing to compare it with
    answer, _ = tool(client, me["id"], row(client, shot)["project_id"], {"item": shot})
    kept = review.load(row(client, shot))
    assert kept["passed"] is True and kept["problem"] == "" and answer.startswith("Passed the review")
    assert {"check": "product", "level": "fine", "note": review.NO_PRODUCT} in kept["checks"]


def test_a_product_check_is_kept_and_a_verdict_with_five_checks_still_opens():
    assert "product" in review.CHECKS and len(review.CHECKS) == 6
    found = review.verdict_from(PRODUCT_WRONG)
    assert found["passed"] is False and found["checks"][0]["check"] == "product"
    assert review.word(found) == "Clear problem"
    old = {"passed": True, "problem": "", "fix": {}, "at": 1, "checks": [
        {"check": c, "level": "minor" if c == "clean" else "fine", "note": "x"} for c in ("who", "what", "clean", "coherence", "continuity")]}
    assert review.load({"review": json.dumps(old)}) == old and review.word(old) == "Small issue"
    assert review.summary(old) == "Passed the review (minor: x)"
    assert review.word({"passed": True, "checks": [{"check": "who", "level": "fine"}]}) == "Looks right" and review.word(None) == ""
    assert set(review.WORDS.values()) == {"Looks right", "Small issue", "Clear problem"}


def test_the_agent_is_told_the_product_check_and_its_words():
    from scene import agent, agent_tools
    assert "\"product\"" in agent.REVIEW and "no product reference" in agent.REVIEW and "Make six checks" in agent.REVIEW
    assert "product" in agent_tools.TOOLS["review"][0] and "fresh" in agent_tools.TOOLS["review"][1]["properties"]


# ---------------------------------------------------------------- Part 4: what the user does with a clear problem

def failed_shot(client, monkeypatch, kind="image"):
    me = register(client)
    shot = into_quick(client, made(client, me["id"], "Bottle", kind=kind))
    module = row(client, shot)["project_id"]
    bottle = entry(client, me["id"], module, "Steel bottle", "prop")
    counting(monkeypatch, client, PRODUCT_WRONG)
    tool(client, me["id"], module, {"item": shot})
    return me, shot, module, bottle


def test_keep_it_is_kept_and_an_answer_needs_a_failed_verdict(client, monkeypatch):
    me, shot, module, _ = failed_shot(client, monkeypatch)
    assert client.post("/api/agent/review/answer", json={"item": shot, "answer": "nope"}).status_code == 400
    kept = client.post("/api/agent/review/answer", json={"item": shot, "answer": "keep"}).json()["verdict"]
    assert kept["answer"]["word"] == "keep" and kept["answer"]["by"] == me["id"]
    assert review.load(row(client, shot))["answer"]["word"] == "keep"
    fine = into_quick(client, made(client, me["id"], "Fine"))
    assert client.post("/api/agent/review/answer", json={"item": fine, "answer": "keep"}).status_code == 409
    assert client.post("/api/agent/review/answer", json={"item": 99999, "answer": "keep"}).status_code == 404


def test_use_as_new_reference_keeps_the_old_picture(client, monkeypatch):
    me, shot, module, bottle = failed_shot(client, monkeypatch)
    state = client.app.state
    with as_everyone():
        old = dict(state.db.one("SELECT * FROM assets WHERE id = ?", (bottle,)))
    other = entry(client, me["id"], module, "Meera", "character", always=False)   # not what it was compared with
    assert client.post("/api/agent/review/reference", json={"item": shot, "asset": other}).status_code == 409
    done = client.post("/api/agent/review/reference", json={"item": shot, "asset": bottle}).json()
    assert done["entry"] == bottle and done["verdict"]["answer"]["word"] == "reference"
    with as_everyone():
        now = dict(state.db.one("SELECT * FROM assets WHERE id = ?", (bottle,)))
        earlier = dict(state.db.one("SELECT * FROM assets WHERE id = ?", (done["earlier"],)))
    assert now["made_from"] == shot and now["filename"] != old["filename"] and (state.assets_dir / str(me["id"]) / now["filename"]).is_file()
    assert earlier["filename"] == old["filename"] and earlier["name"] == "Steel bottle (earlier)" and not earlier["always"]
    assert (state.assets_dir / str(me["id"]) / old["filename"]).is_file()   # never lost
    assert "new reference" in review.summary(done["verdict"])


def test_a_clip_does_not_become_a_reference_picture(client, monkeypatch):
    _, shot, _, bottle = failed_shot(client, monkeypatch, kind="video")
    refused = client.post("/api/agent/review/reference", json={"item": shot, "asset": bottle})
    assert refused.status_code == 409 and "Only a picture" in refused.json()["detail"]


def test_continues_is_kept_only_for_a_shot_of_the_same_module(client):
    """A retake of a chained shot keeps the shot before (its parent is the failed take); a shot of another module or
    an id nobody may open is dropped."""
    from test_api import post_job
    me = register(client)
    lane = into_quick(client, made(client, me["id"], "Lane"))
    module = row(client, lane)["project_id"]
    film = client.post("/api/projects", json={"name": "Film"}).json()["id"]
    elsewhere = made(client, me["id"], "Elsewhere")
    with as_everyone():
        client.app.state.db.run("UPDATE generations SET project_id = ? WHERE id = ?", (film, elsewhere))

    def kept(before):
        job = post_job(client, continues=before, project_id=module)
        assert job.status_code == 200, job.text
        with as_everyone():
            return json.loads(client.app.state.db.one("SELECT settings FROM jobs WHERE id = ?", (job.json()["id"],))["settings"]).get("continues")
    assert kept(lane) == lane
    assert kept(elsewhere) is None and kept(99999) is None and kept("x") is None


def test_a_note_is_answered_once(client, monkeypatch):
    me, shot, module, bottle = failed_shot(client, monkeypatch)
    assert client.post("/api/agent/review/answer", json={"item": shot, "answer": "keep"}).status_code == 200
    assert client.post("/api/agent/review/answer", json={"item": shot, "answer": "retake"}).status_code == 409
    assert client.post("/api/agent/review/reference", json={"item": shot, "asset": bottle}).status_code == 409


def test_the_references_a_shot_is_compared_with_come_first(client, monkeypatch):
    me = register(client)
    shot = into_quick(client, made(client, me["id"], "Bottle", kind="image"))
    module = row(client, shot)["project_id"]
    styles = [entry(client, me["id"], module, "Style {}".format(n), "style", always=False) for n in range(3)]
    bottle = entry(client, me["id"], module, "Steel bottle", "prop")
    planned(client, shot, review_refs=[{"asset": a} for a in styles])
    found = shot_check.references(client.app.state, me["id"], module, row(client, shot))
    assert found[0]["asset"] == bottle and len(found) == review.MAX_REFERENCES
    assert shot_check.comparable(client.app.state, me["id"], module, row(client, shot))


def test_use_as_new_reference_keeps_what_the_entry_says(client, monkeypatch):
    me, shot, module, bottle = failed_shot(client, monkeypatch)
    with as_everyone():
        client.app.state.db.run("UPDATE assets SET about = 'A steel bottle with a black cap', facts = '{\"_taken\": 1}' WHERE id = ?", (bottle,))
    assert client.post("/api/agent/review/reference", json={"item": shot, "asset": bottle}).status_code == 200
    with as_everyone():
        now = dict(client.app.state.db.one("SELECT about, facts FROM assets WHERE id = ?", (bottle,)))
    assert now["about"] == "A steel bottle with a black cap" and now["facts"]
