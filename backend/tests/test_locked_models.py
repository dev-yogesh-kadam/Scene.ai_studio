"""Task 34 (31-locked-paid-models.md): paid models shown locked for organizations on "ComfyUI models only", and every
organization moved there (migration 0049).

- The lists keep the paid models, after the others, each `locked: "purchase"`, with the pop-up's words from the server
  (the Owner's or the others'); a model off for the whole Studio or for admins only stays hidden. Both lists exactly as
  before; Paid API models only as Task 31.
- A locked model is still refused everywhere (Task 31's refusal, unchanged): the estimate, a job sent straight to the
  server, a plan, the approval card. Nothing is charged. It is never a default, and never offered to the agent; the
  agent is told the words only when the user names one, with a ComfyUI model of the same kind to offer.
- Giving a plan in the console can open the paid models (change to Both) in the same transaction, audited; a free
  amount never changes the choice.
- A new organization starts on ComfyUI models only; 0049 moves every one there and its downgrade restores each one's
  choice; a waiting paid job of a moved organization stops with its credits back once.

The fakes of test_org_models.py: the tests' provider counts as a paid API, a second fake provider of the kind "comfyui"."""

import json
import time

import psycopg
import pytest

from orgs_help import my_org, org_balance, put_in_org, user_id
from scene import model_rules, org_plan, schema
from scene.api import step_card
from scene.db import as_everyone
from scene.versions import set_audience
from test_api import ADMIN, JOB, after, console, post_job, register
import fake_models
from test_org_models import (COMFY_IMAGE, COMFY_VIDEO, PAID_IMAGE, PAID_VIDEO, agent_turn, choose, comfy_job, ids,
                             job_count, listed, locked_ids, studio, with_comfy)  # noqa: F401 (studio: a fixture)
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, as_

PURCHASE_TEXT = "Seedance 2.5 is a paid model. Ada's team can use ComfyUI models now."


def org_id_of(client, ref):
    with as_everyone():
        return client.app.state.db.one("SELECT id FROM organizations WHERE ref = ?", (ref,))["id"]


def source_of_org(client, ref):
    with as_everyone():
        return client.app.state.db.one("SELECT model_source FROM organizations WHERE ref = ?", (ref,))["model_source"]


# ---------------------------------------------------------------- the lists

def test_comfyui_only_lists_the_paid_models_locked_and_last_with_the_owners_words(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    found = listed(client, project=film)
    rows = found["workflows"]
    first_locked = next(i for i, w in enumerate(rows) if w.get("locked"))
    assert all(w.get("locked") == "purchase" for w in rows[first_locked:])          # every locked one after the others
    assert ids(found) == {COMFY_VIDEO, COMFY_IMAGE} and {PAID_VIDEO, PAID_IMAGE} <= locked_ids(found)
    assert found["default"] == COMFY_VIDEO                                            # never a locked one
    assert set(found["models"]["locked"]) == locked_ids(found)
    assert found["models"]["purchase"] == {
        "title": "Purchase credits to use this model",
        "text": "{model} is a paid model. Ada's team can use ComfyUI models now.",
        "ask": "Pick a plan and contact the Scene.ai team to open paid models."}       # Ada is its Owner
    assert listed(client, org=ref)["models"]["locked"] == found["models"]["locked"]    # Create: the organization shown now


def test_someone_who_isnt_the_owner_is_told_to_ask_the_owner(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    register(client, name="Bob", email=BOB["email"], password=BOB["password"])
    as_(client, ADMIN)
    put_in_org(client, ref, BOB, role="member")
    as_(client, BOB)
    found = listed(client, org=ref)
    assert PAID_VIDEO in locked_ids(found)
    assert found["models"]["purchase"]["ask"] == "Ask the Owner of Ada's team to purchase credits."


def test_a_model_off_for_the_studio_or_for_admins_only_stays_hidden(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    with as_everyone():
        set_audience(client.app.state.db, PAID_IMAGE, "admins")
        set_audience(client.app.state.db, "video/@kling_4_0", "off")
    found = listed(client, project=film)                                              # Ada is a Studio admin
    every = {w["id"] for w in found["workflows"]}
    assert PAID_IMAGE not in every and "video/@kling_4_0" not in every and PAID_VIDEO in locked_ids(found)


def test_both_lists_exactly_as_before_and_paid_only_as_task_31(client, studio):
    ref, film = studio
    both = listed(client, project=film)
    assert not locked_ids(both) and both["models"]["locked"] == [] and both["models"]["need_credits"] == {}
    assert "purchase" not in both["models"] and all("locked" not in w for w in both["workflows"])
    choose(client, ref, "paid")
    paid = listed(client, project=film)
    assert not locked_ids(paid) and COMFY_VIDEO not in {w["id"] for w in paid["workflows"]}   # hidden, as Task 31


def test_one_person_in_two_organizations_sees_each_ones_locks(client, studio):
    ref, film = studio
    register(client, name="Bob", email=BOB["email"], password=BOB["password"])
    bob_org = my_org(client)["ref"]
    as_(client, ADMIN)
    put_in_org(client, ref, BOB, role="member")
    choose(client, ref, "comfyui")                                                    # Bob's own stays on Both
    as_(client, BOB)
    assert PAID_VIDEO in locked_ids(listed(client, org=ref))
    assert not locked_ids(listed(client, org=bob_org)) and PAID_VIDEO in ids(listed(client, org=bob_org))
    assert PAID_VIDEO in locked_ids(listed(client, org=ref))                          # and back again


# ---------------------------------------------------------------- a locked model can't be used

def test_a_locked_model_is_still_refused_everywhere_and_nothing_is_charged(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    words = "This model isn't available in Ada's team. Choose another one."           # Task 31's refusal, unchanged
    before, jobs_before = org_balance(client), job_count(client)
    price = client.post("/api/estimate", json=dict(JOB, project_id=film))
    assert price.status_code == 409 and price.json()["detail"] == words
    made = post_job(client, project_id=film)                                         # an old pin or saved setting, sent straight
    assert made.status_code == 409 and made.json()["detail"] == words
    step = {"name": "one", "kind": "video", "settings": dict(JOB, project_id=film)}
    plan = client.post("/api/agent/plans", json={"steps": [step], "project_id": film, "tab": "agent"})
    assert plan.status_code == 409 and plan.json()["detail"] == words
    card = client.post("/api/agent/step", json={"step": {"settings": comfy_job(film)}, "change": {"workflow": PAID_VIDEO}})
    assert card.status_code == 409
    assert org_balance(client) == before and job_count(client) == jobs_before


def test_the_card_menu_never_prices_a_locked_model(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    step = {"settings": comfy_job(film), "credits": 4,
            "menu": {"workflows": [{"id": COMFY_VIDEO, "title": "H3 test", "kind": "video"},
                                   {"id": PAID_VIDEO, "title": "Seedance 2.5", "kind": "video", "locked": "purchase"}]}}
    found = client.portal.call(step_card.menu_of, client.app.state, film, [], step, None, True)
    assert found[PAID_VIDEO] == {"locked": "purchase"}


# ---------------------------------------------------------------- the agent

def test_the_agent_gets_no_locked_model_and_sees_it_only_marked_locked(client, studio, monkeypatch):
    ref, film = studio
    choose(client, ref, "comfyui")
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "Make a video of a red kite", "project_id": film})
    assert not set(seen["ids"]) & {PAID_VIDEO, PAID_IMAGE} and COMFY_VIDEO in seen["ids"]
    assert "never bring one up yourself" in seen["message"]
    # the user's rule (31 Dec, Task 51): on ComfyUI models only the agent never sees a locked or paid model, unasked
    assert "Seedance" not in seen["message"] and "LOCKED" not in seen["message"]
    assert "no usable model fits" in seen["message"]   # the paid-model rule does not apply here


def test_the_agent_asked_for_a_locked_model_by_name_is_told_only_that_it_cant_be_used_here(client, studio, monkeypatch):
    ref, film = studio
    choose(client, ref, "comfyui")
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "Make a video of a red kite with Seedance 2.5",
                                               "project_id": film})
    assert PAID_VIDEO not in seen["ids"]
    line = next(x for x in seen["message"].splitlines() if x.startswith("The user named Seedance 2.5"))
    assert "can't be used in this organization" in line and "offer no other model" in line
    assert "H3 test" not in line and PURCHASE_TEXT not in line
    assert "LOCKED" not in seen["message"]   # still no list of the locked models
    others = [x for x in seen["message"].splitlines() if "Seedance" in x and not x.startswith("The user named")]
    assert all("Seedance 2.5" in x and "Seedance 2.6" not in x for x in others)   # only the model the user named
    assert "suggest one of the same kind" not in seen["message"]   # nothing offered in its place on ComfyUI only


# ---------------------------------------------------------------- a plan that opens the paid models

def plan_setup(client):
    desk = console(client)
    plan = desk.post("/api/admin/pricing/packages", json={"name": "Team", "price_inr": 1999, "credits": 20000,
                                                          "bonus_credits": 1000})
    assert plan.status_code == 200, plan.text
    return desk, plan.json()["id"]


def give(desk, ref, plan, expect=0, **extra):
    return desk.post("/api/admin/organizations/%s/credits" % ref,
                     json=dict({"plan": plan, "note": "Team plan", "expect": expect, "amount": 21000, "price_inr": 1999}, **extra))


def audit_details(desk):
    return [e["detail"] for e in desk.get("/api/admin/audit").json()["entries"] if e["action"] == "Gave a plan to an organization"]


def test_a_plan_with_the_box_ticked_opens_the_paid_models_with_it(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    desk, plan = plan_setup(client)
    before = org_balance(client)
    found = give(desk, ref, plan, open_models=True)
    assert found.status_code == 200, found.text
    assert found.json()["models_opened"] is True and source_of_org(client, ref) == "both"
    assert org_balance(client) == before + 21000
    assert audit_details(desk)[0].endswith("· models: ComfyUI models only → Both")
    changes = [e["detail"] for e in desk.get("/api/admin/audit").json()["entries"]
               if e["action"] == "Changed which models an organization may use"]
    assert changes[0] == "ComfyUI models only → Both; with plan Team"                 # findable by Task 31's action
    assert PAID_VIDEO in ids(listed(client, project=film))                           # open at once
    again = give(desk, ref, plan, open_models=True)                                   # pressed twice: the plan is given once
    assert again.status_code == 409 and org_balance(client) == before + 21000


def test_a_plan_with_the_box_off_or_a_free_amount_keeps_comfyui_only(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    desk, plan = plan_setup(client)
    found = give(desk, ref, plan, open_models=False)
    assert found.status_code == 200 and found.json()["models_opened"] is False
    assert source_of_org(client, ref) == "comfyui" and "models:" not in audit_details(desk)[0]
    free = desk.post("/api/admin/organizations/%s/credits" % ref, json={"amount": 500, "note": "Free credits"})
    assert free.status_code == 200 and source_of_org(client, ref) == "comfyui"
    choose(client, ref, "paid")                                                       # the box changes only ComfyUI only
    assert give(desk, ref, plan, expect=1, open_models=True).json()["models_opened"] is False
    assert source_of_org(client, ref) == "paid"


def test_a_plan_failing_halfway_leaves_the_credits_the_plan_and_the_choice_as_they_were(client, studio, monkeypatch):
    ref, film = studio
    choose(client, ref, "comfyui")
    desk, plan = plan_setup(client)
    before = org_balance(client)

    def broken(*args, **kwargs):
        raise RuntimeError("the credit log could not be written")
    monkeypatch.setattr(client.app.state.credits, "_log", broken)
    with pytest.raises(RuntimeError):
        org_plan.give(client.app.state.db, client.app.state.credits, org_id_of(client, ref), plan,
                      user_id(client, ADMIN["email"]), "Team plan", 0, 21000, 1999, open_models=True)
    monkeypatch.undo()
    with as_everyone():
        row = client.app.state.db.one("SELECT model_source, plan_name, plan_seq FROM organizations WHERE ref = ?", (ref,))
    assert row == {"model_source": "comfyui", "plan_name": None, "plan_seq": 0} and org_balance(client) == before


# ---------------------------------------------------------------- new organizations, the migration, waiting jobs

@pytest.mark.models_as_made
def test_a_new_organization_starts_on_comfyui_only(client):
    register(client)
    ref = client.post("/api/orgs", json={"name": "Kite Films"}).json()["ref"]
    assert source_of_org(client, ref) == "comfyui"
    assert source_of_org(client, my_org(client)["ref"]) == "comfyui"
    preview = console(client).get("/api/admin/organizations/{}/models".format(ref)).json()
    assert preview["current"] == "comfyui" and preview["new_orgs"] == "New organizations start on ComfyUI models only."


def test_a_waiting_paid_job_of_a_moved_organization_stops_with_its_credits_back_once(client, studio, monkeypatch):
    ref, film = studio
    state = client.app.state
    router = state.router
    real_pick = router.pick
    monkeypatch.setattr(router, "pick", lambda model, *a, **k: (None, "") if model == "seedance_2_5" else real_pick(model, *a, **k))
    before = org_balance(client)
    waiting = post_job(client, project_id=film).json()                                # waits: no key is free for it
    time.sleep(0.3)
    with as_everyone():
        assert state.db.one("SELECT status FROM jobs WHERE id = ?", (waiting["id"],))["status"] == "queued"
    with as_everyone():                                                               # what 0049 does to every organization
        state.db.run("UPDATE organizations SET model_source = 'comfyui' WHERE ref = ?", (ref,))
    state.jobs._wake()
    stopped = after(client, waiting["id"])
    assert stopped["status"] == "failed" and stopped["reason"] == "This model isn't available in Ada's team. Choose another one."
    assert org_balance(client) == before
    state.jobs._wake()
    time.sleep(0.3)
    with as_everyone():
        refunds = state.db.all("SELECT amount FROM credit_events WHERE job_id = ? AND reason = 'refund'", (waiting["id"],))
    assert [r["amount"] for r in refunds] == [waiting["credits"]] and org_balance(client) == before


def test_0049_moves_every_organization_to_comfyui_and_back_restores_each_ones_choice(scratch):  # noqa: F811
    def rows():
        with psycopg.connect(scratch) as conn:
            conn.execute("SELECT set_config('app.user_id', 'all', false)")
            return dict(conn.execute("SELECT ref, model_source FROM organizations ORDER BY ref").fetchall())

    def default():
        with psycopg.connect(scratch) as conn:
            return conn.execute("SELECT column_default FROM information_schema.columns WHERE table_name = 'organizations' "
                                "AND column_name = 'model_source'").fetchone()[0]

    schema.upgrade(scratch, "0048")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        for ref, choice in (("ORGaaaaaaaaaaaaa", "both"), ("ORGbbbbbbbbbbbbb", "paid"), ("ORGccccccccccccc", "comfyui")):
            conn.execute("INSERT INTO organizations (ref, name, created, model_source) VALUES (%s, %s, now(), %s)",
                         (ref, ref, choice))
    for _ in range(2):                                                                # up, down, up, down
        schema.upgrade(scratch, "0049")
        assert set(rows().values()) == {"comfyui"} and "comfyui" in default()
        with psycopg.connect(scratch, autocommit=True) as conn:                       # one made after the change
            conn.execute("SELECT set_config('app.user_id', 'all', false)")
            conn.execute("INSERT INTO organizations (ref, name, created) VALUES ('ORGddddddddddddd', 'New', now()) "
                         "ON CONFLICT DO NOTHING")
        assert rows()["ORGddddddddddddd"] == "comfyui"
        schema.downgrade(scratch, "0048")
        assert rows() == {"ORGaaaaaaaaaaaaa": "both", "ORGbbbbbbbbbbbbb": "paid", "ORGccccccccccccc": "comfyui",
                          "ORGddddddddddddd": "comfyui"} and "both" in default()
    schema.upgrade(scratch, "0049")
    assert set(rows().values()) == {"comfyui"}
    schema.downgrade(scratch, "0048")
    assert rows()["ORGbbbbbbbbbbbbb"] == "paid"


def test_the_rule_words():
    assert model_rules.locked("comfyui", "paid") == "purchase"
    assert model_rules.locked("comfyui", "comfyui") is None and model_rules.locked("both", "paid") is None
    assert model_rules.locked("paid", "comfyui") is None and model_rules.locked("comfyui", None) is None
    assert model_rules.NEW_ORG_CHOICE == "comfyui"


# ---------------------------------------------------------------- the start's sweep, and a real new organization

def test_the_start_stops_a_waiting_paid_job_of_a_moved_organization_once(client, studio, monkeypatch):
    ref, film = studio
    state = client.app.state
    router = state.router
    real_pick = router.pick
    monkeypatch.setattr(router, "pick", lambda model, *a, **k: (None, "") if model == "seedance_2_5" else real_pick(model, *a, **k))
    state.jobs.pause(True)                                                            # the queue never looks at it here
    before = org_balance(client)
    waiting = post_job(client, project_id=film).json()
    comfy = client.post("/api/jobs", data={"settings": json.dumps(comfy_job(film))}).json()
    with as_everyone():                                                               # what 0049 does
        state.db.run("UPDATE organizations SET model_source = 'comfyui' WHERE ref = ?", (ref,))
    assert client.portal.call(state.jobs.stop_moved) == 1                             # main.py's lifespan calls it at the start
    with as_everyone():
        rows = {r["id"]: r for r in state.db.all("SELECT id, status, error FROM jobs WHERE id IN (?, ?)",
                                                 (waiting["id"], comfy["id"]))}
    assert rows[waiting["id"]]["status"] == "failed" and "isn't available in Ada's team" in rows[waiting["id"]]["error"]
    assert rows[comfy["id"]]["status"] == "queued"                                    # a ComfyUI job waits on
    assert org_balance(client) == before - comfy["credits"]                           # the paid one's credits back
    assert client.portal.call(state.jobs.stop_moved) == 0                             # again: nothing, no second refund
    with as_everyone():
        refunds = state.db.all("SELECT amount FROM credit_events WHERE job_id = ? AND reason = 'refund'", (waiting["id"],))
    assert [r["amount"] for r in refunds] == [waiting["credits"]]
    state.jobs.pause(False)


def test_the_start_calls_the_sweep():
    import inspect
    from scene import main
    assert "stop_moved()" in inspect.getsource(main)


@pytest.fixture
def fresh(client, monkeypatch):
    """A real new account and organization, as made now (ComfyUI models only), with the paid fake and a ComfyUI one."""
    monkeypatch.setitem(model_rules.KIND_SOURCE, fake_models.KIND, "paid")
    register(client)
    ref = my_org(client)["ref"]
    with_comfy(client)
    film = client.post("/api/projects", json={"name": "Film", "org": ref}).json()["id"]
    assert source_of_org(client, ref) == "comfyui"
    return ref, film


@pytest.mark.models_as_made
def test_a_fresh_organizations_agent_gets_comfyui_models_and_the_words_for_a_voiceover(client, fresh, monkeypatch):
    ref, film = fresh
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "Make a voiceover of a short poem", "project_id": film})
    assert COMFY_VIDEO in seen["ids"] and not set(seen["ids"]) & {PAID_VIDEO, PAID_IMAGE}
    assert all(not w.startswith("audio/") for w in seen["ids"])                     # no voice model it may use
    assert "the voice models need purchased credits" in seen["message"]
    assert "Pick a plan and contact the Scene.ai team to open paid models." in seen["message"]


@pytest.mark.models_as_made
def test_a_fresh_organizations_default_is_never_a_locked_model(client, fresh, monkeypatch):
    ref, film = fresh
    monkeypatch.setattr(client.app.state.settings, "default_workflow", PAID_VIDEO)    # the Studio's default is paid
    for found in (listed(client, project=film), listed(client, org=ref)):            # the canvas, and Create / quick actions
        assert found["default"] == COMFY_VIDEO and PAID_VIDEO in locked_ids(found)
    assert post_job(client, project_id=film).status_code == 409                       # a remembered pick: refused
