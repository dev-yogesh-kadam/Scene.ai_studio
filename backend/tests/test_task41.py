"""Task 41 (docs/tasks/2026-12-25/38-price-shown-and-no-double-charge.md): the price shown is the price paid, and one
press of Generate is one job.

Part 2: a page sends the credits it showed as `max_credits`; a higher price is refused (409, X-Scene-Confirm:
price-changed, {"detail", "credits"}) with nothing made, charged or stored. Part 3: a page sends its id of one press
as `submission`; the same id again is answered with the first job ("repeated": true), also when both arrive at the
same moment (the unique index jobs_submission_once, inside JobManager.add's transaction). Neither is stored in the
job's settings. Every test ends with the money check of Task 5: each organization's balance is the sum of its events.

Nothing is rendered: the queue is paused (the jobs stay waiting), and no paid model is called."""

import json
import threading

import pytest

from orgs_help import org_balance
from scene.db import as_everyone
from scene.references import REFERENCES, reference_name
from test_api import JOB, PROMPT, register
from test_org_credits import money_check

SUB = "3f1c2a7e-0b5d-4c1e-9a77-5d2c0e8b1a01"
PNG = b"\x89PNG\r\n\x1a\n" + b"task41" * 8
BOB = {"name": "Bob", "email": "bob@example.com", "password": "correct horse 2"}


@pytest.fixture
def studio(client):
    """The test studio with its queue paused: what is added stays waiting, nothing is made."""
    client.app.state.jobs.pause(True)
    yield client
    money_check(client)   # Task 5: still holds after each of these


def post(client, files=None, **extra):
    return client.post("/api/jobs", data={"settings": json.dumps({**JOB, **extra})}, files=files)


def db(client):
    return client.app.state.db


def jobs(client):
    with as_everyone():
        return db(client).all("SELECT id, user_id, settings, submission, cost FROM jobs ORDER BY created")


def charges(client):
    with as_everyone():
        return db(client).all("SELECT job_id, amount FROM credit_events WHERE reason = 'generation' ORDER BY id")


# ---------------------------------------------------------------- Part 2: never more than was shown


def test_a_price_higher_than_shown_is_refused_and_nothing_is_made_charged_or_stored(studio):
    register(studio)
    before = org_balance(studio)
    project = studio.post("/api/projects", json={"name": "Rain"}).json()["id"]
    refused = post(studio, max_credits=99, project_id=project, submission=SUB,
                   files={"ref:ref_1": ("face.png", PNG, "image/png")})   # it costs 100 (5 s at 20 a second)
    assert refused.status_code == 409
    assert refused.headers["X-Scene-Confirm"] == "price-changed"
    assert refused.json() == {"detail": "The price is now 10 credits. It was 9.9.", "credits": 100}
    assert jobs(studio) == [] and charges(studio) == [] and org_balance(studio) == before
    # no file kept: not as a reference, not as the person's upload, not in the project's NeuralCore
    assert not studio.app.state.storage.exists(REFERENCES, reference_name("face.png", PNG))
    with as_everyone():
        assert db(studio).one("SELECT COUNT(*) AS n FROM uploads")["n"] == 0
        assert db(studio).one("SELECT COUNT(*) AS n FROM assets")["n"] == 0


def test_an_equal_or_lower_price_goes_through_and_none_shown_works_as_before(studio):
    register(studio)
    for shown in (100, 250, None):
        made = post(studio, **({"max_credits": shown} if shown is not None else {}))
        assert made.status_code == 200, made.text
        assert made.json()["credits"] == 100 and "repeated" not in made.json()
    assert len(jobs(studio)) == 3 and [c["amount"] for c in charges(studio)] == [-100, -100, -100]
    # neither is kept in the job's settings
    for job in jobs(studio):
        settings = json.loads(job["settings"])
        assert "max_credits" not in settings and "submission" not in settings and job["submission"] == ""


def test_a_shown_price_that_is_not_a_number_is_ignored(studio):
    register(studio)
    for shown in ("5", True, -1, None):
        assert post(studio, max_credits=shown).status_code == 200


# ---------------------------------------------------------------- Part 3: one submission, one job


def test_the_same_submission_twice_in_a_row_is_one_job_and_one_charge(studio):
    register(studio)
    first = post(studio, submission=SUB, max_credits=100)
    again = post(studio, submission=SUB, max_credits=100)
    assert first.status_code == again.status_code == 200, again.text
    assert again.json() == {"id": first.json()["id"], "credits": 100, "repeated": True}
    assert [j["id"] for j in jobs(studio)] == [first.json()["id"]] and jobs(studio)[0]["submission"] == SUB
    assert [c["job_id"] for c in charges(studio)] == [first.json()["id"]]
    assert "submission" not in json.loads(jobs(studio)[0]["settings"])


def test_a_repeat_stores_nothing_again(studio):
    register(studio)
    project = studio.post("/api/projects", json={"name": "Rain"}).json()["id"]
    files = {"ref:ref_1": ("face.png", PNG, "image/png")}
    first = post(studio, submission=SUB, project_id=project, files=files).json()
    with as_everyone():
        assert db(studio).one("SELECT COUNT(*) AS n FROM assets")["n"] == 1   # kept once, in the project's NeuralCore
        db(studio).run("DELETE FROM uploads")
    again = post(studio, submission=SUB, project_id=project, files=files).json()
    assert again["id"] == first["id"] and again["repeated"] is True
    with as_everyone():   # answered before anything was kept again
        assert db(studio).one("SELECT COUNT(*) AS n FROM uploads")["n"] == 0
        assert db(studio).one("SELECT COUNT(*) AS n FROM assets")["n"] == 1


def test_two_at_the_same_moment_make_one_job_and_one_charge(studio):
    """Both pass the first look (no job has the submission yet) and meet in JobManager.add: the unique index lets one
    through; the other's insert fails inside its transaction, its charge goes with it, and it gets the first's answer."""
    register(studio)
    manager = studio.app.state.jobs
    together = threading.Barrier(2, timeout=20)
    add = manager.add

    def meeting(*args, **kwargs):
        together.wait()   # both requests are in add before either writes
        return add(*args, **kwargs)
    manager.add = meeting
    answers = [None, None]

    def send(n):
        answers[n] = post(studio, submission=SUB, max_credits=100)
    threads = [threading.Thread(target=send, args=(n,)) for n in range(2)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
    finally:
        manager.add = add
    assert all(a is not None and a.status_code == 200 for a in answers), [a and a.text for a in answers]
    ids = {a.json()["id"] for a in answers}
    assert len(ids) == 1 and [j["id"] for j in jobs(studio)] == list(ids)
    assert sorted(bool(a.json().get("repeated")) for a in answers) == [False, True]
    assert [c["amount"] for c in charges(studio)] == [-100]
    assert org_balance(studio) == 400


def test_the_unique_index_stops_a_second_add_and_undoes_its_charge(studio):
    """JobManager.add itself, for any caller: the second add with the submission raises Repeated with the first job."""
    from scene.jobs import Repeated
    me = register(studio)
    first = post(studio, submission=SUB).json()
    manager = studio.app.state.jobs
    with as_everyone():
        row = db(studio).one("SELECT project_id, org_id FROM jobs WHERE id = ?", (first["id"],))
    payer = studio.app.state.credits.payer_for({"id": me["id"]}, row["project_id"])
    before = org_balance(studio)
    with pytest.raises(Repeated) as stopped:
        manager.add(me["id"], "again", JOB["workflow"], {"workflow": JOB["workflow"]}, "", None, 100, row["project_id"], 5,
                    payer=payer, submission=SUB)
    assert stopped.value.job_id == first["id"]
    assert org_balance(studio) == before and len(jobs(studio)) == 1 and len(charges(studio)) == 1


def test_another_person_with_the_same_id_gets_their_own_job(studio):
    register(studio)
    mine = post(studio, submission=SUB).json()
    studio.post("/api/auth/logout")
    studio.app.state.settings.signups_per_day = 0
    register(studio, **BOB)
    theirs = post(studio, submission=SUB)
    assert theirs.status_code == 200 and theirs.json()["id"] != mine["id"] and "repeated" not in theirs.json()
    assert len(jobs(studio)) == 2 and len(charges(studio)) == 2


def test_a_submission_whose_first_try_was_refused_can_be_used_again(studio):
    register(studio)
    assert post(studio, submission=SUB, max_credits=50).status_code == 409   # the price question
    assert post(studio, submission=SUB, values={PROMPT: ""}).status_code == 400   # refused with a reason
    made = post(studio, submission=SUB, max_credits=100)
    assert made.status_code == 200 and "repeated" not in made.json()
    assert len(jobs(studio)) == 1 and len(charges(studio)) == 1


def test_the_same_submission_for_another_model_or_project_is_refused(studio):
    register(studio)
    first = post(studio, submission=SUB).json()
    other_model = post(studio, submission=SUB, workflow="image/@nano_banana_pro")
    assert other_model.status_code == 409 and "already sent" in other_model.json()["detail"]
    project = studio.post("/api/projects", json={"name": "Elsewhere"}).json()["id"]
    other_place = post(studio, submission=SUB, project_id=project)
    assert other_place.status_code == 409
    assert [j["id"] for j in jobs(studio)] == [first["id"]] and len(charges(studio)) == 1


def test_a_submission_that_is_not_an_id_is_ignored(studio):
    register(studio)
    for bad in ("short", "x" * 65, "<script>", 12345678):
        assert post(studio, submission=bad).status_code == 200
    assert all(j["submission"] == "" for j in jobs(studio)) and len(jobs(studio)) == 4


# ---------------------------------------------------------------- the other routes: run again, motion graphics


def test_run_again_takes_the_shown_price_and_the_submission(studio):
    register(studio)
    job = post(studio).json()["id"]
    assert studio.delete("/api/jobs/" + job).status_code == 200   # cancelled while waiting: its credits come back
    retry = "/api/jobs/{}/retry".format(job)
    refused = studio.post(retry, json={"max_credits": 10})
    assert refused.status_code == 409 and refused.headers["X-Scene-Confirm"] == "price-changed"
    assert refused.json()["credits"] == 100
    first = studio.post(retry, json={"submission": SUB, "max_credits": 100}).json()
    again = studio.post(retry, json={"submission": SUB, "max_credits": 100}).json()
    assert again == {"id": first["id"], "credits": 100, "repeated": True}
    assert studio.post(retry).status_code == 200   # with no body, as before
    with as_everyone():
        assert db(studio).one("SELECT COUNT(*) AS n FROM jobs WHERE submission = ?", (SUB,))["n"] == 1


def test_motion_graphics_take_the_shown_price_and_the_submission(studio):
    register(studio)
    project = studio.post("/api/projects", json={"name": "Titles"}).json()["id"]
    body = {"template": "title_card", "values": {"title": "Chapter one", "seconds": 5}, "project_id": project}
    price = studio.post("/api/motion/estimate", json=body).json()["credits"]
    assert price > 0
    refused = studio.post("/api/motion/render", json={**body, "max_credits": price - 1})
    assert refused.status_code == 409 and refused.json()["credits"] == price
    assert jobs(studio) == []
    first = studio.post("/api/motion/render", json={**body, "max_credits": price, "submission": SUB}).json()
    again = studio.post("/api/motion/render", json={**body, "max_credits": price, "submission": SUB}).json()
    assert again["job"] == first["job"] and again["repeated"] is True and again["credits"] == price
    assert len(jobs(studio)) == 1 and len(charges(studio)) == 1


# ---------------------------------------------------------------- a plan's steps: unaffected


@pytest.mark.usefixtures("in_quick")
def test_a_plans_steps_are_unaffected(studio):
    """A plan's step is already reserved and approved: a submission or a shown price in its settings means nothing
    there (two steps with the same one are both made, a shown 0 refuses nothing), and is not stored."""
    register(studio)
    settings = {"workflow": "image/@nano_banana_pro", "values": {"2:value": "A lighthouse"}, "submission": SUB, "max_credits": 0}
    steps = [{"name": n, "kind": "image", "settings": dict(settings, name=n)} for n in ("one", "two")]
    plan = studio.post("/api/agent/plans", json={"steps": steps, "tab": "agent"}).json()
    assert plan["total"] > 0
    before = org_balance(studio)
    studio.post("/api/agent/plans/{}/approve".format(plan["id"]), json={"shown": plan["total"]})
    import time
    until = time.time() + 20
    while time.time() < until and len(jobs(studio)) < 2:
        time.sleep(0.05)
    made = jobs(studio)
    assert len(made) == 2 and all(j["submission"] == "" for j in made)
    assert all("submission" not in json.loads(j["settings"]) and "max_credits" not in json.loads(j["settings"]) for j in made)
    assert org_balance(studio) == before - plan["total"]   # the reservation, once


# ---------------------------------------------------------------- review fixes


def test_a_made_job_always_answers_with_its_id_even_when_its_neuralcore_copy_fails(studio, monkeypatch):
    """The NeuralCore copy runs after the job is made and charged: any failure there is logged, never a 500 (the page
    would drop the press, and Generate again would charge a second job)."""
    from scene import memory

    def broken(*args, **kwargs):
        raise ValueError("the copy broke")
    monkeypatch.setattr(memory, "keep_upload", broken)
    register(studio)
    project = studio.post("/api/projects", json={"name": "Rain"}).json()["id"]
    made = post(studio, submission=SUB, project_id=project, files={"ref:ref_1": ("face.png", PNG, "image/png")})
    assert made.status_code == 200, made.text
    assert [j["id"] for j in jobs(studio)] == [made.json()["id"]] and len(charges(studio)) == 1


def test_the_same_submission_with_other_settings_or_another_file_is_refused(studio):
    register(studio)
    project = studio.post("/api/projects", json={"name": "Rain"}).json()["id"]
    files = lambda data: {"ref:ref_1": ("face.png", data, "image/png")}   # noqa: E731
    first = post(studio, submission=SUB, project_id=project, files=files(PNG))
    assert first.status_code == 200
    other_words = post(studio, submission=SUB, project_id=project, values={PROMPT: "She runs."}, files=files(PNG))
    assert other_words.status_code == 409 and "other settings" in other_words.json()["detail"]
    other_file = post(studio, submission=SUB, project_id=project, files=files(PNG + b"another face"))
    assert other_file.status_code == 409   # the same name, another picture
    same = post(studio, submission=SUB, project_id=project, files=files(PNG))
    assert same.status_code == 200 and same.json() == {"id": first.json()["id"], "credits": 100, "repeated": True}
    assert len(jobs(studio)) == 1 and len(charges(studio)) == 1
    with as_everyone():
        assert len(db(studio).one("SELECT submission_hash FROM jobs")["submission_hash"]) == 64


def test_the_same_video_always_gives_the_same_last_frame_reference(studio, monkeypatch):
    """A press sent again makes the start frame a reference again: even if ffmpeg's bytes differ, it is the same file
    (else the resend would be taken for other settings: 409, and the next press a second job)."""
    from orgs_help import into_quick
    from scene import media
    from scene.api import library
    me = register(studio)
    item = into_quick(studio, db(studio).run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, seconds, size, created) "
        "VALUES (?, 'video/x', 'video', 'Walk', 'walk.mp4', '', '{}', '{}', 5, 1, 1)", (me["id"],)))
    folder = studio.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "walk.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"walk" * 16)
    made = []

    async def last_frame(path, target):
        made.append(path)
        target.write_bytes(PNG + str(len(made)).encode())   # other bytes on every run, as an encoder may give
        return target
    monkeypatch.setattr(media, "last_frame", last_frame)
    monkeypatch.setattr(library, "_LAST_FRAMES", {})
    first = studio.post("/api/library/%d/reference?kind=image" % item).json()
    again = studio.post("/api/library/%d/reference?kind=image" % item).json()
    assert first["comfy_name"] == again["comfy_name"] and len(made) == 1
    (folder / "walk.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"run!" * 16)   # another video: its own frame
    other = studio.post("/api/library/%d/reference?kind=image" % item).json()
    assert other["comfy_name"] != first["comfy_name"] and len(made) == 2
