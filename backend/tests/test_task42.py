"""Task 42 (docs/tasks/2026-12-25/39-agent-stop-summary.md): the agent's Stop, on the server, says what happened to
every shot.

POST /api/agent/stop {"plans", "jobs"}: the plans go to "stopping" first (no step is queued after that: JobManager.add
asks again with the plan's row locked), then their waiting and running jobs and the jobs named are cancelled through
JobManager.remove without confirm. A paid clip already sent is never let go: it is made, charged and filed. The
answer has one entry per step (name, job, outcome, credits), the credits read from the refunds written or the job's
price. Every test ends with the money check of Task 5: each organization's balance is the sum of its events.

Nothing is rendered: a stand-in files a picture (or waits, or is never placed, as a test says). No paid model is
called: a "sent" clip is a job whose provider note says it was sent."""

import asyncio
import json
import threading
import time

import pytest

from orgs_help import org_balance, user_id
from scene import jobs as jobs_mod
from scene.db import as_everyone, offload
from test_org_credits import money_check
from test_orgs import team
from test_sharing import BOB, as_
from test_api import ADMIN

pytestmark = pytest.mark.usefixtures("in_quick")

USER = {"name": "Ada", "email": "ada@example.com", "password": "correct horse"}
IMAGE = "image/@nano_banana_pro"   # a picture model of the test provider (studio_models.py)
PROMPT = "2:value"
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c4944415408d763f8cfc0f0"
                    "1f0005000201e5270ddb0000000049454e44ae426082")


@pytest.fixture
def studio(client, monkeypatch):
    """The studio with a stand-in render: it files a picture, or waits for the test (client.hold), first marking the
    job as sent to a paid provider (client.sent), and stops when cancelled while it waited, as a worker does. A job
    named in client.unplaced is never given a key: it stays waiting."""
    manager = client.app.state.jobs
    client.hold, client.sent, client.unplaced, client.started = {}, set(), set(), []

    async def render(job):
        client.started.append(job["name"])
        if job["name"] in client.sent:
            note = json.dumps({"paid": True, "sent": True})
            await manager.db.arun("UPDATE jobs SET provider = ? WHERE id = ?", (note, job["id"]))
        if job["name"] in client.hold:
            await client.hold[job["name"]].wait()
        if job["name"] not in client.sent and (manager.live.get(job["id"]) or {}).get("cancel"):
            raise jobs_mod.Cancelled()
        folder, stem = await offload(manager._target, job)
        target = folder / (stem + ".png")
        target.write_bytes(PNG)
        await offload(manager._record, job, "image", target, {})

    place = manager._place

    async def placed(job, look=None):
        if job["name"] in client.unplaced:
            return None, ""
        return await place(job, look)

    monkeypatch.setattr(manager, "_run", render)
    monkeypatch.setattr(manager, "_place", placed)
    from scene.api import library

    async def reference(store, filename, data, db=None, user_id=None):
        return "ref_" + filename
    monkeypatch.setattr(library, "keep_reference", reference)
    client.post("/api/auth/register", json=USER)
    client.post("/api/orgs", json={"name": "Stop team"})
    yield client
    for event in list(client.hold.values()):   # nothing left waiting after the test
        client.portal.call(event.set)
    money_check(client)


def step(name, **extra):
    return {"name": name, "kind": "image", "settings": {"workflow": IMAGE, "name": name, "values": {PROMPT: "A lighthouse"}}, **extra}


def hold(client, name):
    async def make():
        return asyncio.Event()
    client.hold[name] = client.portal.call(make)
    return lambda: client.portal.call(client.hold[name].set)


def until(check, seconds=20, what="it"):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError("waited too long for " + what)


def db(client):
    return client.app.state.db


def job_of(client, name):
    with as_everyone():
        return db(client).one("SELECT * FROM jobs WHERE name = ? ORDER BY created DESC LIMIT 1", (name,))


def plan(client, steps):
    made = client.post("/api/agent/plans", json={"steps": steps, "tab": "agent"}).json()
    assert client.post("/api/agent/plans/{}/approve".format(made["id"])).status_code == 200
    return made


def ended(client, plan_id):
    return until(lambda: client.get("/api/agent/plans/{}".format(plan_id)).json()["state"] in ("stopped", "failed", "done"),
                 what="the plan to end")


def refunds(client):
    with as_everyone():
        return db(client).one("SELECT COALESCE(SUM(amount), 0) AS n FROM credit_events WHERE reason = 'refund'")["n"]


def by_name(answer):
    return {e["name"]: (e["outcome"], e["credits"]) for e in answer["entries"]}


# ---------------------------------------------------------------- one entry per shot


def test_a_plan_of_six_steps_one_in_each_state(studio):
    releases = {name: hold(studio, name) for name in ("local", "sent", "broken")}
    studio.sent.add("sent")
    studio.unplaced.add("waits")
    steps = [step("ready"), step("waits"), step("local"), step("sent"), step("broken"),
             step("later", after={"step": 2, "slot": "first_frame"})]   # starts on "local": never queued
    before = org_balance(studio)
    made = plan(studio, steps)
    price = made["total"] // 6
    until(lambda: job_of(studio, "ready") and job_of(studio, "ready")["status"] == "done", what="the first shot")
    until(lambda: {"local", "sent", "broken"} <= set(studio.started) and job_of(studio, "sent")["provider"], what="three running")
    until(lambda: studio.get("/api/agent/plans/{}".format(made["id"])).json()["steps"][5]["waiting"], what="the last to wait")
    assert job_of(studio, "waits")["status"] == "queued"
    manager = studio.app.state.jobs
    remove = manager.remove

    def broken(user, job_id, confirm=False):
        if job_id == job_of(studio, "broken")["id"]:
            raise RuntimeError("The queue did not answer.")
        return remove(user, job_id, confirm)
    manager.remove = broken
    try:
        answer = studio.post("/api/agent/stop", json={"plans": [made["id"]], "jobs": []})
    finally:
        manager.remove = remove
    assert answer.status_code == 200, answer.text
    stopped = answer.json()
    assert [e["name"] for e in stopped["entries"]] == ["ready", "waits", "local", "sent", "broken", "later"]
    assert by_name(stopped) == {"ready": ("ready", price), "waits": ("cancelled", price), "local": ("stopping", price),
                                "sent": ("sent", price), "broken": ("not_stopped", price), "later": ("not_started", 0)}
    assert next(e for e in stopped["entries"] if e["name"] == "broken")["reason"] == "The queue did not answer."
    assert stopped["charged"] == price and stopped["open"] is True
    assert stopped["returned"] == refunds(studio) == price   # the waiting shot's refund, written; the rest comes later
    assert stopped["plans"] == [{"id": made["id"], "state": "stopping", "returned": 0, "pending": True}]
    # the clip already sent is not let go: still in the list, not hidden, not refunded
    sent = job_of(studio, "sent")
    assert sent["hidden"] == 0 and sent["status"] == "running" and sent["credits_refunded"] == 0
    assert sent["id"] in [j["id"] for j in studio.get("/api/jobs").json()["jobs"]]
    for release in releases.values():
        release()
    assert ended(studio, made["id"])
    final = studio.post("/api/agent/stop/report", json={"plans": [made["id"]], "jobs": [], "at": stopped["at"]}).json()
    assert by_name(final) == {"ready": ("ready", price), "waits": ("cancelled", price), "local": ("cancelled", price),
                              "sent": ("ready", price), "broken": ("ready", price), "later": ("not_started", 0)}
    assert final["plans"][0]["returned"] == price and final["plans"][0]["pending"] is False and final["open"] is False
    # the credits returned are the refund events, and balance and events agree (money_check after the test)
    assert final["returned"] == refunds(studio) == 3 * price
    assert org_balance(studio) == before - 3 * price
    assert job_of(studio, "sent")["credits_consumed"] == price   # the clip sent was made and charged, and filed
    with as_everyone():
        assert db(studio).one("SELECT COUNT(*) AS n FROM generations g JOIN jobs j ON j.id = g.job_id WHERE j.name = 'sent'")["n"] == 1
    assert job_of(studio, "later") is None


def test_a_retake_named_is_cancelled_and_a_finished_job_is_left_on_the_list(studio):
    studio.app.state.jobs.pause(True)
    project = studio.post("/api/projects", json={"name": "Rain"}).json()["id"]
    form = {"workflow": IMAGE, "name": "retake", "values": {PROMPT: "A lighthouse"}, "project_id": project}
    job = studio.post("/api/jobs", data={"settings": json.dumps(form)}).json()
    answer = studio.post("/api/agent/stop", json={"plans": [], "jobs": [job["id"]]}).json()
    assert by_name(answer) == {"retake": ("cancelled", job["credits"])} and answer["returned"] == job["credits"] == refunds(studio)
    again = studio.post("/api/agent/stop", json={"plans": [], "jobs": [job["id"]]}).json()
    assert by_name(again) == by_name(answer) and refunds(studio) == job["credits"]   # twice: the same answer, once
    assert job_of(studio, "retake")["hidden"] == 0   # a Stop never takes an ended job off the list
    studio.app.state.jobs.pause(False)


# ---------------------------------------------------------------- the moment a step is queued


def test_a_stop_while_a_step_is_on_its_way_to_the_queue_queues_nothing(studio, monkeypatch):
    manager = studio.app.state.jobs
    entered, go = threading.Event(), threading.Event()
    add = manager.add

    def gated(*args, **kwargs):
        if args[1] == "gate":
            entered.set()
            assert go.wait(20)
        return add(*args, **kwargs)
    monkeypatch.setattr(manager, "add", gated)
    before = org_balance(studio)
    made = plan(studio, [step("gate")])
    assert entered.wait(20)
    answer = studio.post("/api/agent/stop", json={"plans": [made["id"]], "jobs": []}).json()
    assert by_name(answer) == {"gate": ("not_started", 0)}
    go.set()
    assert ended(studio, made["id"])
    assert job_of(studio, "gate") is None   # refused inside add: no job, no charge after the stop
    assert org_balance(studio) == before
    final = studio.post("/api/agent/stop/report", json={"plans": [made["id"]], "jobs": [], "at": answer["at"]}).json()
    assert final["returned"] == made["total"] == refunds(studio)


def test_a_stop_while_a_step_is_inside_its_queueing_waits_for_it_and_cancels_it(studio, monkeypatch):
    studio.unplaced.add("inside")   # once queued it waits: the stop finds it waiting
    credits = studio.app.state.credits
    entered, go = threading.Event(), threading.Event()
    charge = credits.charge

    def gated(payer, amount, reason, job_id=None, **kwargs):
        if job_id is not None:   # the step's charge: inside JobManager.add's transaction, the plan's row locked
            entered.set()
            assert go.wait(20)
        return charge(payer, amount, reason, job_id=job_id, **kwargs)
    monkeypatch.setattr(credits, "charge", gated)
    before = org_balance(studio)
    made = plan(studio, [step("inside")])
    assert entered.wait(20)
    answers = []
    stopper = threading.Thread(target=lambda: answers.append(
        studio.post("/api/agent/stop", json={"plans": [made["id"]], "jobs": []}).json()))
    stopper.start()
    stopper.join(1.0)
    assert stopper.is_alive()   # the stop waits for the step being queued, never passes it
    go.set()
    stopper.join(20)
    price = made["total"]
    assert by_name(answers[0]) == {"inside": ("cancelled", price)}
    assert job_of(studio, "inside")["status"] == "cancelled"
    assert ended(studio, made["id"])
    assert org_balance(studio) == before and refunds(studio) == price


def test_two_stops_at_once_return_the_credits_once_and_say_the_same(studio):
    studio.unplaced.update({"one", "two"})
    made = plan(studio, [step("one"), step("two")])
    until(lambda: job_of(studio, "one") and job_of(studio, "two"), what="both queued")
    answers, start = [], threading.Barrier(2)

    def stop():
        start.wait()
        answers.append(studio.post("/api/agent/stop", json={"plans": [made["id"]], "jobs": [job_of(studio, "one")["id"]]}).json())
    threads = [threading.Thread(target=stop) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    price = made["total"] // 2
    assert by_name(answers[0]) == by_name(answers[1]) == {"one": ("cancelled", price), "two": ("cancelled", price)}
    with as_everyone():
        assert db(studio).one("SELECT COUNT(*) AS n FROM credit_events WHERE reason = 'refund' AND job_id IS NOT NULL")["n"] == 2
    assert ended(studio, made["id"])
    assert refunds(studio) == made["total"]


# ---------------------------------------------------------------- whose


def test_someone_elses_plan_or_job_is_not_found_and_nothing_stops(studio):
    studio.unplaced.add("mine")
    made = plan(studio, [step("mine")])
    until(lambda: job_of(studio, "mine"), what="queued")
    job = job_of(studio, "mine")["id"]
    studio.post("/api/auth/logout")
    studio.post("/api/auth/register", json={"name": "Bob", "email": "bob@example.com", "password": "another one"})
    for body in ({"plans": [made["id"]], "jobs": []}, {"plans": [], "jobs": [job]}):
        assert studio.post("/api/agent/stop", json=body).status_code == 404
        assert studio.post("/api/agent/stop/report", json=body).status_code == 404
    assert job_of(studio, "mine")["status"] == "queued"
    with as_everyone():
        assert db(studio).one("SELECT state FROM agent_plans WHERE id = ?", (made["id"],))["state"] == "running"
    as_(studio, USER)
    studio.post("/api/agent/stop", json={"plans": [made["id"]], "jobs": []})
    assert ended(studio, made["id"])


def test_what_is_sent_is_checked(studio):
    for body in ({"plans": "1"}, {"plans": [True]}, {"jobs": [5]}, {"jobs": ["x" * 65]}, {"plans": list(range(51))}):
        assert studio.post("/api/agent/stop", json=body).status_code == 400, body
    assert studio.post("/api/agent/stop/report", json={"plans": [], "jobs": [], "at": "now"}).status_code == 400


def test_someone_removed_from_the_organization_gets_404_as_delete_job_gives(client):
    north, _, film = team(client)
    bob = user_id(client, BOB["email"])
    with as_everyone():
        running = db(client).run("INSERT INTO agent_plans (user_id, project_id, tab, name, steps, progress, state, created) "
                                 "VALUES (?, ?, 't2', 'p', '[]', '[]', 'running', ?)", (bob, film, time.time()))
        db(client).run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, project_id) "
                       "VALUES ('bobjob', ?, 'x', 'image/x', 'image', '{}', 'queued', ?, ?)", (bob, time.time(), film))
    as_(client, ADMIN)
    assert client.delete("/api/orgs/{}/members/{}".format(north, bob)).status_code == 200
    as_(client, BOB)
    assert client.delete("/api/jobs/bobjob").status_code == 404
    assert client.post("/api/agent/stop", json={"plans": [], "jobs": ["bobjob"]}).status_code == 404
    assert client.post("/api/agent/stop", json={"plans": [running], "jobs": []}).status_code == 404
    with as_everyone():
        assert db(client).one("SELECT status FROM jobs WHERE id = 'bobjob'")["status"] == "queued"
    money_check(client)


def test_the_directors_stop_uses_the_same_server_stop(studio, monkeypatch):
    """A production's Stop (api/director.py control "stop") stops its modules' plans; the route then cancels their
    shots through the same stop as the agent's, and answers what happened to each."""
    from scene.api import director
    studio.unplaced.add("scene one")
    made = plan(studio, [step("scene one")])
    until(lambda: job_of(studio, "scene one"), what="queued")

    def control(state, user, project, body):   # the production's own bookkeeping is test_director.py's
        state.plans.stop(user, made["id"])
        return [made["id"]] if body.get("action") == "stop" else []
    monkeypatch.setattr(director, "control", control)
    answer = studio.post("/api/director/1/control", json={"id": 1, "action": "stop"}).json()
    assert by_name(answer["stop"]) == {"scene one": ("cancelled", made["total"])}
    assert job_of(studio, "scene one")["status"] == "cancelled"
    assert studio.post("/api/director/1/control", json={"id": 1, "action": "pause"}).json() == {"ok": True}
    assert ended(studio, made["id"])


# ---------------------------------------------------------------- review fixes


def test_returned_counts_only_refunds_since_the_stop_and_a_later_stop_can_count_from_the_first(studio):
    studio.app.state.jobs.pause(True)
    form = {"workflow": IMAGE, "name": "early", "values": {PROMPT: "A lighthouse"}}
    job = studio.post("/api/jobs", data={"settings": json.dumps(form)}).json()
    first = studio.post("/api/agent/stop", json={"plans": [], "jobs": [job["id"]]}).json()
    assert first["returned"] == job["credits"] and first["entries"][0]["returned"] == job["credits"]
    time.sleep(1.2)
    later = studio.post("/api/agent/stop", json={"plans": [], "jobs": [job["id"]]}).json()
    assert by_name(later) == {"early": ("cancelled", job["credits"])}
    assert later["returned"] == 0   # refunded before this Stop: not "returned" by it
    again = studio.post("/api/agent/stop", json={"plans": [], "jobs": [job["id"]], "since": first["at"]}).json()
    assert again["at"] == first["at"] and again["returned"] == job["credits"] == refunds(studio)
    future = studio.post("/api/agent/stop", json={"plans": [], "jobs": [job["id"]], "since": time.time() + 999}).json()
    assert future["at"] <= time.time() and future["returned"] == 0   # never a time after now
    studio.app.state.jobs.pause(False)


def test_the_directors_late_plan_is_stopped_with_its_shots_after_the_transaction(studio, monkeypatch):
    from scene.api import director
    studio.unplaced.add("late shot")
    made = plan(studio, [step("late shot")])
    until(lambda: job_of(studio, "late shot"), what="queued")
    me = db(studio).one("SELECT id FROM users WHERE email = ?", (USER["email"],))["id"]

    def finished(state, uid, rid, task, changes):   # the production was stopped before this module's plan started
        state.plans.stop({"id": uid}, made["id"])
        return made["id"]
    monkeypatch.setattr(director, "_finish", finished)
    director.finish(studio.app.state, me, 1, {"plan": made["id"]}, {"status": "running"})
    assert job_of(studio, "late shot")["status"] == "cancelled"
    assert ended(studio, made["id"])
    assert refunds(studio) == made["total"]


def test_a_plans_unused_reservation_is_read_again_under_the_lock(studio, monkeypatch):
    studio.unplaced.add("only")
    made = plan(studio, [step("only")])
    until(lambda: job_of(studio, "only"), what="queued")
    runner, credits = studio.app.state.plans, studio.app.state.credits
    original = credits.original
    with as_everyone():
        db(studio).run("UPDATE agent_plans SET reserved_left = 300 WHERE id = ?", (made["id"],))
        db(studio).run("UPDATE organizations SET credits = credits - 300")
        db(studio).run("INSERT INTO credit_events (user_id, amount, reason, created, org_id, plan_id, note) "
                       "SELECT m.user_id, -300, 'generation', to_timestamp(?), o.id, ?, 'Reserved for plan test' "
                       "FROM organizations o JOIN organization_members m ON m.org_id = o.id", (time.time(), made["id"]))

    def meanwhile(job_id=None, plan_id=None):   # a step charged between _finish's first look and its lock
        db(studio).run("UPDATE agent_plans SET reserved_left = 100 WHERE id = ?", (made["id"],))
        db(studio).run("UPDATE organizations SET credits = credits + 200")
        db(studio).run("INSERT INTO credit_events (user_id, amount, reason, created, org_id) SELECT m.user_id, 200, 'admin grant', "
                       "to_timestamp(?), o.id FROM organizations o JOIN organization_members m ON m.org_id = o.id", (time.time(),))
        return original(job_id=job_id, plan_id=plan_id)
    monkeypatch.setattr(credits, "original", meanwhile)
    before = refunds(studio)
    runner._finish(made["id"], "stopped")
    assert refunds(studio) - before == 100   # what was left under the lock, not the 300 read before it
    monkeypatch.setattr(credits, "original", original)
    studio.post("/api/agent/stop", json={"plans": [made["id"]], "jobs": []})


def test_stop_and_its_report_are_rate_limited(studio):
    codes = [studio.post("/api/agent/stop", json={"plans": [], "jobs": []}).status_code for _ in range(61)]
    assert codes[:60] == [200] * 60 and codes[60] == 429
    codes = [studio.post("/api/agent/stop/report", json={"plans": [], "jobs": []}).status_code for _ in range(121)]
    assert codes[:120] == [200] * 120 and codes[120] == 429
