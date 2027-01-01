"""Task 54 against the real ComfyUI on Zoro (free, asked for by the user on 1 Jan 2027): two small real pictures land in
the model record, and a ComfyUI model whose server does not answer is said on a plan step with the nearest usable
model, nothing started on it. No Claude, no paid API. Run alone, asked for: SCENE_COMFYUI_LIVE=1 pytest tests/test_task54_real.py (marked real_comfyui).
"""

import os
import time

import httpx
import pytest

from scene import model_down, model_record
from scene.db import as_everyone
from scene.providers import registry

# Real jobs on Zoro: only when asked for (SCENE_COMFYUI_LIVE=1), never in a normal or full run (as test_comfyui_provider)
pytestmark = [pytest.mark.real_comfyui, pytest.mark.no_models,
              pytest.mark.skipif(os.environ.get("SCENE_COMFYUI_LIVE") != "1",
                                 reason="SCENE_COMFYUI_LIVE=1 sends real jobs to ComfyUI on Zoro")]

ZORO = "http://192.168.1.38:8188"
DEAD = "http://127.0.0.1:9"
FAST = "image/@image_t2i_krea2_turbo"   # 8 steps, Draft: the quickest picture Zoro offers
GONE = "image/@image_t2i_flux3_klein"   # moved to a server that does not answer
WAIT = 15 * 60                          # the first job after a switch of models loads them first


def jobs_now(state):
    with as_everyone():
        return state.db.all("SELECT id, workflow, status, error, settings FROM jobs ORDER BY created")


def finished(client, job_id):
    end = time.time() + WAIT
    while time.time() < end:
        job = next(j for j in client.get("/api/jobs").json()["jobs"] if j["id"] == job_id)
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(2)
    raise AssertionError("job {} did not finish in {} s".format(job_id, WAIT))


def comfyui(state, name, url):
    provider_id = registry.add_provider(state.db, "comfyui", name, base_url=url)
    provider = registry.provider(state.db, provider_id)
    with as_everyone():
        key = state.db.one("SELECT * FROM provider_keys WHERE provider_id = ?", (provider_id,))
    return provider, key


def test_real_jobs_land_in_the_record_and_a_silent_server_is_said_with_the_nearest(client):
    from orgs_help import quick_id
    from test_api import console, register
    if httpx.get(ZORO + "/system_stats", timeout=8).status_code != 200:
        pytest.skip("Zoro's ComfyUI does not answer")
    state = client.app.state
    register(client)
    project = quick_id(client)
    real, real_key = comfyui(state, "Zoro", ZORO)
    said = client.portal.call(state.router.check_key, real, real_key)
    assert said["ok"] and said["models"] > 1, said
    state.router.forget()
    state.catalog.providers.read_at = 0.0

    # 1. two real pictures, the cheapest: Krea 2 Turbo at Draft
    made = []
    for n, words in enumerate(("A red apple on a wooden table", "A blue cup on a wooden table")):
        answer = client.post("/api/jobs", data={"settings": __import__("json").dumps(
            {"workflow": FAST, "values": {"100:value": words}, "options": {"quality": "draft"}})})
        assert answer.status_code == 200, answer.text
        made.append(answer.json()["id"])
    started = time.time()
    done = [finished(client, j) for j in made]
    print("\nreal jobs: {} in {:.0f} s".format([(j["id"], j["status"], round((j["finished"] or 0) - (j["started"] or 0), 1),
                                                   round((j["started"] or 0) - (j["created"] or 0), 1)) for j in done],
                                                 time.time() - started))
    assert all(j["status"] == "done" for j in done), [j.get("reason") for j in done]
    found = model_record.measure(state.db, 7)[FAST]
    print("record:", found["times"], found["outcome"])
    assert found["outcome"]["done"] == 2 and found["outcome"]["failed"] == 0 and found["times"]["jobs"] == 2
    assert found["times"]["usual"] is None and found["outcome"]["rate"] is None   # under 20: "Too few to say"
    page = console(client).get("/api/admin/workflows/record?days=7").json()["models"][FAST]
    assert page["times"]["jobs"] == 2 and page["times"]["usual"] is None and page["times"]["wait"] is None
    assert model_record.line_of(found) == ""                                       # nothing for the agent yet
    with as_everyone():
        raw = state.db.one("SELECT COUNT(*) AS n, MIN(extract(epoch FROM finished - started)) AS run, "
                           "MIN(extract(epoch FROM started - created)) AS wait FROM jobs WHERE workflow = ? "
                           "AND status = 'done'", (FAST,))
    assert raw["n"] == 2 and raw["run"] > 0 and raw["wait"] >= 0                   # the run and the queue apart

    # 2. FLUX 3 Klein's only server does not answer (a closed port): said on its step, with the nearest usable model
    dead, dead_key = comfyui(state, "Silent", DEAD)
    with as_everyone():
        row = state.db.one("SELECT * FROM provider_models WHERE model_id = 'image_t2i_flux3_klein'")
        state.db.run("UPDATE provider_models SET provider_id = ?, key_id = ? WHERE model_id = 'image_t2i_flux3_klein'",
                     (dead["id"], dead_key["id"]))
    assert row is not None
    checked = client.portal.call(state.router.check_key, dead, dead_key)
    assert not checked["ok"], checked
    state.router.forget()
    state.catalog.providers.read_at = 0.0
    model_down.forget()
    reason = model_down.reason_of(model_down.read(state.db), GONE)
    with as_everyone():
        key_now = state.db.one("SELECT status, last_error FROM provider_keys WHERE id = ?", (dead_key["id"],))
    print("silent key:", key_now, "->", reason)
    assert reason == "not_answering"
    assert model_down.reason_of(model_down.read(state.db), FAST) is None           # the real server's models are fine

    from scene.api import workspace
    with as_everyone():
        me = state.db.one("SELECT * FROM users WHERE email = 'ada@example.com'")
    menu = [w for w in client.portal.call(workspace._menu, state, me, project) if w["kind"] == "image"]
    before = len(jobs_now(state))
    step = {"name": "Apple", "workflow_title": "FLUX 3 Image Klein", "kind": "image", "uses": [], "start": None, "after": None,
            "settings": {"workflow": GONE, "values": {"100:value": "A red apple"}, "options": {"quality": "draft"},
                         "project_id": project, "name": "Apple"},
            "menu": {"workflows": menu}}
    client.portal.call(model_down.mark_step, state, project, [], step, me["id"])
    print("step down:", step.get("down"))
    assert step["down"]["said"] == "FLUX 3 Image Klein is not answering."
    near = step["down"]["nearest"]
    assert near and near["id"] != GONE and near["id"].startswith("image/@") and near["paid"] is False
    assert step["settings"]["workflow"] == GONE and len(jobs_now(state)) == before   # nothing started on it, no switch
