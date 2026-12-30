"""Task 56 (53-where-the-time-went.md): where a generation's time went. Each job records its steps (jobs.steps,
job_steps.py) as they end; the console's job panel shows them with "Not recorded" for what nothing explains, the Jobs
list its slowest step (a column, a filter, the CSV's columns). Played with the tests' fake model provider
(fake_models.py) and a fake clock that moves only when the fake provider, edit or test says: every second of a job is
then accounted for, so the steps must add up to its total exactly."""

import asyncio
import csv
import io
import json
import time as real_time

import pytest

from scene import edits, job_steps, jobs as jobs_mod, media
from scene.db import as_everyone
from scene.jobs import JobManager
from scene.job_steps import (DOWNLOAD, FINISHING, MAKING, NOT_RECORDED, PREPARING, PROVIDER, PROVIDER_MAKING,
                             PROVIDER_QUEUE, THUMBNAIL, WAIT)
from scene.providers import base as provider_base
from test_api import ADMIN, JOB, console, post_job, register


# ---------------------------------------------------------------- the fake clock and the fake provider's times

class Clock:
    def __init__(self):
        self.t = round(real_time.time())

    def time(self):
        return self.t

    def __getattr__(self, name):   # everything else of the time module as it is (strftime, sleep, monotonic)
        return getattr(real_time, name)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(jobs_mod, "time", c)
    monkeypatch.setattr(job_steps, "time", c)
    return c


def timed(fake, clock, start=2, poll=10, fetch=3, upload=1, polls=3):
    """The fake provider's calls take these seconds on the fake clock; a job answers `polls` looks: queued at its
    start, running, then done (so the provider step splits in two)."""
    fake.polls = polls
    calls = {"start": fake.start, "status": fake.status, "fetch_output": fake.fetch_output, "upload": fake.upload}

    def slow(name, seconds):
        async def call(*args, **kwargs):
            clock.t += seconds
            return await calls[name](*args, **kwargs)
        return call
    fake.start, fake.status = slow("start", start), slow("status", poll)
    fake.fetch_output, fake.upload = slow("fetch_output", fetch), slow("upload", upload)
    return calls


@pytest.fixture
def studio(client, clock, monkeypatch):
    """A studio with Ada signed in (a Studio admin, her organization funded), the fake provider timed, thumbnails made
    at once (no ffmpeg), and a re-queue after "not ready" without the 20 s wait."""
    register(client)
    timed(client.provider, clock)

    async def poster(path):
        await asyncio.sleep(0)
    monkeypatch.setattr(media, "make_poster_soon", poster)
    monkeypatch.setattr(jobs_mod, "NOT_READY_WAIT", 0)
    client.clock = clock
    return client


def run_job(client, wait=5, recorded=True, **extra):
    """Queue a job while the queue is paused, let `wait` seconds pass, start the queue, and wait for it to end and its
    record to be written. Returns the job's row."""
    manager = client.app.state.jobs
    manager.pause(True)
    response = post_job(client, **extra)
    assert response.status_code == 200, response.text
    job_id = response.json()["id"]
    client.clock.t += wait
    manager.pause(False)
    return ended(client, job_id, recorded=recorded)


def ended(client, job_id, seconds=20, recorded=True):
    """The job's row once it has ended and its record is written (its last step closed, its thumbnails done).
    `recorded=False`: a job whose record could not be written."""
    db = client.app.state.db
    stop = real_time.monotonic() + seconds
    while real_time.monotonic() < stop:
        with as_everyone():
            row = db.one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        rows = job_steps.parse(row["steps"]) or []
        settled = all(r.get("end") is not None or r.get("outcome") for r in rows)
        if row["status"] not in ("queued", "running") and (rows or row["started"] is None or not recorded) and settled:
            real_time.sleep(0.1)   # a last write may be on its way
            with as_everyone():
                return db.one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        real_time.sleep(0.05)
    raise AssertionError("job {} did not end: {}".format(job_id, row))


def shown(row):
    return job_steps.timeline(row)


def names(row):
    return [(r["step"], r.get("clip"), r.get("try")) for r in shown(row)["rows"]]


def adds_up(row):
    """The rows add up to the total within a tenth of a second (the "Not recorded" rows included: they are shown)."""
    found = shown(row)
    assert abs(sum(r["seconds"] for r in found["rows"] if r["seconds"] is not None) - found["total"]) <= 0.1
    return found


def seconds(row):
    return {r["step"]: r["seconds"] for r in shown(row)["rows"]}


# ---------------------------------------------------------------- jobs made by a provider

def test_a_normal_job_records_each_step_and_they_add_up_to_its_total(studio):
    row = run_job(studio)
    assert row["status"] == "done"
    assert names(row) == [(WAIT, None, None), (PREPARING, None, None), (PROVIDER_QUEUE, None, None),
                          (PROVIDER_MAKING, None, None), (DOWNLOAD, None, None), (FINISHING, None, None)]
    found = adds_up(row)
    assert found["recorded"] == found["total"] == 40   # nothing unexplained: no "Not recorded" row
    assert seconds(row) == {WAIT: 5, PREPARING: 0, PROVIDER_QUEUE: 12, PROVIDER_MAKING: 20, DOWNLOAD: 3, FINISHING: 0}
    longest = [r["step"] for r in found["rows"] if r.get("longest")]
    assert longest == [PROVIDER_MAKING] and row["slowest_step"] == PROVIDER_MAKING
    assert [r["step"] for r in found["background"]] == [THUMBNAIL] and found["background"][0]["seconds"] is not None
    assert all(r["step"] != NOT_RECORDED for r in found["rows"])
    # Studio never sees the record: its list of jobs has the progress count only (a number), never the steps' list
    mine = next(j for j in studio.get("/api/jobs").json()["jobs"] if j["id"] == row["id"])
    assert isinstance(mine["steps"], int) and isinstance(mine["step"], int) and "slowest_step" not in mine
    assert WAIT not in json.dumps(mine)


def test_a_job_with_references_prepares_by_uploading_them(studio):
    png = b"\x89PNG\r\n\x1a\n"
    manager = studio.app.state.jobs
    manager.pause(True)
    files = {"ref:4:image": ("first.png", png + b"first", "image/png"), "ref:5:image": ("last.png", png + b"last", "image/png")}
    job_id = studio.post("/api/jobs", data={"settings": json.dumps(JOB)}, files=files).json()["id"]
    manager.pause(False)
    row = ended(studio, job_id)
    assert row["status"] == "done"
    assert seconds(row)[PREPARING] == 2   # two uploads of a second each
    assert adds_up(row)["recorded"] == 37


def test_a_chain_of_three_clips_has_provider_and_download_per_clip(studio, monkeypatch):
    async def last_frame(video, target):
        target.write_bytes(b"\x89PNG\r\n\x1a\n frame")
        return target

    async def join(parts, target):
        studio.clock.t += 4
        target.write_bytes(b"".join(p.read_bytes() for p in parts))
    monkeypatch.setattr(media, "last_frame", last_frame)
    monkeypatch.setattr(media, "join", join)
    row = run_job(studio, clips=3)
    assert row["status"] == "done", row["error"]
    steps = names(row)
    for clip in (1, 2, 3):
        assert (PREPARING, clip, None) in steps and (PROVIDER_QUEUE, clip, None) in steps
        assert (PROVIDER_MAKING, clip, None) in steps and (DOWNLOAD, clip, None) in steps
    assert steps[-1] == (FINISHING, None, None) and seconds(row)[FINISHING] == 4   # joining the clips
    found = adds_up(row)
    assert found["recorded"] == found["total"] == 5 + 3 * (2 + 30 + 3) + 2 + 4   # clips 2 and 3 upload their first frame
    assert job_steps.lengths(row)[DOWNLOAD] == 9


def test_a_filter_retry_is_a_try_of_its_own_with_the_reason(studio):
    fake, status = studio.provider, studio.provider.status
    flagged = []

    async def once_flagged(key, ref):
        if not flagged:
            flagged.append(ref)
            studio.clock.t += 10
            return {"id": ref, "status": "failed",
                    "error": {"code": "content_filter", "message": "The generated video was flagged by the content filter."}}
        return await status(key, ref)
    fake.status = once_flagged
    row = run_job(studio)
    assert row["status"] == "done", row["error"]
    rows = shown(row)["rows"]
    failed = [r for r in rows if r.get("outcome") == "failed"]
    assert len(failed) == 1 and "flagged" in failed[0]["said"]
    second = next(r for r in rows if r.get("try") == 2)
    assert second["step"] == PREPARING and second["why"].startswith("Flagged by the content filter: trying again as it was")
    assert [r["step"] for r in rows if r.get("try") == 2] == [PREPARING, PROVIDER_QUEUE, PROVIDER_MAKING, DOWNLOAD, FINISHING]
    assert adds_up(row)["recorded"] == 5 + 12 + 32 + 3   # the flagged try: sent (2 s) and answered failed (10 s)


def test_another_key_after_a_failure_is_a_try_of_its_own(studio):
    from fake_models import KIND
    from scene.providers import registry
    db, fake = studio.app.state.db, studio.provider
    provider = db.one("SELECT id FROM providers WHERE kind = ?", (KIND,))["id"]
    fake.live.add("fk_live_second0002")
    key = registry.add_key(db, provider, "fk_live_second0002", "second", status="ok", info={"key": {"mode": "live", "max_concurrent": 4}})
    registry.save_models(db, provider, key, fake.offered)
    studio.app.state.router.forget()
    start, refused = fake.start, []

    async def first_refused(key_text, *args):
        if not refused:
            refused.append(key_text)
            studio.clock.t += 1
            raise provider_base.KeyProblem("Too many jobs at once.", "rate_limited", 30, "", "rate_limited")
        return await start(key_text, *args)
    fake.start = first_refused
    row = run_job(studio)
    assert row["status"] == "done", row["error"]
    rows = shown(row)["rows"]
    assert [(r["step"], r.get("try"), r.get("outcome")) for r in rows[:3]] == [
        (WAIT, None, None), (PREPARING, None, None), (PROVIDER, None, "failed")]
    assert rows[2]["said"] == "Too many jobs at once." and rows[2]["seconds"] == 1
    assert rows[3]["step"] == PREPARING and rows[3]["try"] == 2 and "Too many jobs at once." in rows[3]["why"]
    adds_up(row)


def test_a_provider_that_was_not_ready_puts_the_job_back_with_a_new_wait(studio):
    fake, start, said = studio.provider, studio.provider.start, []

    async def not_ready(key_text, *args):
        if not said:
            said.append(1)
            raise provider_base.RequestProblem("references_registering", "", "references_registering")
        return await start(key_text, *args)
    fake.start = not_ready
    row = run_job(studio)
    assert row["status"] == "done", row["error"]
    steps = [(r["step"], r.get("try")) for r in shown(row)["rows"]]
    assert steps[:4] == [(WAIT, None), (PREPARING, None), (PROVIDER, None), (WAIT, None)]
    wait_again = shown(row)["rows"][3]
    assert "not ready" in wait_again["why"]
    assert steps[4] == (PREPARING, 2)
    adds_up(row)


# ---------------------------------------------------------------- a cancel and a failure in each step

def cancel_now(client):
    for live in client.app.state.jobs.live.values():
        live["cancel"] = True


def test_a_cancel_while_waiting_shows_the_whole_time_as_the_wait(studio):
    manager = studio.app.state.jobs
    manager.pause(True)
    job_id = post_job(studio).json()["id"]
    studio.clock.t += 7
    assert studio.delete("/api/jobs/" + job_id).status_code == 200
    manager.pause(False)
    with as_everyone():
        row = studio.app.state.db.one("SELECT * FROM jobs WHERE id = ?", (job_id,))
    assert row["status"] == "cancelled" and not row["steps"]
    found = job_steps.timeline(row, since=row["created"] - 1)
    assert [(r["step"], r.get("outcome")) for r in found["rows"]] == [(WAIT, "cancelled")]
    assert job_steps.timeline(row) is None   # without knowing when recording began, nothing is guessed


def test_a_cancel_while_preparing_is_seen_at_the_provider(studio):
    fake, upload = studio.provider, studio.provider.upload

    async def cancelling(*args, **kwargs):
        cancel_now(studio)
        return await upload(*args, **kwargs)
    fake.upload = cancelling
    manager = studio.app.state.jobs
    manager.pause(True)
    files = {"ref:4:image": ("first.png", b"\x89PNG\r\n\x1a\nfirst", "image/png")}
    job_id = studio.post("/api/jobs", data={"settings": json.dumps(JOB)}, files=files).json()["id"]
    manager.pause(False)
    row = ended(studio, job_id)
    assert row["status"] == "cancelled"
    last = shown(row)["rows"][-1]
    assert last["step"] in (PROVIDER, PROVIDER_QUEUE) and last["outcome"] == "cancelled"
    adds_up(row)


def test_a_cancel_at_the_provider_ends_its_step_cancelled(studio):
    fake, status = studio.provider, studio.provider.status

    async def cancelling(key, ref):
        cancel_now(studio)
        return await status(key, ref)
    fake.status = cancelling
    row = run_job(studio)
    assert row["status"] == "cancelled"
    rows = shown(row)["rows"]
    assert rows[-1]["step"] in (PROVIDER_MAKING, PROVIDER) and rows[-1]["outcome"] == "cancelled"
    adds_up(row)


def test_a_cancel_once_downloading_or_finishing_lets_the_job_finish(studio, monkeypatch):
    """Today a cancel is looked at while the provider makes it, not after: the record shows the job went to its end."""
    fake, fetch = studio.provider, studio.provider.fetch_output

    async def cancelling(*args, **kwargs):
        cancel_now(studio)
        return await fetch(*args, **kwargs)
    fake.fetch_output = cancelling
    row = run_job(studio)
    assert row["status"] == "done" and names(row)[-1][0] == FINISHING
    adds_up(row)


def failing(client, monkeypatch, where):
    fake = client.provider
    if where == PREPARING:
        async def upload(*args, **kwargs):
            raise provider_base.RequestProblem("The file is not valid.")
        fake.upload = upload
    elif where == PROVIDER:
        async def status(key, ref):
            client.clock.t += 10
            return {"id": ref, "status": "failed", "error": {"code": "failed", "message": "The render broke."}}
        fake.status = status
    elif where == DOWNLOAD:
        async def fetch(*args, **kwargs):
            client.clock.t += 3
            raise provider_base.ProviderProblem("The download broke.")
        fake.fetch_output = fetch
    elif where == FINISHING:
        async def probe(path):
            client.clock.t += 1
            raise media.MediaError("That video can't be read.")
        monkeypatch.setattr(media, "probe", probe)


@pytest.mark.parametrize("where", [PREPARING, PROVIDER, DOWNLOAD, FINISHING])
def test_a_failure_in_each_step_shows_how_far_it_got(studio, monkeypatch, where):
    failing(studio, monkeypatch, where)
    manager = studio.app.state.jobs
    manager.pause(True)
    files = {"ref:4:image": ("first.png", b"\x89PNG\r\n\x1a\nfirst", "image/png")} if where == PREPARING else None
    job_id = studio.post("/api/jobs", data={"settings": json.dumps(JOB)}, files=files).json()["id"]
    studio.clock.t += 5
    manager.pause(False)
    row = ended(studio, job_id)
    assert row["status"] == "failed"
    rows = shown(row)["rows"]
    last = [r for r in rows if r["step"] != NOT_RECORDED][-1]
    wanted = {PROVIDER: (PROVIDER_MAKING, PROVIDER)}.get(where, (where,))
    assert last["step"] in wanted and last["outcome"] == "failed" and last["said"]
    assert row["credits_refunded"] == row["cost"] and row["credits_reserved"] == 0
    adds_up(row)


def test_a_model_nothing_can_make_fails_while_preparing(studio):
    db = studio.app.state.db
    manager = studio.app.state.jobs
    user = db.one("SELECT id FROM users WHERE email = ?", (ADMIN["email"],))["id"]
    job_id = manager.add(user, "Nothing makes it", "video/@no_such_model", {}, "", 5)
    row = ended(studio, job_id)
    assert row["status"] == "failed"
    assert [(r["step"], r.get("outcome")) for r in shown(row)["rows"]] == [(WAIT, None), (PREPARING, "failed")]


# ---------------------------------------------------------------- work made on this PC, and a text result

def fake_edit(client, monkeypatch, seconds=4, fail=False, cancel=False):
    async def run(job, folder, db, node_path="", tmp_dir=None, progress=None, assets_dir=None, outputs=None):
        client.clock.t += seconds
        if cancel:
            cancel_now(client)
            await asyncio.sleep(3)
        if fail:
            raise media.MediaError("The edit broke.")
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "edit_{}.mp4".format(job["id"])
        target.write_bytes(b"\x00" * 32)
        return [(target, "video", {"duration": 2.0, "audio": False})]
    monkeypatch.setattr(edits, "run", run)


def edit_job(client, workflow):
    db = client.app.state.db
    user = db.one("SELECT id FROM users WHERE email = ?", (ADMIN["email"],))["id"]
    job_id = client.app.state.jobs.add(user, "Edit", workflow, {}, "An edit", 5)
    return ended(client, job_id)


@pytest.mark.parametrize("workflow", ["edit/trim", "edit/html"])   # an edit, and a motion graphic
def test_work_made_on_this_pc_has_waiting_making_finishing_and_a_thumbnail(studio, monkeypatch, workflow):
    fake_edit(studio, monkeypatch)
    row = edit_job(studio, workflow)
    assert row["status"] == "done", row["error"]
    assert [r[0] for r in names(row)] == [WAIT, MAKING, FINISHING]
    found = adds_up(row)
    assert seconds(row)[MAKING] == 4 and found["recorded"] == found["total"]
    assert [r["step"] for r in found["background"]] == [THUMBNAIL]


def test_an_edit_that_fails_or_is_cancelled_ends_in_making(studio, monkeypatch):
    fake_edit(studio, monkeypatch, fail=True)
    row = edit_job(studio, "edit/trim")
    assert row["status"] == "failed" and shown(row)["rows"][-1]["outcome"] == "failed"
    fake_edit(studio, monkeypatch, cancel=True)
    row = edit_job(studio, "edit/trim")
    assert row["status"] == "cancelled" and (shown(row)["rows"][-1]["step"], shown(row)["rows"][-1]["outcome"]) == (MAKING, "cancelled")


def test_a_text_result_has_no_thumbnail(studio, monkeypatch):
    import fake_models
    monkeypatch.setitem(fake_models.KINDS, "sound_effect", ("text", "application/json", ".json"))
    prompt = next(c["id"] for c in studio.get("/api/workflows/audio/@sound_effect").json()["controls"] if c["role"] == "prompt")
    row = run_job(studio, workflow="audio/@sound_effect", values={prompt: "A door creaks."}, options={})
    assert row["status"] == "done", row["error"]
    found = adds_up(row)
    assert found["background"] == [] and [r["step"] for r in found["rows"]][-1] == FINISHING


# ---------------------------------------------------------------- recording never breaks a job

def test_a_failing_save_leaves_the_job_and_its_credits_as_before(studio, monkeypatch):
    before = run_job(studio)

    def broken(self):
        raise RuntimeError("the database said no")
    monkeypatch.setattr(job_steps.Steps, "_values", broken)
    after = run_job(studio, recorded=False)
    assert not after["steps"] and after["slowest_step"] is None
    for column in ("status", "cost", "credits_required", "credits_reserved", "credits_consumed", "credits_refunded", "error"):
        assert after[column] == before[column], column
    with as_everyone():
        charged = studio.app.state.db.all("SELECT job_id, amount FROM credit_events WHERE job_id IN (?, ?) ORDER BY id",
                                          (before["id"], after["id"]))
    assert [c["amount"] for c in charged if c["job_id"] == after["id"]] == [c["amount"] for c in charged if c["job_id"] == before["id"]]
    # ...and a failed job is refunded exactly as one whose steps were saved
    failing(studio, monkeypatch, DOWNLOAD)
    failed = run_job(studio, recorded=False)
    assert failed["status"] == "failed" and failed["credits_refunded"] == failed["cost"] and not failed["steps"]


def test_a_save_that_hangs_does_not_slow_the_job(studio, monkeypatch):
    async def hangs(self):
        await asyncio.sleep(60)
    monkeypatch.setattr(job_steps.Steps, "_writer", hangs)
    manager = studio.app.state.jobs
    job_id = post_job(studio).json()["id"]
    stop = real_time.monotonic() + 15
    while real_time.monotonic() < stop:
        job = next(j for j in studio.get("/api/jobs").json()["jobs"] if j["id"] == job_id)
        if job["status"] == "done":
            break
        real_time.sleep(0.05)
    assert job["status"] == "done"
    assert manager.steps_of == {}


# ---------------------------------------------------------------- a restart in the middle

def test_a_restart_cuts_the_step_short_and_a_followed_paid_job_waits_again(database, tmp_path):
    db = database
    user = db.run("INSERT INTO users (email, name, password_hash, created) VALUES ('r@example.com', 'R', 'x', ?)", (real_time.time(),))
    now = real_time.time()
    steps = json.dumps([{"step": WAIT, "start": now - 60, "end": now - 50}, {"step": PREPARING, "start": now - 50, "end": now - 48},
                        {"step": PROVIDER, "start": now - 48, "end": None}])
    paid = json.dumps({"paid": True, "sent": True, "job": "p1", "key_id": 1})
    for job_id, note in (("paidjob", paid), ("freejob", None)):
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, started, steps, provider) "
               "VALUES (?, ?, 'x', 'video/@m', 'video', '{}', 'running', ?, ?, ?, ?)", (job_id, user, now - 60, now - 50, steps, note))
    async def start():   # made where the studio makes it, on the workers' loop: the record is written before it returns
        JobManager(db, None, None, None, lambda *a, **k: None, tmp_path)
        return db.one("SELECT steps FROM jobs WHERE id = 'paidjob'")["steps"]
    assert job_steps.parse(asyncio.run(start()))[-1]["step"] == WAIT   # read at once: no worker sees it unwritten
    free = db.one("SELECT * FROM jobs WHERE id = 'freejob'")
    rows = shown(free)["rows"]
    assert free["status"] == "failed"
    assert (rows[2]["step"], rows[2]["outcome"], rows[2]["seconds"]) == (PROVIDER, "interrupted", None)
    assert rows[-1]["step"] == NOT_RECORDED   # from the last thing known to the restart: shown, never hidden
    adds_up(free)
    again = db.one("SELECT * FROM jobs WHERE id = 'paidjob'")
    recorded = job_steps.parse(again["steps"])
    assert again["status"] == "queued" and recorded[2]["outcome"] == "interrupted"
    assert recorded[3]["step"] == WAIT and recorded[3]["end"] is None and "restarted" in recorded[3]["why"]
    # taken again: the new wait ends, and the next step is a new try that says why
    rec = job_steps.Steps(db, "paidjob", again["steps"])
    rec._close(now + 5)
    rec.begin(PREPARING, at=now + 5)
    assert rec.rows[-1]["try"] == 2 and "restarted" in rec.rows[-1]["why"]


# ---------------------------------------------------------------- the view's arithmetic

def test_time_nothing_explains_is_not_recorded_and_a_clock_going_back_is_never_negative():
    job = {"created": 100.0, "finished": 150.0, "status": "done", "steps": [
        {"step": WAIT, "start": 100.0, "end": 110.0},
        {"step": PREPARING, "start": 112.0, "end": 111.0},     # the clock went backwards
        {"step": PROVIDER, "start": 111.0, "end": 140.0},
        {"step": DOWNLOAD, "start": 140.0, "end": 145.0}]}
    found = job_steps.timeline(job)
    assert [(r["step"], r["seconds"]) for r in found["rows"]] == [
        (WAIT, 10.0), (NOT_RECORDED, 2.0), (PREPARING, 0.0), (PROVIDER, 29.0), (DOWNLOAD, 5.0), (NOT_RECORDED, 5.0)]
    assert found["total"] == 50.0 and all(r["seconds"] >= 0 for r in found["rows"])
    assert [r["step"] for r in found["rows"] if r.get("longest")] == [PROVIDER]


def test_a_running_job_counts_its_current_step():
    job = {"created": 100.0, "finished": None, "status": "running", "steps": [
        {"step": WAIT, "start": 100.0, "end": 103.0}, {"step": PROVIDER, "start": 103.0, "end": None}]}
    found = job_steps.timeline(job, now=133.0)
    assert found["running"] and found["rows"][-1] == dict(found["rows"][-1], open=True, seconds=30.0)
    assert found["total"] == 33.0


def test_an_older_job_has_no_record_and_nothing_is_guessed():
    old = {"created": 100.0, "started": 110.0, "finished": 150.0, "status": "done", "steps": None}
    assert job_steps.timeline(old, since=200.0) is None and job_steps.lengths(old, since=200.0) == {}
    assert set(job_steps.csv_columns(old, 200.0).values()) == {""}


def test_the_usual_length_is_the_median_of_the_models_last_jobs_once_there_are_five(database):
    db = database
    user = db.run("INSERT INTO users (email, name, password_hash, created) VALUES ('u@example.com', 'U', 'x', ?)", (real_time.time(),))
    now = real_time.time()

    def made(n, provider_seconds):
        steps = [{"step": WAIT, "start": now, "end": now + 1}, {"step": PROVIDER, "start": now + 1, "end": now + 1 + provider_seconds}]
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, started, finished, steps) "
               "VALUES (?, ?, 'x', 'video/@m', 'video', '{}', 'done', ?, ?, ?, ?)",
               ("u{}".format(n), user, now, now + 1, now + 1 + provider_seconds, json.dumps(steps)))
    for n, s in enumerate((10, 20, 30, 40)):
        made(n, s)
    assert job_steps.usual(db, "video/@m") == {}   # four: not yet
    made(4, 50)
    assert job_steps.usual(db, "video/@m") == {WAIT: 1.0, PROVIDER: 30.0}
    assert job_steps.usual(db, "video/@m", but="u4") == {}


# ---------------------------------------------------------------- the console: panel, list, filter, CSV

def test_the_console_shows_where_the_time_went_and_the_slowest_step(studio):
    row = run_job(studio)
    desk = console(studio)
    detail = desk.get("/api/admin/jobs/" + row["id"]).json()
    assert [r["step"] for r in detail["time"]["rows"]][:2] == [WAIT, PREPARING] and detail["time"]["total"] == 40
    assert "steps" not in detail and detail["recorded_from"] and detail["usual"] == {}
    listed = desk.get("/api/admin/jobs?status=done").json()
    mine = next(j for j in listed["jobs"] if j["id"] == row["id"])
    assert mine["slowest_step"] == PROVIDER_MAKING and mine["slowest_seconds"] == 20 and isinstance(mine["steps"], int) and "step_record" not in mine
    assert PROVIDER_MAKING in listed["step_names"]
    assert [j["id"] for j in desk.get("/api/admin/jobs?status=done&slowest=Download").json()["jobs"]] == []
    assert row["id"] in [j["id"] for j in desk.get("/api/admin/jobs?status=done&slowest=Provider making").json()["jobs"]]
    exported = list(csv.DictReader(io.StringIO(desk.get("/api/admin/export/jobs.csv?status=done").text)))
    line = next(r for r in exported if r["id"] == row["id"])
    assert line["Waiting in the queue (s)"] == "5.0" and line["Provider making (s)"] == "20.0" and line["Making (s)"] == ""
    assert line["slowest_step"] == PROVIDER_MAKING and "_steps" not in line
    assert desk.get("/api/admin/export/jobs.csv?status=done&slowest=Download").text.count("\n") <= 1


def test_only_staff_who_see_jobs_see_it(studio):
    row = run_job(studio)
    assert studio.get("/api/admin/jobs/" + row["id"]).status_code != 200   # the console is not on the studio's site
    from scene import staff
    for role in ("admin", "support", "finance", "moderator"):   # the roles that see Jobs today
        assert staff.may(role, "/api/admin/jobs/" + row["id"], "GET")
    assert not staff.may("insider", "/api/admin/jobs/" + row["id"], "GET")   # one that doesn't, doesn't see this either
    assert not staff.may("user", "/api/admin/jobs/" + row["id"], "GET")


def test_the_migration_goes_up_down_and_up(scratch):  # noqa: F811
    import psycopg
    from scene import schema

    def columns():
        with psycopg.connect(scratch) as conn:
            return {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'jobs' "
                                               "AND column_name IN ('steps', 'slowest_step')").fetchall()}
    schema.upgrade(scratch, "0058")
    assert columns() == {"steps", "slowest_step"}
    schema.downgrade(scratch, "0057")
    assert columns() == set()
    schema.upgrade(scratch, "0058")
    assert columns() == {"steps", "slowest_step"}





# ---------------------------------------------------------------- review fixes

def test_a_running_job_keeps_its_progress_in_studio_its_live_message_and_the_console(studio):
    import threading
    fake, status, release = studio.provider, studio.provider.status, threading.Event()
    looks = []

    async def held(key, ref):
        looks.append(ref)
        if len(looks) == 2:   # the second look waits: the job is running, at 40 of 100
            while not release.is_set():
                await asyncio.sleep(0.02)
        answer = await status(key, ref)
        return dict(answer, progress=0.4) if answer["status"] == "running" else answer
    fake.status = held
    job_id = post_job(studio).json()["id"]
    stop = real_time.monotonic() + 15
    while real_time.monotonic() < stop and (studio.app.state.jobs.live.get(job_id) or {}).get("steps") != 100:
        real_time.sleep(0.02)
    try:
        mine = next(j for j in studio.get("/api/jobs").json()["jobs"] if j["id"] == job_id)
        assert (mine["status"], mine["step"], mine["steps"]) == ("running", 40, 100)
        user = studio.app.state.db.one("SELECT user_id FROM jobs WHERE id = ?", (job_id,))["user_id"]
        sent = next(j for j in json.loads(studio.app.state.live_message(user))["jobs"] if j["id"] == job_id)
        assert (sent["step"], sent["steps"]) == (40, 100) and "slowest_step" not in sent
        listed = next(j for j in console(studio).get("/api/admin/jobs?status=active").json()["jobs"] if j["id"] == job_id)
        assert (listed["step"], listed["steps"]) == (40, 100) and "step_record" not in listed
    finally:
        release.set()
    assert ended(studio, job_id)["status"] == "done"


def test_the_queue_and_studio_never_read_the_record(database):
    columns = job_steps.job_columns(database)
    assert columns != "*" and "steps" not in columns.split(", ") and "jobs.steps" not in columns.split(", ")
    assert "jobs.slowest_step" not in columns and "jobs.settings" in columns and "jobs.provider" in columns
    assert job_steps.job_columns(object()) == "*"   # a stand-in database: everything, as before


def test_twenty_short_gaps_are_added_up_and_shown():
    rows, t = [], 100.0
    for n in range(20):
        rows.append({"step": PREPARING if n % 2 else WAIT, "start": t, "end": t + 1.0})
        t += 1.09   # 0.09 s between each step and the next
    job = {"created": 100.0, "finished": rows[-1]["end"], "status": "done", "steps": rows}
    found = job_steps.timeline(job)
    small = [r for r in found["rows"] if r["step"] == NOT_RECORDED]
    assert len(small) == 1 and abs(small[0]["seconds"] - 19 * 0.09) < 1e-6
    assert abs(sum(r["seconds"] for r in found["rows"]) - found["total"]) <= 0.1
    one = {"created": 100.0, "finished": 102.05, "status": "done",
           "steps": [{"step": WAIT, "start": 100.0, "end": 101.0}, {"step": PREPARING, "start": 101.05, "end": 102.0}]}
    assert NOT_RECORDED not in [r["step"] for r in job_steps.timeline(one)["rows"]]   # 0.1 s in all: nothing to show


def test_a_cancel_during_the_not_ready_wait_ends_the_job_in_its_wait(studio, monkeypatch):
    monkeypatch.setattr(jobs_mod, "NOT_READY_WAIT", 1)
    fake, start = studio.provider, studio.provider.start

    async def not_ready(key_text, *args):
        raise provider_base.RequestProblem("references_registering", "", "references_registering")
    fake.start = not_ready
    job_id = post_job(studio).json()["id"]
    stop = real_time.monotonic() + 10
    while real_time.monotonic() < stop:
        rows = job_steps.parse(studio.app.state.db.one("SELECT steps FROM jobs WHERE id = ?", (job_id,))["steps"]) or []
        if rows and rows[-1]["step"] == WAIT and rows[-1].get("why"):
            break
        real_time.sleep(0.02)
    assert studio.delete("/api/jobs/" + job_id).status_code == 200
    fake.start = start
    row = ended(studio, job_id)
    assert row["status"] == "cancelled" and row["credits_refunded"] == row["cost"] and row["credits_reserved"] == 0
    last = shown(row)["rows"][-1]
    assert (last["step"], last["outcome"]) == (WAIT, "cancelled")
    assert len([c for c in fake.calls if c["op"] == "start"]) == 0   # never sent again


def test_the_usual_lengths_are_kept_a_minute_per_model(database, monkeypatch):
    asked = []
    monkeypatch.setattr(job_steps, "usual", lambda db, workflow, but=None: asked.append(workflow) or {WAIT: 1.0})
    job_steps._usual_kept.clear()
    for _ in range(3):
        assert job_steps.usual_kept(database, "video/@m", "j1") == {WAIT: 1.0}
    assert asked == ["video/@m"]


def test_the_migration_adds_the_index_for_the_usual_lengths(scratch):  # noqa: F811
    import psycopg
    from scene import schema

    def indexes():
        with psycopg.connect(scratch) as conn:
            return {r[0] for r in conn.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'jobs'").fetchall()}
    schema.upgrade(scratch, "0058")
    assert {"jobs_steps_done", "jobs_slowest_step"} <= indexes()
    schema.downgrade(scratch, "0057")
    assert not {"jobs_steps_done", "jobs_slowest_step"} & indexes()


from test_schema import scratch  # noqa: E402,F401 (a fixture)


# ---------------------------------------------------------------- a waiting job cancelled: its record closed (Task 56 follow-up)

def closed_as_cancelled(row):
    """The record of a job cancelled while it waited: its last own step ends at the job's end, cancelled; nothing open;
    its slowest step written; the view adds up to the total."""
    rows = job_steps.parse(row["steps"])
    assert all(r.get("end") is not None for r in rows), rows
    assert (rows[-1]["step"], rows[-1]["outcome"], rows[-1]["end"]) == (WAIT, "cancelled", row["finished"])
    assert row["slowest_step"] == job_steps.slowest(rows) and row["slowest_step"] is not None
    last = shown(row)["rows"][-1]
    assert (last["step"], last["outcome"]) == (WAIT, "cancelled") and last["seconds"] is not None
    adds_up(row)


def test_a_queued_job_put_back_in_the_queue_and_cancelled_through_the_api_has_its_wait_closed(studio):
    """remove's queued path (DELETE /api/jobs/<id>): a job with a record and its wait still open (put back in the queue,
    as after "not ready" or a restart) is cancelled: the wait ends then, cancelled, as a finished job's record ends."""
    manager, db = studio.app.state.jobs, studio.app.state.db
    manager.pause(True)
    job_id = post_job(studio).json()["id"]
    with as_everyone():
        created = db.one("SELECT created FROM jobs WHERE id = ?", (job_id,))["created"]
        earlier = [{"step": WAIT, "start": created, "end": created + 2}, {"step": PREPARING, "start": created + 2, "end": created + 3},
                   {"step": WAIT, "start": created + 3, "end": None, "why": "The studio was restarted: queued again to be followed."}]
        db.run("UPDATE jobs SET steps = ? WHERE id = ?", (json.dumps(earlier), job_id))
    studio.clock.t = created + 9
    assert studio.delete("/api/jobs/" + job_id).status_code == 200
    manager.pause(False)
    with as_everyone():
        row = db.one("SELECT * FROM jobs WHERE id = ?", (job_id,))
    assert row["status"] == "cancelled" and row["credits_refunded"] == row["cost"] and row["credits_reserved"] == 0
    closed_as_cancelled(row)
    assert row["finished"] - job_steps.parse(row["steps"])[-1]["start"] == 6 and row["slowest_step"] == WAIT
    assert studio.delete("/api/jobs/" + job_id).status_code == 200   # asked again: hidden, the record as it was
    with as_everyone():
        assert db.one("SELECT steps FROM jobs WHERE id = ?", (job_id,))["steps"] == row["steps"]


def test_a_job_queued_again_after_not_ready_and_cancelled_before_it_is_taken_has_its_wait_closed(studio, monkeypatch):
    """Task 56's not-ready wait: the job is put back in the queue (status queued, its wait open) and cancelled before
    a worker takes it again: remove cancels it and the wait the not-ready wait began ends cancelled."""
    monkeypatch.setattr(jobs_mod, "NOT_READY_WAIT", 1)
    manager, db, fake, start = studio.app.state.jobs, studio.app.state.db, studio.provider, studio.provider.start

    async def not_ready(key_text, *args):
        raise provider_base.RequestProblem("references_registering", "", "references_registering")
    fake.start = not_ready
    job_id = post_job(studio).json()["id"]

    def now():
        with as_everyone():
            return db.one("SELECT status, steps FROM jobs WHERE id = ?", (job_id,))
    stop = real_time.monotonic() + 10
    while real_time.monotonic() < stop:
        rows = job_steps.parse(now()["steps"]) or []
        if rows and rows[-1]["step"] == WAIT and rows[-1].get("why"):
            break
        real_time.sleep(0.02)
    manager.pause(True)   # put back in the queue in a moment, and held there
    try:
        while real_time.monotonic() < stop and now()["status"] != "queued":
            real_time.sleep(0.02)
        assert now()["status"] == "queued"
        studio.clock.t += 4
        assert studio.delete("/api/jobs/" + job_id).status_code == 200
    finally:
        fake.start = start
        manager.pause(False)
    row = ended(studio, job_id)
    assert row["status"] == "cancelled" and row["credits_refunded"] == row["cost"] and row["credits_reserved"] == 0
    closed_as_cancelled(row)
    assert "not ready" in job_steps.parse(row["steps"])[-1]["why"]
    assert len([c for c in fake.calls if c["op"] == "start"]) == 0   # never sent again


def test_a_running_job_cancelled_is_closed_by_its_worker_as_before(studio):
    """A cancel while the provider makes it: the worker ends its Provider step cancelled; the refund (status still
    running then) leaves the record to it: one step cancelled, the wait before it ended well."""
    fake, status = studio.provider, studio.provider.status

    async def cancelling(key, ref):
        cancel_now(studio)
        return await status(key, ref)
    fake.status = cancelling
    row = run_job(studio)
    assert row["status"] == "cancelled" and row["credits_refunded"] == row["cost"]
    rows = job_steps.parse(row["steps"])
    assert [r["step"] for r in rows if r.get("outcome") == "cancelled"] == [PROVIDER]
    assert rows[0]["step"] == WAIT and "outcome" not in rows[0] and rows[-1]["end"] == row["finished"]
    assert job_steps.ended_waiting(studio.app.state.db, row["id"]) is False   # nothing left open to close
    assert row["slowest_step"] == job_steps.slowest(rows)
    adds_up(row)


def test_closing_a_waiting_record_never_touches_a_job_still_waiting_or_without_a_record(database):
    assert job_steps.ended_waiting(database, "no-such-job") is False
    assert job_steps.ended_waiting(object(), "j1") is False   # a stand-in database: nothing to close


def test_a_failing_close_rolls_back_only_its_own_work_and_the_cancel_is_refunded(studio, monkeypatch):
    """ended_waiting runs inside remove's transaction: a statement of it that fails (forced here: bad SQL after its own
    write) is rolled back to its savepoint, and the cancel and its refund in the same transaction still land."""
    manager, db = studio.app.state.jobs, studio.app.state.db
    real = job_steps._close_waiting

    def failing(db_, job_id, only):
        assert real(db_, job_id, only)   # its write is made, then undone with the failure below
        db_.run("SELECT no_such_column FROM no_such_table")
    monkeypatch.setattr(job_steps, "_close_waiting", failing)
    manager.pause(True)
    job_id = post_job(studio).json()["id"]
    with as_everyone():
        created = db.one("SELECT created FROM jobs WHERE id = ?", (job_id,))["created"]
        earlier = [{"step": WAIT, "start": created, "end": None, "why": "The studio was restarted: queued again to be followed."}]
        db.run("UPDATE jobs SET steps = ? WHERE id = ?", (json.dumps(earlier), job_id))
    studio.clock.t = created + 5
    try:
        assert studio.delete("/api/jobs/" + job_id).status_code == 200
    finally:
        manager.pause(False)
    with as_everyone():
        row = db.one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        given = db.one("SELECT COUNT(*) AS n FROM credit_events WHERE job_id = ? AND amount > 0", (job_id,))
    assert row["status"] == "cancelled" and row["credits_refunded"] == row["cost"] > 0 and row["credits_reserved"] == 0
    assert given["n"] == 1   # the refund given back, once
    assert job_steps.parse(row["steps"])[-1]["end"] is None and row["slowest_step"] is None   # only its own work undone


def queued_with_open_wait(studio, created_offset=0):
    """A job held in the queue with a record whose wait is open (put back in the queue): (its id, its old record)."""
    db = studio.app.state.db
    job_id = post_job(studio).json()["id"]
    with as_everyone():
        created = db.one("SELECT created FROM jobs WHERE id = ?", (job_id,))["created"]
        earlier = [{"step": WAIT, "start": created, "end": created + 2}, {"step": PREPARING, "start": created + 2, "end": created + 3},
                   {"step": WAIT, "start": created + 3, "end": None, "why": "The provider was not ready yet."}]
        db.run("UPDATE jobs SET steps = ? WHERE id = ?", (json.dumps(earlier), job_id))
    studio.clock.t = created + 9
    return job_id, earlier


def test_a_late_save_of_the_old_recorder_never_opens_a_cancelled_wait_again(studio):
    """The not-ready re-queue waits 5 s at most for its recorder's save: one landing after the cancel (sync or in the
    background) is refused, the closed record stays; a job not closed in the queue is saved as before."""
    manager, db = studio.app.state.jobs, studio.app.state.db
    manager.pause(True)
    try:
        job_id, earlier = queued_with_open_wait(studio)
        other, _ = queued_with_open_wait(studio)
        assert studio.delete("/api/jobs/" + job_id).status_code == 200
    finally:
        manager.pause(False)
    with as_everyone():
        closed = db.one("SELECT steps, slowest_step FROM jobs WHERE id = ?", (job_id,))
    assert job_steps.parse(closed["steps"])[-1].get(job_steps.QUEUE_ENDED) is True
    late = job_steps.Steps(db, job_id, earlier)   # the old recorder, its wait still open
    late.save()                                   # no event loop: written at once

    async def in_the_background():
        late.save()
        await late.saved()
    asyncio.run(in_the_background())
    with as_everyone():
        assert db.one("SELECT steps, slowest_step FROM jobs WHERE id = ?", (job_id,)) == closed
    fresh = job_steps.Steps(db, other, earlier)
    fresh.end("failed", "x")
    with as_everyone():
        assert job_steps.parse(db.one("SELECT steps FROM jobs WHERE id = ?", (other,))["steps"])[-1]["outcome"] == "failed"
    studio.delete("/api/jobs/" + other)


def test_a_re_queued_job_stopped_by_the_model_choice_has_its_wait_closed_failed(studio):
    """stop_disallowed (the organization may no longer use its model): a job waiting with an open wait ends failed, its
    wait closed with the reason, its credits back once."""
    from scene import model_rules
    manager, db = studio.app.state.jobs, studio.app.state.db
    manager.pause(True)
    try:
        job_id, _ = queued_with_open_wait(studio)
        with as_everyone():
            job = dict(db.one("SELECT * FROM jobs WHERE id = ?", (job_id,)), org_name="Ada's team")
        manager.waiting_disallowed = lambda org_id, known_only=False: [job]
        stopped = manager.stop_disallowed(job["org_id"])
    finally:
        manager.pause(False)
    assert [j["id"] for j in stopped] == [job_id]
    with as_everyone():
        row = db.one("SELECT * FROM jobs WHERE id = ?", (job_id,))
    assert row["status"] == "failed" and row["credits_refunded"] == row["cost"] and row["credits_reserved"] == 0
    rows = job_steps.parse(row["steps"])
    assert (rows[-1]["step"], rows[-1]["outcome"], rows[-1]["end"]) == (WAIT, "failed", row["finished"])
    assert rows[-1]["said"] == model_rules.not_here("Ada's team")[:job_steps.SAID] and row["slowest_step"] == WAIT
    adds_up(row)
