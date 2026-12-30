"""Task 45, Part 3: the models' queue looks (jobs.JobManager._look). A look goes through the waiting jobs in queue order
page by page (LOOK_AHEAD at a time, up to LOOK_MOST), equal jobs share one answer within a look (Look), and after a
start it goes on down the list; it begins again from the top only after a wake (a slot freed, a job added, a cancel).
The order stays QUEUE_ORDER: nothing overtakes a job that could run. Played with a stand-in router and a stand-in run of
each job (`_work`), on the test database."""

import asyncio
import time

import pytest

from scene import jobs as jobs_mod
from scene.jobs import JobManager

BASE = time.time() - 10000


class Router:
    """The router's part the queue uses (providers/router.py): keys by model, each with room for `allowed` jobs."""

    def __init__(self, models):
        self.models = models   # model -> [(key id, provider id, provider kind, allowed)]
        self.running = {}
        self.picks = []

    def candidates(self, model_id):
        return [{"provider": {"id": p, "kind": kind, "name": "Provider {}".format(p), "priority": 0},
                 "key": {"id": k, "max_concurrent": n, "priority": 0}, "model": {"model_id": model_id}}
                for k, p, kind, n in self.models.get(model_id, ())]

    def allowed(self, key):
        return key["max_concurrent"]

    def busy(self, key_id):
        return len(self.running.get(key_id) or ())

    def pick(self, model_id, skip_keys=(), skip_providers=()):
        self.picks.append(model_id)
        every = self.candidates(model_id)
        if not every:
            return None, "No key can make {}.".format(model_id)
        free = [c for c in every if c["provider"]["id"] not in skip_providers and c["key"]["id"] not in skip_keys
                and self.busy(c["key"]["id"]) < self.allowed(c["key"])]
        return (free[0] if free else None), ""

    def take(self, choice, job_id):
        self.running.setdefault(choice["key"]["id"], set()).add(job_id)

    def release(self, choice, job_id):
        self.running.get(choice["key"]["id"], set()).discard(job_id)


@pytest.fixture
def queue(database, tmp_path, monkeypatch):
    db = database
    user = db.run("INSERT INTO users (email, name, password_hash, created) VALUES ('q@example.com', 'Q', 'x', ?)", (time.time(),))
    manager = JobManager(db, None, None, None, lambda *a, **k: None, tmp_path)
    manager.router = Router({"a": [("ka", 1, "openrouter", 1)], "b": [("kb", 2, "openrouter", 1)],
                             "c": [("kc1", 3, "openrouter", 1), ("kc2", 4, "openrouter", 1)]})
    manager.worked = []   # (job id, why it can't be made or "") in the order the jobs started

    async def work(job, local):   # the job's run: recorded, its key held (as while it is being made)
        manager.worked.append((job["id"], job.get("unplaced", "")))
    monkeypatch.setattr(manager, "_work", work)
    manager.user = user
    manager.made = 0

    def add(model, count=1, priority=0, **cols):
        """Queue `count` jobs of `model`, each asked for after the ones before. Returns their ids."""
        ids = []
        with db.transaction():
            for _ in range(count):
                manager.made += 1
                job_id = "j{:05d}".format(manager.made)
                db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, priority, project_id, org_id) "
                       "VALUES (?, ?, ?, ?, 'video', '{}', 'queued', ?, ?, ?, ?)",
                       (job_id, user, job_id, "video/@" + model, BASE + manager.made, priority, cols.get("project_id"), cols.get("org_id")))
                ids.append(job_id)
        return ids
    manager.add_jobs = add
    return manager


def look(manager):
    async def once():
        return await manager._look(manager.woken)
    return asyncio.run(once())


def started(manager):
    return [job_id for job_id, _ in manager.worked]


def test_a_job_for_a_free_key_behind_250_waiting_on_a_full_key_starts(queue):
    queue.router.running["ka"] = {"busy"}   # model a's one key is full
    waiting = queue.add_jobs("a", 250)
    free = queue.add_jobs("b")
    count, soon, capped = look(queue)
    assert started(queue) == free and count == 1 and not capped
    assert queue.router.picks.count("a") == 1   # the 250 equal jobs asked the router once
    states = {r["status"] for r in queue.db.all("SELECT status FROM jobs WHERE id IN ({})".format(", ".join("?" * len(waiting))), waiting)}
    assert states == {"queued"}


def test_fifty_equal_jobs_ask_pick_and_blocked_providers_once_in_a_look(queue, monkeypatch):
    queue.router.running["ka"] = {"busy"}
    queue.add_jobs("a", 50)
    asked = []
    real = queue.blocked_providers

    async def blocked(job, model_id):
        asked.append(job["id"])
        return await real(job, model_id)
    monkeypatch.setattr(queue, "blocked_providers", blocked)
    look(queue)
    assert queue.router.picks == ["a"] and len(asked) == 1 and started(queue) == []
    look(queue)   # the next look asks afresh
    assert queue.router.picks == ["a", "a"] and len(asked) == 2


def test_two_keys_with_room_take_two_jobs_in_order_and_the_look_goes_on_not_back(queue, monkeypatch):
    first, second, third = queue.add_jobs("c", 3)
    reads = []
    real = queue.db.aall

    async def counted(sql, params=()):
        if "status = 'queued'" in sql:
            reads.append(sql)
        return await real(sql, params)
    monkeypatch.setattr(queue.db, "aall", counted)
    count, _, _ = look(queue)
    assert started(queue) == [first, second] and count == 2
    assert len(reads) == 1   # after each start it went on down the list: the waiting jobs were read once
    assert queue.db.one("SELECT status FROM jobs WHERE id = ?", (third,))["status"] == "queued"
    # after the start the model's answer is asked again: c was picked for each of the three
    assert queue.router.picks.count("c") == 3


def test_what_was_put_first_goes_first(queue):
    early = queue.add_jobs("a")
    late = queue.add_jobs("a", priority=1)
    look(queue)
    assert started(queue) == late
    assert queue.db.one("SELECT status FROM jobs WHERE id = ?", (early[0],))["status"] == "queued"


def test_a_plans_next_shot_keeps_its_place(queue):
    """While a plan queues its next shot (self.ahead: its place), the jobs asked for after that place wait a moment;
    those before it, and what was put first, do not."""
    queue.router.models["c"] = [("kc1", 3, "openrouter", 20)]
    before = queue.add_jobs("c", 2)
    after = queue.add_jobs("c", 2)
    first = queue.add_jobs("c", priority=1)
    queue.ahead = lambda: BASE + 2.5   # between the second and the third
    count, soon, _ = look(queue)
    assert started(queue) == first + before and soon == 1
    queue.ahead = lambda: None
    look(queue)
    assert started(queue) == first + before + after


def test_a_model_choice_changed_while_jobs_wait_is_read_at_the_next_look(queue, monkeypatch):
    queue.router.running["ka"] = {"busy"}
    org = {"id": 7, "ref": "ORG7", "name": "Wait team", "model_source": "both"}
    monkeypatch.setattr(queue, "model_org", lambda project_id, org_id=None: org)
    job = queue.add_jobs("a", 3, org_id=None)
    look(queue)
    assert started(queue) == []   # Both: they wait for the full key
    org["model_source"] = "comfyui"   # changed while they wait: model a has only a paid provider
    look(queue)
    assert started(queue) == job   # each fails at once, saying why
    assert {why for _, why in queue.worked} == {"This model isn't available in Wait team. Choose another one."}


def test_a_job_cancelled_during_the_look_is_never_run_and_the_look_begins_again(queue, monkeypatch):
    queue.router.models["c"] = [("kc1", 3, "openrouter", 5)]
    gone, kept = queue.add_jobs("c", 2)
    real = queue._place

    async def place(job, look=None):
        found = await real(job, look)
        if job["id"] == gone:   # cancelled after the look read it, before it was taken (JobManager.remove)
            queue.db.run("UPDATE jobs SET status = 'cancelled' WHERE id = ?", (gone,))
        return found
    monkeypatch.setattr(queue, "_place", place)
    count, _, _ = look(queue)
    assert started(queue) == [] and queue.router.busy("kc1") == 0   # its key was let go, and the look stopped
    look(queue)
    assert started(queue) == [kept]
    assert queue.db.one("SELECT status FROM jobs WHERE id = ?", (gone,))["status"] == "cancelled"


def test_a_look_stops_at_its_most_and_says_so(queue, monkeypatch):
    monkeypatch.setattr(jobs_mod, "LOOK_AHEAD", 5)
    monkeypatch.setattr(jobs_mod, "LOOK_MOST", 10)
    queue.router.running["ka"] = {"busy"}
    queue.add_jobs("a", 12)
    behind = queue.add_jobs("b")
    count, _, capped = look(queue)
    assert started(queue) == [] and capped   # the job for the free key is past the most one look goes through
    queue.router.running["ka"] = set()
    queue.db.run("UPDATE jobs SET priority = 1 WHERE id = ?", (behind[0],))
    look(queue)
    assert started(queue)[:2] == [behind[0], "j00001"]


def test_paused_renders_wait_and_start_on_resume(queue):
    queue.db.set_setting("queue_paused", "1")
    job = queue.add_jobs("b")

    async def run():
        queue.loop = asyncio.get_running_loop()   # as when the studio starts: a wake from a thread reaches it
        worker = asyncio.ensure_future(queue._place_renders())
        try:
            await asyncio.sleep(0.4)
            assert started(queue) == []
            await asyncio.to_thread(queue.pause, False)
            until = time.time() + 5
            while not started(queue) and time.time() < until:
                await asyncio.sleep(0.05)
        finally:
            worker.cancel()
    asyncio.run(run())
    assert started(queue) == job


def _waking_at(queue, monkeypatch, job_id, edit):
    """The look's `_place` wakes the queue as it reaches job `job_id`: as a render slot freed would, or (`edit`) as an
    edit that ended does. Returns the list of the jobs it was asked about."""
    real = queue._place
    asked = []

    async def place(job, look=None):
        asked.append(job["id"])
        if job["id"] == job_id:
            queue._woke(edit=edit)
        return await real(job, look)
    monkeypatch.setattr(queue, "_place", place)
    return asked


def test_a_render_slot_freed_during_a_look_makes_it_begin_again_from_the_top(queue, monkeypatch):
    queue.router.running["ka"] = {"busy"}
    jobs = queue.add_jobs("a", 4)
    asked = _waking_at(queue, monkeypatch, jobs[1], edit=False)
    look(queue)
    assert asked == jobs[:2]   # it stopped there: the worker looks again from the top


def test_an_edit_that_ends_during_a_look_does_not_make_it_begin_again(queue, monkeypatch):
    queue.router.running["ka"] = {"busy"}
    jobs = queue.add_jobs("a", 4)
    asked = _waking_at(queue, monkeypatch, jobs[1], edit=True)
    look(queue)
    assert asked == jobs   # it went on to the end
    assert queue.edits_woken == 1


def test_a_paid_job_sent_before_goes_back_to_its_key_whatever_the_look_knows(queue, monkeypatch):
    """A paid job that was sent before (a restart) skips the shared answers: neither the blocked providers' answer nor
    "no room" of the jobs before it holds it back; it takes its own key when that has room."""
    import json as _json

    async def blocked(job, model_id):   # the organization may not use provider 4 (kc2's)
        return ({4}, "")
    monkeypatch.setattr(queue, "blocked_providers", blocked)
    queue.router.running["kc1"] = {"busy"}   # the only key the others may use is full: "no room" for model c
    waiting = queue.add_jobs("c")
    sent = queue.add_jobs("c")
    queue.db.run("UPDATE jobs SET provider = ? WHERE id = ?",
                 (_json.dumps({"paid": True, "sent": True, "key_id": "kc2"}), sent[0]))
    picks = []
    real_pick = queue.router.pick
    queue.router.pick = lambda *a, **k: (picks.append(a[0]), real_pick(*a, **k))[1]
    look(queue)
    assert started(queue) == sent and picks == ["c"]   # the router was asked once, for the job not sent before
    assert queue.db.one("SELECT status FROM jobs WHERE id = ?", (waiting[0],))["status"] == "queued"
    assert queue.router.busy("kc2") == 1
