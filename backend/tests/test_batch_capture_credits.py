"""Batch videos and website capture cost credits (27 Dec 2026).

- A batch's row (the two samples too) is charged as a motion graphic of the film's length (credits.MOTION), as it is
  queued, and given back when the row fails or is cancelled. Rows the organization can't pay are not queued, and the
  reason is the charge's own words.
- A website capture has a price of its own (credits.CAPTURE, "edit/capture", 50 stored units = 5 credits, a kind's rate
  the console's Pricing changes like any other): charged when it is queued, refunded when it fails; an address refused
  before it starts costs nothing.
- The agent's reply and the batch's card say nothing about credits.

Renders are faked here (no HyperFrames, no paid model)."""

import json

from scene import batch as batches, capture, credits as credits_module, media
from scene.db import as_everyone
from test_api import after, console, register
from test_motion_batch import _batch_id, _fake_rows, _film, _keep, _module, _say, _text_item

PUBLIC = "http://93.184.215.14/"   # a public address written as one: no name to look up


def _org(client, me, module):
    return client.app.state.credits.payer_for(me, module).org_id


def _balance(client, org_id):
    with as_everyone():
        return client.app.state.db.one("SELECT credits FROM organizations WHERE id = ?", (org_id,))["credits"]


def _set_balance(client, org_id, units):
    with as_everyone():
        client.app.state.db.run("UPDATE organizations SET credits = ? WHERE id = ?", (units, org_id))


def _events(client, job_id):
    """[(reason, amount)] of one job's credit events, in order."""
    with as_everyone():
        return [(e["reason"], e["amount"]) for e in client.app.state.db.all(
            "SELECT reason, amount FROM credit_events WHERE job_id = ? ORDER BY id", (job_id,))]


def _rows(client, me, module, count=4, seconds=1.2):
    """A kept template (a film `seconds` long) and a sheet of `count` rows. Returns the sheet's id."""
    film, _ = _film(client, me, module, seconds=seconds)
    _keep(client, me, module, film)
    return _text_item(client, me, module, "towers.csv", "Project name\n" + "".join("Tower {}\n".format(n) for n in range(1, count + 1)))


def _planned(client, monkeypatch, me, module, sheet):
    plan, told = _say(client, monkeypatch, module, "plan the template batch from this sheet",
                      {"tool": "motion_batch", "op": "plan", "template": "flat-launch", "sheet": sheet})
    return _batch_id(told[0]), plan


def _load(client, me, module, batch_id):
    return batches.load(client.app.state.assets_dir.parent, me["id"], module, batch_id)


def _no_credit_words(plans):
    said = json.dumps([[p.get("reply"), p.get("question")] for p in plans], ensure_ascii=False).lower()
    assert "credit" not in said and "₹" not in said and "cost" not in said, said


# ---------------------------------------------------------------------------------------------- batch rows

def test_each_batch_row_samples_too_is_charged_as_a_motion_graphic_of_its_length(client, monkeypatch):
    me = register(client)
    module = _module(client)
    sheet = _rows(client, me, module, count=3, seconds=1.2)
    price = client.app.state.credits.cost(credits_module.MOTION, 1.2)
    assert price == 36   # 30 units a second (the motion rate) for 1.2 s
    batch_id, plan = _planned(client, monkeypatch, me, module, sheet)
    org = _org(client, me, module)
    before = _balance(client, org)
    _fake_rows(monkeypatch)
    plans = [plan]
    plan, told = _say(client, monkeypatch, module, plan["question"]["options"][0], {"tool": "motion_batch", "op": "samples", "batch": batch_id})
    plans.append(plan)
    assert "Samples made" in told[0], told
    found = _load(client, me, module, batch_id)
    assert sorted(found["jobs"]) == ["1", "2"]
    for job_id in found["jobs"].values():
        assert after(client, job_id)["status"] == "done"
        assert _events(client, job_id) == [("generation", -price)]   # charged once, kept (it was made)
    plan, told = _say(client, monkeypatch, module, plan["question"]["options"][0], {"tool": "motion_batch", "op": "rest", "batch": batch_id})
    plans.append(plan)
    assert '"queued": 1' in told[0], told
    found = _load(client, me, module, batch_id)
    third = found["jobs"]["3"]
    assert after(client, third)["status"] == "done" and _events(client, third) == [("generation", -price)]
    with as_everyone():
        job = client.app.state.db.one("SELECT cost, workflow, seconds_requested FROM jobs WHERE id = ?", (third,))
    assert job["cost"] == price and job["workflow"] == "edit/html" and abs(job["seconds_requested"] - 1.2) < 1e-6
    # the agent's turn charges what it charges for its own messages: the rows are 3 × the price, nothing more
    with as_everyone():
        rows_charged = client.app.state.db.one("SELECT -SUM(amount) AS s FROM credit_events WHERE job_id = ANY(?)",
                                               (list(found["jobs"].values()),))["s"]
    assert rows_charged == 3 * price and before - _balance(client, org) >= 3 * price
    _no_credit_words(plans)
    # usage: under the module's project, named as motion work
    with as_everyone():
        ref = client.app.state.db.one("SELECT ref FROM organizations WHERE id = ?", (org,))["ref"]
    usage = client.get("/api/orgs/{}/usage".format(ref)).json()
    motion = next(r for r in usage["models"] if r["name"] == "Motion graphics")
    assert motion["today"] >= 3 * price


def test_a_failed_row_and_a_cancelled_row_are_given_back(client, monkeypatch):
    me = register(client)
    module = _module(client)
    sheet = _rows(client, me, module, count=4)
    price = client.app.state.credits.cost(credits_module.MOTION, 1.2)
    batch_id, plan = _planned(client, monkeypatch, me, module, sheet)
    fine = _fake_rows

    async def second_fails(job, folder, db, node_path="", tmp_dir=None, progress=None, assets_dir=None, outputs=None):
        if job["settings"]["batch"]["row"] == 2:
            raise media.MediaError("HyperFrames stopped.")
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / "row_{}.mp4".format(job["id"])
        out.write_bytes(b"x")
        return [(out, "video", {"duration": 1, "width": 320, "height": 180, "audio": False})]
    from scene import jobs as jobs_mod
    monkeypatch.setattr(jobs_mod.edits, "run", second_fails)
    plan, told = _say(client, monkeypatch, module, plan["question"]["options"][0], {"tool": "motion_batch", "op": "samples", "batch": batch_id})
    found = _load(client, me, module, batch_id)
    failed = found["jobs"]["2"]
    assert after(client, failed)["status"] == "failed"
    assert _events(client, failed) == [("generation", -price), ("refund", price)]
    assert _events(client, found["jobs"]["1"]) == [("generation", -price)]
    # the rest render slowly; cancelling the batch gives back every row not made
    fine(monkeypatch, wait=30.0)
    plan, told = _say(client, monkeypatch, module, plan["question"]["options"][0], {"tool": "motion_batch", "op": "rest", "batch": batch_id})
    assert '"queued": 2' in told[0], told
    plan, told = _say(client, monkeypatch, module, "stop the batch", {"tool": "motion_batch", "op": "cancel", "batch": batch_id})
    found = _load(client, me, module, batch_id)
    for n in ("3", "4"):
        job = after(client, found["jobs"][n])
        assert job["status"] == "cancelled", job
        assert _events(client, found["jobs"][n]) == [("generation", -price), ("refund", price)], n


def test_rows_that_cant_be_paid_are_not_queued_and_the_charges_words_say_why(client, monkeypatch):
    me = register(client)
    module = _module(client)
    sheet = _rows(client, me, module, count=4)
    price = client.app.state.credits.cost(credits_module.MOTION, 1.2)
    batch_id, plan = _planned(client, monkeypatch, me, module, sheet)
    plans = [plan]
    org = _org(client, me, module)
    _fake_rows(monkeypatch)
    plan, told = _say(client, monkeypatch, module, plan["question"]["options"][0], {"tool": "motion_batch", "op": "samples", "batch": batch_id})
    plans.append(plan)
    assert "Samples made" in told[0]
    for job_id in _load(client, me, module, batch_id)["jobs"].values():
        after(client, job_id)
    _set_balance(client, org, price + 5)   # one more row, not two
    yes = plan["question"]["options"][0]
    assert yes == "Make the other 2"
    plan, told = _say(client, monkeypatch, module, yes, {"tool": "motion_batch", "op": "rest", "batch": batch_id})
    plans.append(plan)
    found = _load(client, me, module, batch_id)
    assert sorted(found["jobs"]) == ["1", "2", "3"] and found["unpaid"]["rows"] == [4]
    with as_everyone():
        name = client.app.state.db.one("SELECT name FROM organizations WHERE id = ?", (org,))["name"]
    words = credits_module.EMPTY.format(org=name, left=credits_module._n(5), need=credits_module._n(price), ask=credits_module.ASK_ADMIN)
    assert "Not done for row 4: " + words in told[0], told
    assert "(1 other row queued" in told[0]
    assert _balance(client, org) == 5
    # the batch waits on its card again for the one left; the card has no word about credits
    assert found["stage"] == "sampled" and plan["question"]["options"][0] == "Make the other 1"
    _no_credit_words(plans)
    after(client, found["jobs"]["3"])
    # with credits again, the same yes on the card queues the last row
    _set_balance(client, org, 10 * price)
    plan, told = _say(client, monkeypatch, module, "Make the other 1", {"tool": "motion_batch", "op": "rest", "batch": batch_id})
    found = _load(client, me, module, batch_id)
    assert '"queued": 1' in told[0] and sorted(found["jobs"]) == ["1", "2", "3", "4"] and "unpaid" not in found
    assert after(client, found["jobs"]["4"])["status"] == "done"


def test_samples_that_cant_be_paid_make_nothing(client, monkeypatch):
    me = register(client)
    module = _module(client)
    sheet = _rows(client, me, module, count=3)
    batch_id, plan = _planned(client, monkeypatch, me, module, sheet)
    org = _org(client, me, module)
    _fake_rows(monkeypatch)
    _set_balance(client, org, 10)   # enough to send a message, not for a row
    plan, told = _say(client, monkeypatch, module, plan["question"]["options"][0], {"tool": "motion_batch", "op": "samples", "batch": batch_id})
    found = _load(client, me, module, batch_id)
    assert found["jobs"] == {} and found["stage"] == "planned" and "Not done: " in told[0] and "This needs" in told[0]
    assert plan["question"]["options"][0] == "Make 2 samples first"   # the card again, to say yes once it can be paid
    _no_credit_words([plan])
    with as_everyone():
        assert not client.app.state.db.all("SELECT id FROM jobs WHERE settings::text LIKE ?", ('%"batch"%',))


# ---------------------------------------------------------------------------------------------- website capture

def _no_lookups(monkeypatch):
    monkeypatch.setattr(capture, "configured_hosts", lambda db, settings: {"names": set(), "ips": set()})


def _fake_capture(monkeypatch, fails=False):
    async def fake_run(job, folder, db, node_path="", tmp_dir=None, progress=None, assets_dir=None, outputs=None):
        assert job["workflow"] == "edit/capture"
        if fails:
            raise media.MediaError("The page couldn't be captured: it showed no screen")
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / "capture_{}.json".format(job["id"])
        out.write_text("{}", encoding="utf-8")
        return [(out, "text", {"duration": 0, "width": 0, "height": 0, "audio": False})]
    from scene import jobs as jobs_mod
    monkeypatch.setattr(jobs_mod.edits, "run", fake_run)


def test_a_capture_is_charged_once_and_refunded_when_it_fails(client, monkeypatch):
    me = register(client)
    module = _module(client)
    org = _org(client, me, module)
    _no_lookups(monkeypatch)
    assert client.app.state.credits.cost(credits_module.CAPTURE) == 50   # 5 credits a capture, to begin with
    _fake_capture(monkeypatch)
    before = _balance(client, org)
    queued = client.post("/api/edit/film", json={"op": "capture", "url": PUBLIC, "project_id": module})
    assert queued.status_code == 200, queued.text
    job = after(client, queued.json()["job"])
    assert job["status"] == "done", job
    assert _events(client, job["id"]) == [("generation", -50)] and _balance(client, org) == before - 50

    _fake_capture(monkeypatch, fails=True)
    queued = client.post("/api/edit/film", json={"op": "capture", "url": PUBLIC, "project_id": module})
    job = after(client, queued.json()["job"])
    assert job["status"] == "failed"
    assert _events(client, job["id"]) == [("generation", -50), ("refund", 50)] and _balance(client, org) == before - 50

    # usage names it
    with as_everyone():
        ref = client.app.state.db.one("SELECT ref FROM organizations WHERE id = ?", (org,))["ref"]
    usage = client.get("/api/orgs/{}/usage".format(ref)).json()
    assert next(r for r in usage["models"] if r["name"] == "Website capture")["today"] == 50


def test_a_refused_address_costs_nothing_and_an_empty_balance_queues_nothing(client, monkeypatch):
    me = register(client)
    module = _module(client)
    org = _org(client, me, module)
    _no_lookups(monkeypatch)
    _fake_capture(monkeypatch)
    before = _balance(client, org)
    for url in ("http://127.0.0.1/", "http://169.254.169.254/latest/", "file:///C:/Windows/win.ini"):
        refused = client.post("/api/edit/film", json={"op": "capture", "url": url, "project_id": module})
        assert refused.status_code == 400, url
    assert _balance(client, org) == before
    _set_balance(client, org, 20)
    refused = client.post("/api/edit/film", json={"op": "capture", "url": PUBLIC, "project_id": module})
    assert refused.status_code == 402 and "This needs 5" in refused.json()["detail"]
    assert _balance(client, org) == 20
    with as_everyone():
        assert not client.app.state.db.all("SELECT id FROM jobs WHERE workflow = 'edit/capture'")


def test_the_capture_price_is_set_in_the_consoles_pricing(client, monkeypatch):
    me = register(client)
    module = _module(client)
    desk = console(client)
    pricing = desk.get("/api/admin/pricing").json()
    row = next(w for w in pricing["workflows"] if w["id"] == "edit/capture")
    assert row["kind"] == "capture" and row["title"] == "Website capture" and row["example"] == 50 and row["base"] == 50
    assert pricing["rates"]["capture"] == 50 and "capture" in pricing["per_job"]
    # its own price, as any workflow's
    listed = desk.put("/api/admin/pricing/workflow", json={"workflow": "edit/capture", "base_credits": 120}).json()["workflows"]
    assert next(w for w in listed if w["id"] == "edit/capture")["example"] == 120
    _no_lookups(monkeypatch)
    _fake_capture(monkeypatch)
    job = after(client, client.post("/api/edit/film", json={"op": "capture", "url": PUBLIC, "project_id": module}).json()["job"])
    assert _events(client, job["id"]) == [("generation", -120)]
    # back to the kind's rate, which the console changes too
    desk.put("/api/admin/pricing/workflow", json={"workflow": "edit/capture"})
    assert desk.put("/api/admin/pricing", json={"rates": {"capture": 70}}).json()["rates"]["capture"] == 70
    assert client.app.state.credits.cost(credits_module.CAPTURE) == 70
    # free when the admin says so: nothing charged
    desk.put("/api/admin/pricing", json={"rates": {"capture": 0}})
    job = after(client, client.post("/api/edit/film", json={"op": "capture", "url": PUBLIC, "project_id": module}).json()["job"])
    assert job["status"] == "done" and _events(client, job["id"]) == []


# ---------------------------------------------------------------------------------------------- review fixes (27 Dec)

def _batch_rows_in_db(client, batch_id):
    with as_everyone():
        return client.app.state.db.all(
            "SELECT id, settings::json->'batch'->>'row' AS r FROM jobs WHERE settings::text LIKE ?", ('%' + batch_id + '%',))


def test_samples_asked_again_after_they_finished_are_never_queued_or_charged_again(client, monkeypatch):
    from scene.api import workspace
    me = register(client)
    module = _module(client)
    sheet = _rows(client, me, module, count=3)
    price = client.app.state.credits.cost(credits_module.MOTION, 1.2)
    batch_id, plan = _planned(client, monkeypatch, me, module, sheet)
    _fake_rows(monkeypatch, wait=2.0)
    monkeypatch.setattr(workspace, "SAMPLE_WAIT", 0.5)
    plan, told = _say(client, monkeypatch, module, plan["question"]["options"][0], {"tool": "motion_batch", "op": "samples", "batch": batch_id})
    assert "still being made" in told[0]
    first = dict(_load(client, me, module, batch_id)["jobs"])
    for job_id in first.values():
        assert after(client, job_id)["status"] == "done"
    monkeypatch.setattr(workspace, "SAMPLE_WAIT", 60)
    plan, told = _say(client, monkeypatch, module, "are they ready?", {"tool": "motion_batch", "op": "samples", "batch": batch_id})
    found = _load(client, me, module, batch_id)
    assert "Samples made" in told[0] and found["jobs"] == first and found["stage"] == "sampled"
    assert len(_batch_rows_in_db(client, batch_id)) == 2
    for job_id in first.values():
        assert _events(client, job_id) == [("generation", -price)]


def test_rows_queued_before_a_refusal_midway_are_kept_and_never_charged_again(client, monkeypatch):
    from fastapi import HTTPException
    me = register(client)
    module = _module(client)
    sheet = _rows(client, me, module, count=4)
    batch_id, plan = _planned(client, monkeypatch, me, module, sheet)
    _fake_rows(monkeypatch)
    plan, told = _say(client, monkeypatch, module, plan["question"]["options"][0], {"tool": "motion_batch", "op": "samples", "batch": batch_id})
    yes = plan["question"]["options"][0]
    jobs = client.app.state.jobs
    real, calls = jobs.add, []

    def second_closed(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise HTTPException(503, "The studio is under maintenance.")
        return real(*a, **k)
    monkeypatch.setattr(jobs, "add", second_closed)
    plan, told = _say(client, monkeypatch, module, yes, {"tool": "motion_batch", "op": "rest", "batch": batch_id})
    assert "under maintenance" in told[0]
    saved = _load(client, me, module, batch_id)
    assert sorted(saved["jobs"]) == ["1", "2", "3"]   # row 3 was queued and charged before the refusal: kept
    monkeypatch.setattr(jobs, "add", real)
    plan, told = _say(client, monkeypatch, module, yes, {"tool": "motion_batch", "op": "rest", "batch": batch_id})
    assert '"queued": 1' in told[0], told
    assert sorted(r["r"] for r in _batch_rows_in_db(client, batch_id)) == ["1", "2", "3", "4"]


def test_one_lock_for_each_batch():
    assert batches.lock_for(1, 2, "abc") is batches.lock_for(1, 2, "abc")
    assert batches.lock_for(1, 2, "abc") is not batches.lock_for(1, 2, "abd")
    assert batches.lock_for(1, 2, "abc") is not batches.lock_for(3, 2, "abc")


# ---------------------------------------------------------------------------------------------- single renders (27 Dec)

from test_written_ops import PAGE   # noqa: E402


def _fake_render(monkeypatch, fails=False):
    async def fake_run(job, folder, db, node_path="", tmp_dir=None, progress=None, assets_dir=None, outputs=None):
        if fails:
            raise media.MediaError("HyperFrames stopped.")
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / "film_{}.mp4".format(job["id"])
        out.write_bytes(b"x")
        return [(out, "video", {"duration": 1, "width": 320, "height": 180, "audio": False})]
    from scene import jobs as jobs_mod
    monkeypatch.setattr(jobs_mod.edits, "run", fake_run)


def _page(seconds=2):
    return PAGE.replace("__MORE__", "").replace('data-duration="1"', 'data-duration="{:g}"'.format(seconds))


def test_a_written_page_film_costs_its_length_once_and_a_failed_one_is_given_back(client, monkeypatch):
    me = register(client)
    module = _module(client)
    org = _org(client, me, module)
    _fake_render(monkeypatch)
    body = {"op": "html", "html": _page(2), "width": 320, "height": 180, "duration": 2, "project_id": module}
    job = after(client, client.post("/api/edit/film", json=body).json()["job"])
    assert job["status"] == "done" and _events(client, job["id"]) == [("generation", -60)]   # 30 a second for 2 s
    _fake_render(monkeypatch, fails=True)
    before = _balance(client, org)
    job = after(client, client.post("/api/edit/film", json=body).json()["job"])
    assert job["status"] == "failed" and _events(client, job["id"]) == [("generation", -60), ("refund", 60)]
    assert _balance(client, org) == before
    # a still of a page is free, and a film outside a project is not made (paid work is a project's)
    _fake_render(monkeypatch)
    still = after(client, client.post("/api/edit/film", json=dict(body, format="png")).json()["job"])
    assert _events(client, still["id"]) == []
    assert client.post("/api/edit/film", json=dict(body, project_id=0)).status_code == 409


def test_a_project_film_and_a_scene_made_again_cost_its_length_and_its_frames_are_free(client, monkeypatch):
    from scene import pages
    me = register(client)
    module = _module(client)
    base = pages.root(client.app.state.assets_dir.parent, me["id"], module)
    pages.write(base, "reel/index.html", _page(3))
    _fake_render(monkeypatch)
    body = {"op": "html", "project": "reel", "project_id": module, "review": False}
    stills = after(client, client.post("/api/edit/film", json=dict(body, frames=[0.5, 1])).json()["job"])
    assert _events(client, stills["id"]) == []
    film = after(client, client.post("/api/edit/film", json=body).json()["job"])
    assert film["status"] == "done" and _events(client, film["id"]) == [("generation", -90)]
    with as_everyone():
        made = client.app.state.db.one("SELECT id FROM generations WHERE job_id = ?", (film["id"],))["id"]
        client.app.state.db.run("UPDATE generations SET settings = ? WHERE id = ?", (json.dumps(
            {"project": "reel", "project_dir": str(base / "reel"), "fps": 30, "format": "mp4", "frames": []}), made))
    again = after(client, client.post("/api/edit/film", json=dict(body, update=made)).json()["job"])
    assert _events(client, again["id"]) == [("generation", -90)]


def test_the_agents_render_html_is_charged_once_to_the_turns_payer(client, monkeypatch):
    from test_motion_batch import scripted_tool
    from scene import pages
    me = register(client)
    module = _module(client)
    base = pages.root(client.app.state.assets_dir.parent, me["id"], module)
    pages.write(base, "teaser/index.html", _page(2))
    _fake_render(monkeypatch)
    said = scripted_tool(client, "render_html", {"project": "teaser", "review": False}, module)
    assert "item" in said.lower(), said
    with as_everyone():
        job = client.app.state.db.one("SELECT id, org_id FROM jobs WHERE workflow = 'edit/html' ORDER BY created DESC LIMIT 1")
    assert _events(client, job["id"]) == [("generation", -60)] and job["org_id"] == _org(client, me, module)
    assert "credit" not in said.lower()


# ---------------------------------------------------------------------------------------------- second review (27 Dec)

def test_a_still_of_a_page_is_never_exported_as_a_film(client):
    import time as _time
    me = register(client)
    module = _module(client)
    folder = client.app.state.outputs.folder(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "p.png").write_bytes(b"\x00")
    page = client.app.state.db.run(
        "INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, created, project_id) "
        "VALUES (?, 'edit/html', 'image', 'Page', 'p.png', ?, ?, ?, ?)",
        (me["id"], json.dumps({"html": "<html></html>", "width": 1920, "height": 1080, "fps": 30, "format": "png", "duration": 90}),
         json.dumps({"width": 1920, "height": 1080}), _time.time(), module))
    by_film = client.post("/api/edit/film", json={"op": "export", "video": page, "format": "mp4", "project_id": module})
    by_library = client.post("/api/library/{}/export".format(page), json={"format": "mp4"})
    assert by_film.status_code == 400 and by_library.status_code == 400, (by_film.text, by_library.text)
    assert "still of a page" in by_film.json()["detail"] and "still of a page" in by_library.json()["detail"]
    with as_everyone():
        assert not client.app.state.db.all("SELECT id FROM jobs WHERE user_id = ?", (me["id"],))


ROOT = 'data-composition-id="main" data-start="0" data-duration="{s}" data-width="320" data-height="180"'


def test_a_project_film_is_billed_by_the_length_its_render_reads(client, monkeypatch):
    from scene import pages
    me = register(client)
    module = _module(client)
    base = pages.root(client.app.state.assets_dir.parent, me["id"], module)
    _fake_render(monkeypatch)
    # an upper-case root of 3 s, with a lower-case composition of 0.1 s inside it: 3 s are billed, as 3 s are drawn
    page = _page(3).replace(ROOT.format(s=3), ROOT.format(s=3).upper().replace('"MAIN"', '"main"')).replace(
        "__MORE__", "").replace("</div>\n<script", '<div data-composition-id="inner" data-duration="0.1"></div></div>\n<script', 1)
    pages.write(base, "loud/index.html", page)
    body = {"op": "html", "project": "loud", "project_id": module, "review": False}
    film = after(client, client.post("/api/edit/film", json=body).json()["job"])
    assert _events(client, film["id"]) == [("generation", -90)], film
    # a root with no length is refused before anything is queued or charged
    pages.write(base, "nolength/index.html", _page(3).replace(' data-duration="3" data-width', ' data-width', 1))
    refused = client.post("/api/edit/film", json=dict(body, project="nolength"))
    assert refused.status_code == 400 and "data-duration" in refused.json()["detail"]


def test_a_project_made_longer_while_its_film_waits_is_not_made_and_is_given_back(client, monkeypatch):
    import asyncio
    from scene import pages
    from scene import jobs as jobs_mod
    me = register(client)
    module = _module(client)
    org = _org(client, me, module)
    base = pages.root(client.app.state.assets_dir.parent, me["id"], module)
    pages.write(base, "slow/index.html", _page(1))
    pages.write(base, "grows/index.html", _page(2))

    async def fake_run(job, folder, db, node_path="", tmp_dir=None, progress=None, assets_dir=None, outputs=None):
        if job["settings"].get("project") == "slow":
            await asyncio.sleep(2.0)   # the lane is busy while the other project is made longer
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / "film_{}.mp4".format(job["id"])
        out.write_bytes(b"x")
        return [(out, "video", {"duration": 1, "width": 320, "height": 180, "audio": False})]
    monkeypatch.setattr(jobs_mod.edits, "run", fake_run)
    body = {"op": "html", "project_id": module, "review": False}
    first = client.post("/api/edit/film", json=dict(body, project="slow")).json()["job"]
    before = _balance(client, org)
    waiting = client.post("/api/edit/film", json=dict(body, project="grows")).json()["job"]
    assert _balance(client, org) == before - 60
    pages.write(base, "grows/index.html", _page(9))   # page_write / page_change while it waits
    job = after(client, waiting)
    assert job["status"] == "failed" and "became longer" in job["error"] and "credit" not in job["error"].lower(), job
    assert _events(client, waiting) == [("generation", -60), ("refund", 60)] and _balance(client, org) == before
    assert after(client, first)["status"] == "done"
    # as long as it was paid for, it is made
    pages.write(base, "grows/index.html", _page(2))
    again = after(client, client.post("/api/edit/film", json=dict(body, project="grows")).json()["job"])
    assert again["status"] == "done"


def test_the_consoles_replay_word_is_no_turn_payer(client, monkeypatch):
    from scene import claude, payer as payer_lock, pages
    me = register(client)
    module = _module(client)
    pages.write(pages.root(client.app.state.assets_dir.parent, me["id"], module), "reel/index.html", _page(2))
    _fake_render(monkeypatch)
    token = claude.PAYER.set(getattr(payer_lock, "STUDIO", "studio"))
    try:
        job = after(client, client.post("/api/edit/film", json={"op": "html", "project": "reel", "project_id": module,
                                                                "review": False}).json()["job"])
    finally:
        claude.PAYER.reset(token)
    assert _events(client, job["id"]) == [("generation", -60)]
