"""Task 47: small live updates (live_updates.py, Hub's numbered messages, GET /api/library/items). A progress step reads
nothing and is small; changes of one second are joined, a result goes at once; every message is numbered, also across
processes (Redis); a page opened before the update still gets the whole message; credits tell one organization with the
person's own standing; items are told to the people of their project and fetched with the same rights as one item."""

import asyncio
import json
import threading
import time
import traceback
from contextlib import contextmanager

import fakeredis

from orgs_help import put_in_org, user_id
from scene.db import as_everyone
from scene.main import Hub
from test_api import ADMIN, post_job, register
from test_approval import CAT, GUS, MAX, OLGA, REX, VIC, as_, made, team
from test_org_credits import BOB, DAN, EVE, grant, org_row, payer, team as org_team
from test_plans import PNG, hold, studio  # noqa: F401 (a fixture)
from test_shared import process


class Page:
    """An open page's socket: what it was sent, as text."""

    def __init__(self):
        self.texts = []

    async def send_text(self, text):
        self.texts.append(text)

    @property
    def got(self):
        return [json.loads(t) for t in self.texts]


def wait(check, seconds=5.0):
    stop = time.monotonic() + seconds
    while time.monotonic() < stop:
        if check():
            return True
        time.sleep(0.02)
    return check()


def open_page(client, user, small=True):
    """A page of `user` open in the studio (a socket the Hub sends to), on the app's own loop."""
    hub, page, done = client.app.state.hub, Page(), threading.Event()

    def add():
        hub.add(user, page, small)
        done.set()
    hub.loop.call_soon_threadsafe(add)
    assert done.wait(5)
    return page


@contextmanager
def counted(db):
    """The statements run for a live message (anything called from live_updates.py), listed."""
    calls, real = [], db._execute

    def counting(sql, params):
        if any(frame.filename.endswith("live_updates.py") for frame in traceback.extract_stack()):
            calls.append(sql)
        return real(sql, params)
    db._execute = counting
    try:
        yield calls
    finally:
        del db._execute


def running_job(client, user, job_id="j-running", step=42):
    """A job of `user` shown running, with its progress in memory as a render keeps it (JobManager.live)."""
    state = client.app.state
    with as_everyone():
        state.db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, started, est_seconds) "
                     "VALUES (?, ?, 'Fox', 'image/x', 'image', '{}', 'running', ?, ?, 60)", (job_id, user, time.time(), time.time()))
    state.jobs.live[job_id] = {"step": step, "steps": 100, "node": "Making", "titles": {}, "started": time.time() - 5,
                               "est_seconds": 60}
    return job_id


# ---------------------------------------------------------------- Part 1: what is sent

def test_a_progress_step_reads_nothing_and_is_under_one_kilobyte(client):
    register(client)
    state = client.app.state
    ada = user_id(client, ADMIN["email"])
    job = running_job(client, ada)
    page = open_page(client, ada)
    try:
        with counted(state.db) as calls:
            state.notify(ada, progress=job)
            assert wait(lambda: page.texts)
        text, = page.texts
        said = json.loads(text)
        assert calls == []                                       # from memory: no database call
        assert len(text.encode("utf-8")) < 1024                  # one small message
        assert set(said) == {"seq", "job_progress"} and said["seq"] == 1
        progress, = said["job_progress"]
        assert {k: progress[k] for k in ("id", "step", "steps", "node", "clip", "clips")} == \
            {"id": job, "step": 42, "steps": 100, "node": "Making", "clip": 0, "clips": 0}
        assert 50 <= progress["eta_seconds"] <= 56
        # the whole message, for comparison: every job with its settings, the balance, every organization
        whole = state.live_message(ada)
        print("progress step: {} bytes, 0 statements; whole message: {} bytes".format(len(text), len(whole)))
        # the job read again (a start, an end): that one job, as the snapshot gives it
        with counted(state.db) as calls:
            state.updates.told[ada] = 0
            state.notify(ada, job=job, now=True)
            assert wait(lambda: len(page.texts) == 2)
        one = json.loads(page.texts[1])
        snapshot = next(j for j in json.loads(whole)["jobs"] if j["id"] == job)
        assert one["seq"] == 2 and [j["id"] for j in one["job"]] == [job] and "jobs" not in one
        assert {k: v for k, v in one["job"][0].items() if k != "eta_seconds"} == {k: v for k, v in snapshot.items() if k != "eta_seconds"}
        assert 1 <= len(calls) <= 3 and not any("UNION" in sql for sql in calls)   # that job, never the whole list
        print("job read again: {} bytes, {} statements".format(len(page.texts[1]), len(calls)))
    finally:
        state.jobs.live.pop(job, None)


def test_changes_within_a_second_are_joined_and_a_result_goes_at_once(client):
    register(client)
    state = client.app.state
    ada = user_id(client, ADMIN["email"])
    job = running_job(client, ada)
    page = open_page(client, ada)
    try:
        state.updates.told[ada] = time.monotonic()   # just told: the next message waits for LIVE_EVERY
        for step in (43, 44, 45):
            state.jobs.live[job]["step"] = step
            state.notify(ada, progress=job)
        state.notify(ada, queue={"waiting-1": 3})
        state.notify(ada, queue={"waiting-1": 2})
        time.sleep(0.4)
        assert page.texts == []                       # within the second: nothing yet
        assert wait(lambda: page.texts, 2)
        time.sleep(0.3)
        said, = page.got                              # one message, the newest value of each
        assert [p["step"] for p in said["job_progress"]] == [45] and said["queue"] == {"waiting-1": 2}
        state.notify(ada, progress=job)               # told just now: this one waits...
        state.notify(ada, job=job, now=True)          # ...and a result does not
        assert wait(lambda: len(page.texts) == 2, 0.5)
        last = page.got[1]
        assert last["seq"] == 2 and [j["id"] for j in last["job"]] == [job] and "job_progress" not in last
    finally:
        state.jobs.live.pop(job, None)


def test_a_finished_job_tells_that_job_and_what_it_made(studio):
    state = studio.app.state
    ada = user_id(studio, ADMIN["email"])                           # the studio fixture's Ada
    page = open_page(studio, ada)
    release = hold(studio, "Held")                                  # its render waits until the test lets it go
    job = post_job(studio, name="Held").json()["id"]
    assert wait(lambda: any(j["id"] == job and j["status"] == "running" for m in page.got
                            for j in m.get("jobs", []) + m.get("job", [])), 10), page.texts
    time.sleep(1.2)                                                 # the second after the last message has passed
    numbered = lambda: [m for m in page.got if "seq" in m]   # noqa: E731 (a word like {"org_changed"} is not numbered)
    before = len(numbered())
    release()
    assert wait(lambda: any(j.get("status") == "done" for m in page.got for j in m.get("job", [])), 10), page.texts
    time.sleep(0.2)
    got = numbered()
    assert [m["seq"] for m in got] == list(range(1, len(got) + 1))   # numbered, no gap
    done, = got[before:]                                            # the end: one message, at once
    assert "jobs" not in done and [j["id"] for j in done["job"]] == [job] and done["job"][0]["status"] == "done"
    with as_everyone():
        ids = [r["id"] for r in state.db.all("SELECT id FROM generations WHERE job_id = ?", (job,))]
    made_now, = done["items"]                                       # what it made: the page fetches those alone
    assert made_now["what"] == "made" and made_now["ids"] == ids and made_now["project"] is not None


# ---------------------------------------------------------------- numbers, whole messages, older tabs

def test_every_message_is_numbered_and_an_older_tab_still_gets_the_whole_message(client):
    register(client)
    state = client.app.state
    ada = user_id(client, ADMIN["email"])
    with client.websocket_connect("/api/events?live=2") as new, client.websocket_connect("/api/events") as old:
        first = json.loads(new.receive_text())
        assert "jobs" in first and first["seq"] == 0       # the whole message, with the number to go on from
        assert "jobs" in json.loads(old.receive_text())
        state.notify(ada, items=[{"what": "changed", "project": None, "ids": [7]}])
        assert json.loads(new.receive_text()) == {"seq": 1, "items": [{"what": "changed", "project": None, "ids": [7]}]}
        whole = json.loads(old.receive_text())             # the older tab: the whole message, as before
        assert "jobs" in whole and whole["library_changed"] is True and "items" not in whole
        new.send_text(json.dumps({"ping": 1}))             # a ping: the number of the last message, nothing else
        assert json.loads(new.receive_text()) == {"pong": 1, "seq": 1}
        new.send_text(json.dumps({"full": 1}))             # a page that saw a gap: the whole message, numbered
        again = json.loads(new.receive_text())
        assert again["seq"] == 1 and "jobs" in again and "orgs_credits" in again
        old.send_text(json.dumps({"ping": 1}))             # an older tab's ping: the whole message, as before
        assert "jobs" in json.loads(old.receive_text())


def test_the_count_holds_across_processes_through_redis():
    async def run():
        server = fakeredis.FakeServer()
        hubs = []
        for _ in range(2):   # two processes, each with its own Hub
            hub = Hub()
            hub.loop = asyncio.get_running_loop()
            hub.shared = process(server)
            hub.offload = lambda fn, *a: asyncio.to_thread(fn, *a)
            hubs.append(hub)
        listening = [asyncio.create_task(h.shared.listen(h.deliver)) for h in hubs]
        await asyncio.sleep(0.2)
        page, older, told_old = Page(), Page(), []
        hubs[1].add(5, page, True)            # user 5's page is open on the second process
        hubs[1].add(5, older, False)          # and a tab opened before the update
        hubs[1].on_old = lambda user, library: told_old.append((user, library))
        await hubs[0].send_live(5, {"job_progress": [{"id": "a", "step": 1}]})   # from the first process
        await hubs[1].send_live(5, {"items": [{"what": "made", "ids": [3]}]})     # from the second
        await hubs[0].send_live(5, {"job_progress": [{"id": "a", "step": 2}]})
        for _ in range(50):
            await asyncio.sleep(0.05)
            if len(page.texts) == 3:
                break
        counts = [await h.seq_now(5) for h in hubs]
        for task in listening:
            task.cancel()
        return page.got, older.texts, told_old, counts

    got, older, told_old, counts = asyncio.run(run())
    assert [m["seq"] for m in got] == [1, 2, 3] and got[1]["items"][0]["ids"] == [3] and got[2]["job_progress"][0]["step"] == 2
    assert counts == [3, 3]
    assert older == [] and (5, True) in told_old and (5, False) in told_old   # the older tab is sent the whole message


def test_a_new_connection_after_a_restart_starts_from_its_whole_message(client):
    register(client)
    state = client.app.state
    ada = user_id(client, ADMIN["email"])
    with client.websocket_connect("/api/events?live=2") as ws:
        assert json.loads(ws.receive_text())["seq"] == 0
        state.notify(ada, items=[{"what": "changed", "project": None, "ids": [1]}])
        assert json.loads(ws.receive_text())["seq"] == 1
    assert wait(lambda: not state.hub.is_online(ada))
    state.hub.counts.clear()   # a restart: the count in memory starts again
    with client.websocket_connect("/api/events?live=2") as ws:
        assert json.loads(ws.receive_text())["seq"] == 0   # the page takes the whole message and goes on from it
        state.notify(ada, items=[{"what": "changed", "project": None, "ids": [1]}])
        assert json.loads(ws.receive_text())["seq"] == 1


# ---------------------------------------------------------------- queue places

def test_queue_places_are_worked_out_once_for_everybody(client):
    org_team(client)
    state = client.app.state
    state.jobs.pause(True)   # nothing is taken while the test looks
    people = [user_id(client, who["email"]) for who in (ADMIN, BOB, CAT)]
    with as_everyone():
        for n, person in enumerate(people * 2):
            state.db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created) "
                         "VALUES (?, ?, 'x', 'image/x', 'image', '{}', 'queued', ?)", ("q{}".format(n), person, 1000 + n))
    pages = {person: open_page(client, person) for person in people}
    me = threading.get_ident()
    calls, real = [], state.db._execute

    def counting(sql, params):
        if threading.get_ident() == me:
            calls.append(sql)
        return real(sql, params)
    state.db._execute = counting
    try:
        state.jobs._notify_all_waiting(None)
    finally:
        del state.db._execute
    assert len(calls) == 1   # one look at the queue for all three, not a whole list each
    for person in people:
        assert wait(lambda: pages[person].texts)
        said = pages[person].got[-1]
        places = {j["id"]: j["position"] for j in state.jobs.snapshot(person)}
        assert said["queue"] == {k: places[k] for k in said["queue"]} and len(said["queue"]) == 2
        assert "jobs" not in said


# ---------------------------------------------------------------- credits

def test_a_charge_tells_each_member_their_own_standing_in_that_organization_alone(client):
    north, south, film = org_team(client)
    state = client.app.state
    as_(client, EVE)
    put_in_org(client, south, BOB)            # Bob is in both organizations
    grant(client, north, 100)
    who = {name: user_id(client, w["email"]) for name, w in (("ada", ADMIN), ("bob", BOB), ("cat", CAT), ("dan", DAN))}
    pages = {name: open_page(client, person) for name, person in who.items()}
    p = payer(client, north, CAT, film)
    with state.db.transaction(), as_everyone():
        state.credits.hold(p)
        state.credits.charge(p, 7, "generation", note="test")
    state.credits._changed(org_row(client, north)["id"])
    for name in ("ada", "bob", "cat"):
        assert wait(lambda: pages[name].texts), name
    time.sleep(0.2)
    bob, = pages["bob"].got
    cat, = pages["cat"].got
    assert set(bob) == {"seq", "orgs_credits"} and list(bob["orgs_credits"]) == [north]   # only the one that changed
    left = int(org_row(client, north)["credits"])   # what the grant and the charge left
    assert bob["orgs_credits"][north]["balance"] == left and cat["orgs_credits"][north]["balance"] == left
    assert bob["orgs_credits"][north]["used_today"] == 0 and bob["orgs_credits"][north]["used_month"] == 0   # never Cat's use
    assert cat["orgs_credits"][north]["used_today"] == 7
    assert pages["dan"].texts == []                                           # not in it: told nothing


# ---------------------------------------------------------------- items

def test_items_are_fetched_with_the_rights_of_one_item_and_say_nothing_of_the_others(client):
    film, ep = team(client)
    item = made(client, OLGA["email"], ep, "fox")
    for who in (OLGA, MAX, CAT, VIC, GUS, REX, ADMIN):
        as_(client, who)
        one = client.get("/api/library/{}".format(item)).status_code
        found = client.get("/api/library/items?ids={},999999".format(item))
        assert found.status_code == 200, who
        ids = [i["id"] for i in found.json()["items"]]
        assert ids == ([item] if one == 200 else []), who   # the same rights check as one item
    as_(client, REX)                                          # taken out of the project
    assert client.get("/api/library/items?ids={}".format(item)).json() == \
        client.get("/api/library/items?ids=999999").json() == {"items": []}   # not seen = not there
    as_(client, VIC)                                          # a viewer
    shown, = client.get("/api/library/items?ids={}".format(item)).json()["items"]
    assert shown["light"] and shown["top"] == film and shown["project_id"] == ep and shown["working"] is False
    assert shown["made_by"] == "Olga" and shown["mine"] is False and "fox" not in json.dumps(shown["settings"])   # no prompt
    assert client.get("/api/library/items?ids=" + ",".join(str(n) for n in range(1, 52))).status_code == 400
    assert client.get("/api/library/items?ids=a,b").status_code == 400
    assert client.get("/api/library/items").json() == {"items": []}


def test_two_people_on_one_canvas_see_each_others_new_work(client):
    film, ep = team(client)
    state = client.app.state
    who = {w["name"]: user_id(client, w["email"]) for w in (OLGA, MAX, VIC, REX)}
    pages = {name: open_page(client, person) for name, person in who.items()}
    as_(client, MAX)
    made_now = client.post("/api/library/upload", data={"project_id": str(ep)},
                           files={"file": ("frame.png", PNG, "image/png")}).json()
    for name in ("Olga", "Max", "Vic"):
        assert wait(lambda: pages[name].texts), name
        said = pages[name].got[-1]
        assert said["items"] == [{"what": "made", "ids": [made_now["id"]], "project": ep}]
    time.sleep(0.3)
    assert pages["Rex"].texts == []                           # taken out: told nothing
    as_(client, VIC)                                          # the viewer fetches it, alone
    assert [i["id"] for i in client.get("/api/library/items?ids={}".format(made_now["id"])).json()["items"]] == [made_now["id"]]
    # a rename and a delete are told the same way
    as_(client, MAX)
    assert client.put("/api/library/{}".format(made_now["id"]), json={"name": "Better"}).status_code == 200
    assert wait(lambda: pages["Vic"].got[-1]["items"][0]["what"] == "changed")
    assert client.delete("/api/library/{}".format(made_now["id"])).status_code == 200
    assert wait(lambda: pages["Olga"].got[-1]["items"] == [{"what": "deleted", "ids": [made_now["id"]], "project": ep}])
    assert pages["Rex"].texts == []
    assert state.hub.is_online(who["Rex"])


def test_a_move_tells_each_person_only_the_projects_they_are_in(client):
    film, ep = team(client)
    as_(client, OLGA)
    other = client.post("/api/projects", json={"name": "Private"}).json()["id"]   # Olga's alone
    item = made(client, OLGA["email"], ep, "fox")
    who = {w["name"]: user_id(client, w["email"]) for w in (OLGA, VIC)}
    pages = {name: open_page(client, person) for name, person in who.items()}
    assert client.put("/api/library/{}".format(item), json={"project_id": other}).status_code == 200
    assert wait(lambda: pages["Olga"].texts and pages["Vic"].texts)
    assert pages["Olga"].got[-1]["items"] == [{"what": "moved", "ids": [item], "from": ep, "to": other}]
    assert pages["Vic"].got[-1]["items"] == [{"what": "moved", "ids": [item], "from": ep}]   # never the project closed to her


# ---------------------------------------------------------------- review fixes

def test_nobody_is_told_of_items_in_a_project_in_the_bin(client):
    from orgs_help import older_project
    from scene.api.library import tell_items
    team(client)
    state = client.app.state
    old = older_project(client, OLGA["email"])   # an older project (no organization), shared with Max
    max_id = user_id(client, MAX["email"])
    with as_everyone():
        state.db.run("INSERT INTO project_members (project_id, user_id, role, created) VALUES (?, ?, 'creator', ?)",
                     (old, max_id, time.time()))
    page = open_page(client, max_id)
    tell_items(state, old, {"what": "changed", "ids": [1]})
    assert wait(lambda: page.texts)                                  # told while it is open
    with as_everyone():   # into Recently deleted
        state.db.run("UPDATE projects SET deleted = ? WHERE id = ?", (time.time(), old))
    tell_items(state, old, {"what": "deleted", "ids": [1]}, user_id(client, OLGA["email"]))
    time.sleep(0.5)
    assert len(page.texts) == 1                                       # nothing more: the project is closed to everyone


def test_a_finished_job_tells_each_project_to_its_own_people(client):
    film, ep = team(client)
    state = client.app.state
    as_(client, OLGA)
    other = client.post("/api/projects", json={"name": "Private"}).json()["id"]   # Olga's alone
    olga, vic = user_id(client, OLGA["email"]), user_id(client, VIC["email"])
    made_in = [{"what": "made", "project": ep, "ids": [1], "placed": False},
               {"what": "made", "project": other, "ids": [2], "placed": False}]
    told = state.jobs._made_told({"user_id": olga, "project_id": other}, made_in)
    assert told[olga] == made_in                       # in both
    assert told[vic] == [made_in[0]]                   # only the project she is in, whatever the job's own project
    assert state.jobs._made_told({"user_id": olga, "project_id": None},
                                 [{"what": "made", "project": None, "ids": [3]}]) == {olga: [{"what": "made", "project": None, "ids": [3]}]}


def test_items_asks_with_odd_ids_answer_without_a_word(client):
    register(client)
    assert client.get("/api/library/items?ids=0,-4,99999999999999999999").json() == {"items": []}   # no 500
    assert client.get("/api/library/items?ids=" + "1" * 1100).status_code == 400   # a long text is not read
    assert client.get("/api/library/items?ids=2147483648").json() == {"items": []}


def test_an_older_tab_is_told_the_library_changed_when_a_whole_message_carries_items(client):
    register(client)
    state = client.app.state
    ada = user_id(client, ADMIN["email"])
    with client.websocket_connect("/api/events?live=2") as new, client.websocket_connect("/api/events") as old:
        new.receive_text()
        old.receive_text()
        state.notify(ada, plans=[{"id": 1}], items=[{"what": "made", "project": None, "ids": [5]}])   # whole, with items
        small = json.loads(new.receive_text())
        whole = json.loads(old.receive_text())
        assert "jobs" in small and small["items"] and small["library_changed"] is False   # the new page fetches the item
        assert "jobs" in whole and whole["library_changed"] is True                        # the old one reads the library
