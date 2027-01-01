"""Task 53: what needs attention on the Scene Director page (scene/attention.py, /api/director/{project}/attention).
Each line appears and goes away with its facts; Dismiss hides a line for that person until its facts change; a module
in Recently deleted and other people's work are left out; 20 modules and 2,000 results within the time; opening the
list makes no model call and charges nothing; Scene Director is given the same lines."""

import json
import time

from scene import attention, conversations, kit, runs
from scene.api import director
from scene.db import as_everyone
from test_agent_review import made
from test_core import add, module_of
from test_sharing import BOB, setup
from test_guardrails import sign_in


def db_of(client):
    return client.app.state.db


def job(client, user_id, module, status, **fields):
    settings = fields.pop("settings", {"workflow": "video/@seedance_2_5", "prompt": "The girl walks home."})
    found = fields.get("id") or "j{}".format(time.time_ns())
    with as_everyone():
        db_of(client).run(
            "INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, error, created, project_id, plan_id, plan_step) "
            "VALUES (?, ?, 'Shot', 'video/@seedance_2_5', 'video', ?, ?, ?, to_timestamp(?), ?, ?, ?)",
            (found, user_id, json.dumps(settings), status, fields.get("error", ""),
             fields.get("at", time.time()), module, fields.get("plan"), fields.get("step")))
    return found


def plan(client, user_id, module, steps, progress, state="stopped", tab="t1"):
    with as_everyone():
        return db_of(client).run(
            "INSERT INTO agent_plans (user_id, project_id, tab, name, steps, progress, state, created) "
            "VALUES (?, ?, ?, 'Plan', ?, ?, ?, now())", (user_id, module, tab, json.dumps(steps), json.dumps(progress), state))


def step(number, **more):
    return dict({"name": "Shot {}".format(number), "kind": "video",
                 "settings": {"workflow": "video/@seedance_2_5", "shot_number": number}}, **more)


def lines(client, user_id, project):
    return {line["kind"]: line for line in attention.shown(db_of(client), user_id, project, client.app.state.assets_dir)["lines"]}


def test_each_line_appears_and_goes_away(client):
    ada, film = setup(client, members=False)
    one = module_of(client, film, "Monsoon ad")
    db, me = db_of(client), ada["id"]
    assert client.get("/api/director/{}/attention".format(film)).json()["lines"] == []

    # a plan waiting: the newest priced card of a conversation
    card = {"turn": "a1", "state": "proposed", "steps": [step(1, uses=[{"id": 0, "asset": 999999, "name": "Bottle front", "kind": "image"}])]}
    conversations.write(db, me, one, "t1", {"runs": [card], "rev": 1})
    found = lines(client, me, film)
    assert found["plan"]["text"] == "Plan waiting for you in “Monsoon ad”" and found["plan"]["go"] == {"tab": "t1", "module": one}
    # its step names an entry that is gone
    assert found["gone"]["text"] == "“Bottle front” is gone"
    conversations.write(db, me, one, "t1", {"runs": [dict(card, state="approved")], "rev": 2})
    found = lines(client, me, film)
    assert "plan" not in found and "gone" not in found

    # a render failed, then made again: gone
    job(client, me, one, "failed", error="CUDA out of memory", at=time.time() - 10)
    found = lines(client, me, film)
    assert found["failed"]["text"] == "A render failed in “Monsoon ad”" and found["failed"]["detail"]
    job(client, me, one, "done")
    assert "failed" not in lines(client, me, film)

    # a clear problem nobody answered, then answered
    item = made(client, me, "Still 1", kind="image")
    with as_everyone():
        db.run("UPDATE generations SET project_id = ?, review = ? WHERE id = ?", (one, json.dumps({"passed": False, "problem": "x"}), item))
    found = lines(client, me, film)
    assert found["problem"]["text"] == "1 shot in “Monsoon ad” has a clear problem" and found["problem"]["go"]["item"] == item
    with as_everyone():
        db.run("UPDATE generations SET review = ? WHERE id = ?", (json.dumps({"passed": False, "answer": {"word": "keep"}}), item))
    assert "problem" not in lines(client, me, film)

    # planned, not made: an ended plan's step, and a skill's shot in the module's memory
    pid = plan(client, me, one, [step(4), step(5)], [{}, {"made": item}])
    found = lines(client, me, film)
    assert found["planned"]["text"] == "Shot 4 of “Monsoon ad” is planned, not made"
    with as_everyone():
        runs.write(db, me, "ep-{}".format(one), "/ad/shots/2/picture", "A bottle on a wet table", trusted=True)
    assert lines(client, me, film)["planned"]["text"] == "2 shots of “Monsoon ad” are planned, not made"
    job(client, me, one, "queued", plan=pid, step=0)   # in the queue: not a line
    with as_everyone():
        runs.write(db, me, "ep-{}".format(one), "/ad/shots/2/video/item", {"item": item, "url": "", "at": 1}, trusted=True)
    assert "planned" not in lines(client, me, film)

    # shots made with an old picture, until Leave them
    asha = kit.add(db, client.app.state.assets_dir / str(me), me, one, b"\x89PNGasha", "asha.png", "image", "Asha", "character")
    with as_everyone():
        file_then = db.one("SELECT filename FROM assets WHERE id = ?", (asha,))["filename"]
        db.run("UPDATE generations SET settings = jsonb_set(settings, '{asset_versions}', ?::jsonb) WHERE id = ?",
               (json.dumps([{"asset": asha, "version": 1, "file": file_then, "at": 1}]), item))
    assert "old" not in lines(client, me, film)
    with as_everyone():
        db.run("UPDATE assets SET filename = 'asha_v2.png' WHERE id = ?", (asha,))
    found = lines(client, me, film)
    assert found["old"]["text"] == "1 shot in “Monsoon ad” uses an old picture of Asha" and found["old"]["go"]["entry"] == asha
    # ...and an always-on entry whose picture is missing
    with as_everyone():
        db.run("UPDATE assets SET always = 1 WHERE id = ?", (asha,))
    assert lines(client, me, film)["gone"]["text"] == "“Asha” is gone"
    from scene import made_with
    made_with.leave(db, asha)
    assert "old" not in lines(client, me, film)


def test_the_order_one_line_per_kind_and_module_and_the_directors_plans(client):
    ada, film = setup(client, members=False)
    one, two = module_of(client, film, "Monsoon ad"), module_of(client, film, "Teaser")
    me = ada["id"]
    for module in (one, two):
        job(client, me, module, "failed", settings={"workflow": "video/@seedance_2_5", "prompt": "A"}, at=time.time() - 5)
        job(client, me, module, "failed", settings={"workflow": "video/@seedance_2_5", "prompt": "B"}, at=time.time() - 5)
    with as_everyone():
        db_of(client).run("INSERT INTO director_runs (id, user_id, project_id, created, status, data) VALUES ('r1', ?, ?, ?, 'running', ?)",
                          (me, film, time.time(), json.dumps({"status": "running", "modules": [{"module": two, "status": "review", "plan": 7}]})))
    found = attention.shown(db_of(client), me, film)["lines"]
    assert [line["kind"] for line in found] == ["plan", "failed", "failed"]
    assert found[0]["go"] == {"director": True, "module": two} and found[1]["text"].startswith("2 renders failed")


def test_dismiss_hides_a_line_until_its_facts_change(client):
    ada, film = setup(client, members=False)
    one = module_of(client, film)
    me = ada["id"]
    job(client, me, one, "failed", at=time.time() - 5)
    [line] = client.get("/api/director/{}/attention".format(film)).json()["lines"]
    answer = client.post("/api/director/{}/attention/dismiss".format(film), json={"key": line["key"], "facts": line["facts"]})
    assert answer.json() == {"ok": True}
    seen = client.get("/api/director/{}/attention".format(film)).json()
    assert seen["lines"] == [] and seen["dismissed"] == 1
    assert client.post("/api/director/{}/attention/dismiss".format(film), json={"key": "x", "facts": "y"}).status_code == 400
    job(client, me, one, "failed", settings={"workflow": "image/x", "prompt": "Another"}, at=time.time() - 1)   # the facts change
    [back] = client.get("/api/director/{}/attention".format(film)).json()["lines"]
    assert back["text"].startswith("2 renders failed")


def test_a_deleted_module_and_other_peoples_work_are_left_out(client):
    ada, film = setup(client)
    one, two = module_of(client, film), module_of(client, film, "Episode 2")
    me, db = ada["id"], db_of(client)
    job(client, me, two, "failed", at=time.time() - 5)
    assert lines(client, me, film)["failed"]["module"] == two
    with as_everyone():
        db.run("UPDATE projects SET deleted = now() WHERE id = ?", (two,))
    assert lines(client, me, film) == {}
    # Bob, a creator here: his own failed render and his card are his to answer, not the owner's
    add(client, film, BOB, "creator")
    with as_everyone():
        bob = db.one("SELECT id FROM users WHERE email = ?", (BOB["email"],))["id"]
    job(client, bob, one, "failed", at=time.time() - 5)
    conversations.write(db, bob, one, "b1", {"runs": [{"turn": "b", "state": "proposed", "steps": [step(1)]}], "rev": 1})
    assert lines(client, me, film) == {}
    # ...and the list is the owner's: Bob may not open it
    sign_in(client, BOB)
    assert client.get("/api/director/{}/attention".format(film)).status_code == 403
    # another person's project never shows in Ada's
    with as_everyone():
        theirs = db.run("INSERT INTO projects (user_id, name, created) VALUES (?, 'Bob''s film', now())", (bob,))
    job(client, bob, theirs, "failed", at=time.time() - 5)
    assert lines(client, me, film) == {}


def test_opening_the_list_makes_no_model_call_and_charges_nothing(client, monkeypatch):
    ada, film = setup(client, members=False)
    one = module_of(client, film)
    job(client, ada["id"], one, "failed", at=time.time() - 5)

    async def never(*a, **k):
        raise AssertionError("no model call")
    monkeypatch.setattr(director, "consult", never)
    db = db_of(client)
    with as_everyone():
        before = (db.one("SELECT count(*) AS n FROM credit_events")["n"], db.one("SELECT count(*) AS n FROM jobs")["n"],
                  db.one("SELECT count(*) AS n FROM agent_calls")["n"])
    assert client.get("/api/director/{}/attention".format(film)).status_code == 200
    with as_everyone():
        after = (db.one("SELECT count(*) AS n FROM credit_events")["n"], db.one("SELECT count(*) AS n FROM jobs")["n"],
                 db.one("SELECT count(*) AS n FROM agent_calls")["n"])
    assert before == after


def test_scene_director_is_given_the_same_lines(client):
    ada, film = setup(client, members=False)
    one = module_of(client, film, "Monsoon ad")
    db = db_of(client)
    assert attention.for_director(db, ada["id"], film) == ["Nothing is waiting."]
    job(client, ada["id"], one, "failed", error="", at=time.time() - 5)
    assert attention.for_director(db, ada["id"], film) == ["A render failed in “Monsoon ad”"]


def test_twenty_modules_and_two_thousand_results_within_the_time(client):
    ada, film = setup(client, members=False)
    me, db = ada["id"], db_of(client)
    modules = [module_of(client, film, "Module {}".format(i)) for i in range(20)]
    with as_everyone():   # one NeuralCore entry in each module, every result made with its module's
        entries = [kit.add(db, client.app.state.assets_dir / str(me), me, m, b"PNG" + bytes([i]) * 8, "e{}.png".format(i),
                           "image", "Entry {}".format(i), "character") for i, m in enumerate(modules)]
        for n in range(2000):
            settings = json.dumps({"workflow": "image/x", "prompt": "p", "review_refs": [{"asset": entries[n % 20]}]})
            db.run("INSERT INTO generations (user_id, workflow, kind, name, filename, summary, settings, context, created, project_id, review) "
                   "VALUES (?, 'image/x', 'image', ?, 'x.png', '', ?, '{}', now(), ?, ?)",
                   (me, "Shot {}".format(n), settings, modules[n % 20], json.dumps({"passed": n % 50 != 0})))
        for i, module in enumerate(modules):
            db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, project_id) "
                   "VALUES (?, ?, 'S', 'image/x', 'image', ?, ?, now() - interval '1 minute', ?)",
                   ("f{}".format(i), me, json.dumps({"prompt": "f{}".format(i)}), "failed", module))
            for k in range(20):
                runs.write(db, me, "ep-{}".format(module), "/ad/shots/{}/picture".format(k), "x", trusted=True)
    attention.shown(db, me, film)   # warm
    took = []
    for _ in range(3):
        start = time.perf_counter()
        found = attention.shown(db, me, film, client.app.state.assets_dir)
        took.append(time.perf_counter() - start)
    print("attention: {:.0f} ms".format(min(took) * 1000))
    assert {line["kind"] for line in found["lines"]} == {"failed", "problem", "planned"} and len(found["lines"]) == 42   # problems: 40 in 2 modules
    assert min(took) < 0.2


def test_two_dismisses_at_once_both_stay_and_no_process_is_told_to_reload(client, monkeypatch):
    import threading
    ada, film = setup(client, members=False)
    db = db_of(client)
    told = []
    if db.shared is not None:
        monkeypatch.setattr(db.shared, "changed", lambda *a: told.append(a))
    keys = ["failed:{}".format(i) for i in range(8)]
    threads = [threading.Thread(target=attention.dismiss, args=(db, ada["id"], film, k, "0123456789abcdef")) for k in keys]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(attention.dismissed(db, ada["id"], film)) == sorted(keys)
    assert not [a for a in told if a and a[0] == "settings"]


def test_long_names_are_cut_the_director_gets_at_most_20_lines_and_lookups_stay_in_the_project(client):
    ada, film = setup(client, members=False)
    me, db = ada["id"], db_of(client)
    long = module_of(client, film, "M" * 200)
    for i in range(25):
        module_of(client, film, "Module {}".format(i))
    with as_everyone():
        ids = [r["id"] for r in db.all("SELECT id FROM projects WHERE parent_id = ?", (film,))]
    for module in ids:
        job(client, me, module, "failed", at=time.time() - 5)
    said = attention.for_director(db, me, film)
    assert len(said) == attention.DIRECTOR_LINES and all(len(line) < 120 for line in said)
    assert attention._quoted("M" * 200) == "“" + "M" * 59 + "…”"
    # a result of another project, named by a card here, counts as gone here
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    elsewhere = made(client, me, "Elsewhere", kind="image")
    with as_everyone():
        db.run("UPDATE generations SET project_id = ? WHERE id = ?", (other, elsewhere))
    conversations.write(db, me, long, "t1", {"runs": [{"turn": "a", "state": "proposed",
                                                      "steps": [step(1, uses=[{"id": elsewhere, "name": "Their still", "kind": "image"}])]}], "rev": 1})
    assert lines(client, me, film)["gone"]["text"] == "“Their still” is gone"


def test_a_thousand_failed_jobs_are_looked_at_quickly(client):
    ada, film = setup(client, members=False)
    me, db = ada["id"], db_of(client)
    modules = [module_of(client, film, "Module {}".format(i)) for i in range(20)]
    with as_everyone():
        for n in range(1000):
            settings = json.dumps({"workflow": "image/x", "prompt": "prompt {}".format(n), "shot": {"id": "s{}".format(n), "take": 1}})
            db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, created, project_id) "
                   "VALUES (?, ?, 'S', 'image/x', 'image', ?, ?, now() - make_interval(secs => ?), ?)",
                   ("x{}".format(n), me, settings, "failed" if n % 2 else "done", 2000 - n, modules[n % 20]))
    attention.shown(db, me, film)
    took = []
    for _ in range(3):
        start = time.perf_counter()
        found = attention.shown(db, me, film)
        took.append(time.perf_counter() - start)
    print("1,000 jobs: {:.0f} ms".format(min(took) * 1000))
    assert len(found["lines"]) == 10 and min(took) < 0.2   # the failed ones are in 10 modules
