"""Task 31 (28-organization-page-models.md, part B): which generation models an organization may use. Both (as before),
ComfyUI models only, or Paid API models only, saved in organizations.model_source (migration 0048) and enforced by one
rule on the server (model_rules.py): the lists and pickers, the estimate, creating a job, plans, the approval card's
menu, stills, the agent's models, retakes, the last check before each send, and waiting jobs when it changes.

Fake providers only: the tests' own model provider (studio_models.py) counts as a paid API here (its kind is set to
"paid" for the test), and a second fake provider of the real kind "comfyui" offers two ComfyUI models."""

import json
import time

import psycopg
import pytest

import fake_models
from fake_models import FakeModels
from orgs_help import my_org, org_balance, put_in_org
from scene import model_rules, schema
from scene.api import workspace
from scene.db import as_everyone
from scene.jobs import JobError, model_lock
from scene.providers import base, registry
from studio_models import _image, _video
from test_api import ADMIN, JOB, after, console, post_job, register
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, as_

COMFY_VIDEO = "video/@h3_test"
COMFY_IMAGE = "image/@flux_test"
PAID_VIDEO = JOB["workflow"]            # video/@seedance_2_5, of the tests' provider (paid here)
PAID_IMAGE = "image/@nano_banana_pro"
PROMPT = next(iter(JOB["values"]))


def with_comfy(client):
    """A second fake provider, of the kind "comfyui", with a video and a picture model."""
    state = client.app.state
    fake = FakeModels(models=[_video("h3_test", "H3 test", (2, 10), ("720p",), ("16:9", "9:16")),
                              _image("flux_test", "Flux test", ("1K",))], live=("", None, "comfy-key"))
    provider_id = registry.add_provider(state.db, "comfyui", "Zoro test", base_url="http://127.0.0.1:1")
    with as_everyone():
        key_id = state.db.one("SELECT id FROM provider_keys WHERE provider_id = ?", (provider_id,))
    key_id = key_id["id"] if key_id else registry.add_key(state.db, provider_id, "comfy-key", "tests", status="ok")
    registry.save_models(state.db, provider_id, key_id, fake.offered)
    state.router.adapters[provider_id] = fake
    state.router.forget()
    state.catalog.providers.read_at = 0.0
    return fake


@pytest.fixture
def studio(client, monkeypatch):
    """Ada (a Studio admin) with her organization ("Ada's team", 500 credits) and a project "Film" in it; the tests'
    provider counts as a paid API, and a ComfyUI provider is added. Returns (org ref, project id)."""
    monkeypatch.setitem(model_rules.KIND_SOURCE, fake_models.KIND, "paid")
    register(client)
    ref = my_org(client)["ref"]
    with_comfy(client)
    film = client.post("/api/projects", json={"name": "Film", "org": ref}).json()["id"]
    return ref, film


def choose(client, ref, source, was=None):
    found = console(client).put("/api/admin/organizations/{}/models".format(ref),
                                json={"source": source, **({"was": was} if was else {})})
    assert found.status_code == 200, found.text
    return found.json()


def listed(client, **params):
    found = client.get("/api/workflows", params=params)
    assert found.status_code == 200, found.text
    return found.json()


def ids(found):
    """The models that can be chosen (Task 34: a paid model shown locked is listed, but is no choice)."""
    return {w["id"] for w in found["workflows"] if not w.get("locked")}


def locked_ids(found):
    return {w["id"] for w in found["workflows"] if w.get("locked")}


def comfy_job(project, **extra):
    return dict({"workflow": COMFY_VIDEO, "values": {PROMPT: "She waves."}, "options": {}, "project_id": project}, **extra)


def job_count(client):
    with as_everyone():
        return client.app.state.db.one("SELECT COUNT(*) AS n FROM jobs")["n"]


# ---------------------------------------------------------------- what counts as what

def test_each_provider_kind_counts_as_comfyui_or_paid_and_every_paid_adapter_is_paid():
    assert model_rules.KIND_SOURCE == {"comfyui": "comfyui", "openrouter": "paid", "elevenlabs": "paid"}
    from scene.providers import comfyui, elevenlabs, openrouter
    assert getattr(openrouter.OpenRouter, "paid_api", False) and getattr(elevenlabs.ElevenLabs, "paid_api", False)
    assert not getattr(comfyui.ComfyUI, "paid_api", False)
    for kind in base.MODEL_KINDS:   # every real model kind is one or the other (the tests' own kind is neither)
        assert kind == fake_models.KIND or model_rules.kind_source(kind) in ("comfyui", "paid")


def test_a_model_is_what_its_providers_are_and_neither_when_they_disagree_or_cant_be_told():
    def wf(kinds, comfy=False):
        return {"id": "video/@x", "profile": {"provider": {"kinds": kinds, "comfy": comfy, "capability": "text_to_video"}}}
    assert model_rules.source_of(wf(["comfyui"], comfy=True)) == "comfyui"
    assert model_rules.source_of(wf(["openrouter"])) == "paid"
    assert model_rules.source_of(wf(["elevenlabs"])) == "paid"
    assert model_rules.source_of(wf(["comfyui", "openrouter"])) is None    # offered by both kinds: can't be told
    assert model_rules.source_of(wf(["something_new"])) is None
    assert model_rules.source_of(wf([])) is None and model_rules.source_of(None) is None
    for choice in ("comfyui", "paid"):
        assert not model_rules.allows(choice, None)                       # neither: refused when narrowed
    assert model_rules.allows("both", None) and model_rules.allows("both", "paid")
    assert not model_rules.is_model("edit/motion") and model_rules.is_model("video/@seedance_2_5")


def test_the_providers_kinds_are_kept_with_each_model(client, studio):
    providers = client.app.state.catalog.providers
    client.get("/api/workflows")
    assert providers.get(PAID_VIDEO)["profile"]["provider"]["kinds"] == [fake_models.KIND]
    assert providers.get(COMFY_VIDEO)["profile"]["provider"]["kinds"] == ["comfyui"]
    assert model_rules.source_of(providers.get(COMFY_IMAGE)) == "comfyui"
    assert model_rules.source_of(providers.get(PAID_IMAGE)) == "paid"


# ---------------------------------------------------------------- Both: as before

def test_both_lists_prices_and_makes_everything_as_before(client, studio):
    ref, film = studio
    every = listed(client)
    assert every["models"]["choice"] == "both" and every["models"]["none_left"] == {}
    assert {PAID_VIDEO, COMFY_VIDEO, PAID_IMAGE, COMFY_IMAGE} <= ids(every)
    assert ids(listed(client, project=film)) == ids(every) and every["default"] == listed(client, project=film)["default"]
    assert client.post("/api/estimate", json=dict(JOB, project_id=film)).status_code == 200
    queued = post_job(client, project_id=film).json()
    assert after(client, queued["id"])["status"] == "done"
    comfy = client.post("/api/jobs", data={"settings": json.dumps(comfy_job(film))}).json()
    made = after(client, comfy["id"])
    assert made["status"] == "done", (made.get("error"), made.get("reason"))


# ---------------------------------------------------------------- ComfyUI only

def test_comfyui_only_lists_prices_and_makes_only_comfyui_models(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    found = listed(client, project=film)
    assert ids(found) == {COMFY_VIDEO, COMFY_IMAGE}
    assert found["default"] == COMFY_VIDEO and found["models"]["choice"] == "comfyui"
    # Task 34: the paid models are listed after them, locked; a kind with only those says they need purchased credits
    assert PAID_VIDEO in locked_ids(found) and PAID_IMAGE in locked_ids(found)
    assert found["models"]["need_credits"]["voice"] == "These need purchased credits."
    assert "voice" not in found["models"]["none_left"]
    assert ids(listed(client, org=ref)) == {COMFY_VIDEO, COMFY_IMAGE}     # Create: the organization shown now
    words = "This model isn't available in Ada's team. Choose another one."
    price = client.post("/api/estimate", json=dict(JOB, project_id=film))
    assert price.status_code == 409 and price.json()["detail"] == words
    before, jobs_before = org_balance(client), job_count(client)
    refused = post_job(client, project_id=film)                        # sent straight to the API: refused, nothing charged
    assert refused.status_code == 409 and refused.json()["detail"] == words
    assert org_balance(client) == before and job_count(client) == jobs_before
    comfy = client.post("/api/jobs", data={"settings": json.dumps(comfy_job(film))})
    assert comfy.status_code == 200, comfy.text
    assert after(client, comfy.json()["id"])["status"] == "done"


def test_paid_only_lists_prices_and_makes_only_paid_models(client, studio):
    ref, film = studio
    choose(client, ref, "paid")
    found = listed(client, project=film)
    assert COMFY_VIDEO not in ids(found) and COMFY_IMAGE not in ids(found) and {PAID_VIDEO, PAID_IMAGE} <= ids(found)
    assert found["models"]["none_left"] == {}
    refused = client.post("/api/jobs", data={"settings": json.dumps(comfy_job(film))})
    assert refused.status_code == 409 and "isn't available in Ada's team" in refused.json()["detail"]
    assert after(client, post_job(client, project_id=film).json()["id"])["status"] == "done"


def test_a_model_that_fits_neither_is_refused_for_a_narrowed_organization(client, studio, monkeypatch):
    ref, film = studio
    monkeypatch.delitem(model_rules.KIND_SOURCE, fake_models.KIND)      # the tests' provider: neither ComfyUI nor paid
    choose(client, ref, "paid")
    assert ids(listed(client, project=film)) == set()
    assert post_job(client, project_id=film).status_code == 409
    preview = console(client).get("/api/admin/organizations/{}/models".format(ref)).json()
    assert PAID_VIDEO in {m["id"] for m in preview["neither"]}
    choose(client, ref, "both")
    assert post_job(client, project_id=film).status_code == 200


# ---------------------------------------------------------------- plans, the approval card, stills, retakes, the agent

def test_a_plan_on_a_model_that_isnt_allowed_is_refused_never_swapped(client, studio):
    ref, film = studio
    choose(client, ref, "comfyui")
    step = {"name": "one", "kind": "video", "settings": dict(JOB, project_id=film)}
    plan = client.post("/api/agent/plans", json={"steps": [step], "project_id": film, "tab": "agent"})
    assert plan.status_code == 409 and "isn't available in Ada's team" in plan.json()["detail"]
    ok = client.post("/api/agent/plans", json={"steps": [dict(step, settings=comfy_job(film))], "project_id": film, "tab": "agent"})
    assert ok.status_code == 200, ok.text


def test_an_approved_plan_whose_model_was_taken_away_asks_again_on_approve(client, studio):
    ref, film = studio
    step = {"name": "one", "kind": "video", "settings": dict(JOB, project_id=film)}
    plan = client.post("/api/agent/plans", json={"steps": [step], "project_id": film, "tab": "agent"}).json()
    choose(client, ref, "comfyui")
    approve = client.post("/api/agent/plans/{}/approve".format(plan["id"]))
    assert approve.status_code == 409 and "Choose another one" in approve.json()["detail"]


def test_the_card_menu_and_stills_hold_only_allowed_models(client, studio):
    ref, film = studio
    state = client.app.state
    me = client.get("/api/auth/me").json()
    run = client.portal.call
    choose(client, ref, "comfyui")
    menu = run(workspace._menu, state, me, film)
    assert {m["id"] for m in menu if not m.get("locked")} == {COMFY_VIDEO, COMFY_IMAGE}
    assert {PAID_VIDEO, PAID_IMAGE} <= {m["id"] for m in menu if m.get("locked") == "purchase"}   # Task 34: shown locked
    assert run(workspace._still_workflow, state, me, film) == COMFY_IMAGE
    choose(client, ref, "paid")
    assert {m["id"] for m in run(workspace._menu, state, me, film)} >= {PAID_VIDEO, PAID_IMAGE}
    assert not {COMFY_VIDEO, COMFY_IMAGE} & {m["id"] for m in run(workspace._menu, state, me, film)}
    assert run(workspace._still_workflow, state, me, film) != COMFY_IMAGE
    card = client.post("/api/agent/step", json={"step": {"settings": dict(JOB, project_id=film)},
                                                "change": {"workflow": COMFY_VIDEO}})
    assert card.status_code == 409


def test_a_retake_card_is_not_offered_on_a_model_no_longer_allowed(client, studio):
    ref, film = studio
    state, run = client.app.state, client.portal.call
    me = client.get("/api/auth/me").json()
    item = {"id": 1, "workflow": PAID_VIDEO, "settings": json.dumps(dict(JOB, project_id=film)), "project_id": film,
            "name": "Shot"}
    verdict = {"fix": {"prompt": "She waves again."}}
    assert run(workspace._retake, state, me, item, verdict, None) is not None
    choose(client, ref, "comfyui")
    assert run(workspace._retake, state, me, item, verdict, None) is None


def agent_turn(client, monkeypatch, body):
    seen = {}

    async def fake_tools(system, message, workflow_ids, tools, finishing=None, model=None, rounds=0, thread=None, web=False,
                         reply_chars=0):
        seen.update(message=message, ids=workflow_ids)
        return {"thought": "", "reply": "Fine.", "steps": [], "tokens": {}}

    async def fake_ask(system, message, workflow_ids, history=(), model=None, thread=None):
        seen.update(message=message, ids=workflow_ids)
        return {"thought": "", "reply": "Fine.", "steps": [], "tokens": {}}

    async def fake_describe(state, user_id, entries, **kwargs):
        return 0
    monkeypatch.setattr(client.app.state.agent, "ask_with_tools", fake_tools)
    monkeypatch.setattr(client.app.state.agent, "ask", fake_ask)
    monkeypatch.setattr(workspace.memory, "describe_missing", fake_describe)
    found = client.post("/api/agent/plan", json=body)
    assert found.status_code == 200, found.text
    return seen, found.json()


def test_the_agent_is_told_only_the_allowed_models_and_what_to_say(client, studio, monkeypatch):
    ref, film = studio
    choose(client, ref, "comfyui")
    seen, plan = agent_turn(client, monkeypatch, {"instruction": "Make a video of a red kite", "project_id": film,
                                                  "workflows": [PAID_VIDEO]})   # a pin it may no longer use
    assert set(seen["ids"]) <= {COMFY_VIDEO, COMFY_IMAGE} and COMFY_VIDEO in seen["ids"]
    assert "This model isn't available in Ada's team. Choose another one." in seen["message"]
    # Task 34: its only voice models are paid: they need purchased credits (Ada is its Owner)
    assert "the voice models need purchased credits" in seen["message"]
    assert "Pick a plan and contact the Scene.ai team to open paid models." in seen["message"]
    said = [e.get("text") or "" for e in plan["activity"]]
    assert any("isn't available in Ada's team" in s for s in said)    # the pin is said, never swapped silently
    choose(client, ref, "paid")
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "Make a video of a red kite", "project_id": film})
    assert PAID_VIDEO in seen["ids"] and COMFY_VIDEO not in seen["ids"]   # paid only: the paid models aren't held back


def test_both_tells_the_agent_nothing_new(client, studio, monkeypatch):
    ref, film = studio
    seen, _ = agent_turn(client, monkeypatch, {"instruction": "Make a video of a red kite", "project_id": film})
    assert "isn't available in" not in seen["message"] and COMFY_VIDEO in seen["ids"]


# ---------------------------------------------------------------- the last check before each send

def test_the_send_check_never_lets_a_failover_cross_to_a_type_that_isnt_allowed(client, studio):
    ref, film = studio
    jobs = client.app.state.jobs
    choose(client, ref, "comfyui")
    run = client.portal.call
    job = {"id": "x", "project_id": film, "org_id": None}
    run(model_lock, jobs, job, {"kind": "comfyui"})                    # ComfyUI: on
    with pytest.raises(JobError, match="isn't available in Ada's team"):
        run(model_lock, jobs, job, {"kind": "openrouter"})             # a failover to a paid provider: refused
    with pytest.raises(JobError):
        run(model_lock, jobs, dict(job, id="y"), {"kind": "elevenlabs"})
    console_test = {"id": "t", "project_id": None, "org_id": None}      # the console's own test run: no organization
    run(model_lock, jobs, console_test, {"kind": "openrouter"})
    # a job its row says was sent already (after a restart or a re-queue) finishes: its next clips are not refused
    sent = {"id": "s", "project_id": film, "org_id": None, "provider": json.dumps({"paid": True, "sent": True})}
    run(model_lock, jobs, sent, {"kind": "openrouter"})


def test_the_router_never_picks_a_provider_of_a_kind_the_organization_may_not_use(client, studio):
    ref, film = studio
    jobs, router = client.app.state.jobs, client.app.state.router
    client.get("/api/workflows")
    run = client.portal.call
    job = {"id": "x", "project_id": film, "org_id": None}
    assert run(jobs.blocked_providers, job, "seedance_2_5") == (set(), "")          # Both: nothing skipped
    choose(client, ref, "comfyui")
    blocked, words = run(jobs.blocked_providers, job, "seedance_2_5")             # every provider of it is paid
    assert blocked and words == "This model isn't available in Ada's team. Choose another one."
    assert router.pick("seedance_2_5", (), blocked) == (None, "")
    assert run(jobs.blocked_providers, job, "h3_test") == (set(), "")              # a ComfyUI model: nothing skipped
    choose(client, ref, "paid")
    blocked, words = run(jobs.blocked_providers, job, "h3_test")
    assert blocked and words                                                       # a ComfyUI helper model: refused


def test_a_retake_refused_by_the_choice_says_why(client, studio):
    ref, film = studio
    item = {"id": 1, "workflow": PAID_VIDEO, "project_id": film}
    assert client.portal.call(workspace._retake_refused, client.app.state, item) is None
    choose(client, ref, "comfyui")
    assert client.portal.call(workspace._retake_refused, client.app.state, item) == \
        "This model isn't available in Ada's team. Choose another one."


def test_a_job_sent_before_the_change_finishes_and_one_still_waiting_stops_with_its_credits_back_once(client, studio, monkeypatch):
    ref, film = studio
    state = client.app.state
    provider = client.provider
    provider.polls = 10 ** 6                                            # the first job stays running at the provider
    running = post_job(client, project_id=film).json()["id"]
    for _ in range(200):
        if any(c["op"] == "start" for c in provider.calls):
            break
        time.sleep(0.05)
    assert any(c["op"] == "start" for c in provider.calls)
    router = state.router
    real_pick = router.pick
    monkeypatch.setattr(router, "pick", lambda model, *a, **k: (None, "") if model == "seedance_2_5" else real_pick(model, *a, **k))
    before = org_balance(client)
    waiting = post_job(client, project_id=film).json()
    assert org_balance(client) == before - waiting["credits"]
    time.sleep(0.3)
    preview = console(client).get("/api/admin/organizations/{}/models".format(ref), params={"source": "comfyui"}).json()
    assert preview["waiting"] == 1
    assert choose(client, ref, "comfyui")["stopped"] == 1
    stopped = after(client, waiting["id"])
    assert stopped["status"] == "failed" and stopped["reason"] == "This model isn't available in Ada's team. Choose another one."
    assert org_balance(client) == before                                # its credits back
    with as_everyone():
        org_id = state.db.one("SELECT id FROM organizations WHERE ref = ?", (ref,))["id"]
    assert state.jobs.stop_disallowed(org_id) == []                     # asked again: nothing more, no second refund
    with as_everyone():
        refunds = state.db.all("SELECT amount FROM credit_events WHERE job_id = ? AND reason = 'refund'", (waiting["id"],))
    assert [r["amount"] for r in refunds] == [waiting["credits"]] and org_balance(client) == before
    provider.polls = 0                                                  # the one already sent finishes, as it was
    assert after(client, running)["status"] == "done"


# ---------------------------------------------------------------- people and projects of two organizations

def test_one_person_in_two_organizations_gets_each_ones_models_and_a_shared_project_follows_its_own(client, studio):
    ref, film = studio
    register(client, name="Bob", email=BOB["email"], password=BOB["password"])
    bob_org = my_org(client)["ref"]
    bob_film = client.post("/api/projects", json={"name": "Bob film", "org": bob_org}).json()["id"]
    as_(client, ADMIN)
    put_in_org(client, ref, BOB, role="admin")                         # Bob is in Ada's team too
    with as_everyone():
        client.app.state.db.run("UPDATE projects SET org_open = 'creator' WHERE id = ?", (film,))
    choose(client, ref, "comfyui")
    choose(client, bob_org, "paid")
    as_(client, BOB)
    assert ids(listed(client, project=film)) == {COMFY_VIDEO, COMFY_IMAGE}       # Ada's team's project: its choice
    assert COMFY_VIDEO not in ids(listed(client, project=bob_film))              # his own: paid only
    assert ids(listed(client, org=ref)) == {COMFY_VIDEO, COMFY_IMAGE}
    assert post_job(client, project_id=film).status_code == 409
    assert client.post("/api/jobs", data={"settings": json.dumps(comfy_job(bob_film))}).status_code == 409


def test_a_studio_admin_working_in_an_organization_follows_its_choice(client, studio):
    ref, film = studio                                                  # Ada is the Studio admin
    choose(client, ref, "comfyui")
    assert post_job(client, project_id=film).status_code == 409


# ---------------------------------------------------------------- who may change it, and the record

def test_only_a_studio_admin_changes_it_on_the_console_and_it_is_audited(client, studio):
    ref, film = studio
    # the public Studio has no such route
    assert client.put("/api/admin/organizations/{}/models".format(ref), json={"source": "paid"}).status_code == 404
    register(client, name="Bob", email=BOB["email"], password=BOB["password"])
    desk = console(client, BOB)
    assert desk.put("/api/admin/organizations/{}/models".format(ref), json={"source": "paid"}).status_code in (401, 403)
    as_(client, ADMIN)
    assert choose(client, ref, "comfyui", was="both")["model_source"] == "comfyui"
    stale = console(client).put("/api/admin/organizations/{}/models".format(ref), json={"source": "paid", "was": "both"})
    assert stale.status_code == 409                                    # changed meanwhile: look again
    bad = console(client).put("/api/admin/organizations/{}/models".format(ref), json={"source": "everything"})
    assert bad.status_code == 400
    with as_everyone():
        row = client.app.state.db.one("SELECT action, target, detail FROM audit_log WHERE action = ? ORDER BY id DESC LIMIT 1",
                                      ("Changed which models an organization may use",))
    assert row["target"] == "Ada's team ({})".format(ref) and row["detail"].startswith("Both → ComfyUI models only")
    detail = console(client).get("/api/admin/organizations/{}/usage".format(ref)).json()["organization"]
    assert detail["model_source"] == "comfyui"


def test_the_console_preview_lists_allowed_models_by_kind_and_the_empty_kinds_before_saving(client, studio):
    ref, film = studio
    desk = console(client)
    both = desk.get("/api/admin/organizations/{}/models".format(ref)).json()
    assert both["current"] == "both" and both["empty"] == []
    comfy = desk.get("/api/admin/organizations/{}/models".format(ref), params={"source": "comfyui"}).json()
    groups = {g["group"]: {m["id"] for m in g["models"]} for g in comfy["groups"]}
    assert groups["video"] == {COMFY_VIDEO} and groups["image"] == {COMFY_IMAGE} and groups["voice"] == set()
    assert {"group": "voice", "words": "With this choice there is no voice model."} in comfy["empty"]
    assert "the agent's own thinking on Claude" in comfy["not_covered"]
    assert desk.get("/api/admin/organizations/ORGnope000000000/models").status_code == 404
    assert desk.get("/api/admin/organizations/{}/models".format(ref), params={"source": "all"}).status_code == 400
    assert console(client).get("/api/admin/organizations/{}/usage".format(ref)).json()["organization"]["model_source"] == "both"


def test_the_console_answers_at_an_organizations_address(client):
    register(client)
    assert client.console.get("/organizations/ORGabcdefghijklm").status_code == 200
    assert client.get("/organizations/ORGabcdefghijklm").status_code == 404   # not on the Studio's port


# ---------------------------------------------------------------- migration 0048

def test_0048_up_down_up_keeps_every_organization_on_both(scratch):  # noqa: F811
    def column():
        with psycopg.connect(scratch) as conn:
            return conn.execute("SELECT column_default, is_nullable FROM information_schema.columns "
                                "WHERE table_name = 'organizations' AND column_name = 'model_source'").fetchone()

    schema.upgrade(scratch, "0047")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO organizations (ref, name, created, credits) VALUES ('ORGaaaaaaaaaaaaa', 'Old one', now(), 21000)")
    schema.upgrade(scratch, "0048")
    assert column()[1] == "NO" and "both" in column()[0]
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT name, credits, model_source FROM organizations").fetchall() == [("Old one", 21000, "both")]
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE organizations SET model_source = 'everything'")
        conn.execute("UPDATE organizations SET model_source = 'comfyui'")
    schema.downgrade(scratch, "0047")
    assert column() is None
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT name, credits FROM organizations").fetchall() == [("Old one", 21000)]
    schema.upgrade(scratch, "0048")
    with psycopg.connect(scratch) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT model_source FROM organizations").fetchall() == [("both",)]
