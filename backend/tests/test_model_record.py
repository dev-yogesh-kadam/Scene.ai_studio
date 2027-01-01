"""Task 54: the model record (model_record.py), its console route, the agent's line, and a model that cannot run now
(model_down.py) on the plan card and its jobs. Nothing is made and no model is asked."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from scene import agent, jobs, model_down, model_record
from scene.db import as_everyone
from test_org_models import studio  # noqa: F401 (a fixture)

NOW = time.time()
WF = "video/@fast_h3"


def user(db, uid=1):
    with as_everyone():
        db.run("INSERT INTO users (id, email, name, password_hash, created) VALUES (?, ?, 'T', 'x', ?) ON CONFLICT DO NOTHING",
               (uid, "u{}@example.com".format(uid), NOW))
        db.run("INSERT INTO projects (id, user_id, name, created) VALUES (?, ?, 'P', ?) ON CONFLICT DO NOTHING", (uid, uid, NOW))


def job(db, n, status="done", run=60.0, wait=5.0, workflow=WF, error=None, shot=None, settings=None, ago=3600, length=5):
    s = dict(settings or {})
    if shot:
        s["shot"] = {"id": shot[0], "take": shot[1]}
    created = NOW - ago
    started = created + wait if status != "queued" else None
    finished = started + run if status in ("done", "failed") else None
    with as_everyone():
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, error, created, started, finished, "
               "seconds_requested, project_id) VALUES (?, 1, 'n', ?, 'video', ?, ?, ?, to_timestamp(?), to_timestamp(?), "
               "to_timestamp(?), ?, 1)", ("j{}".format(n), workflow, json.dumps(s), status, error, created, started,
                                          finished, length))


def by_hand(values, share):
    """percentile_cont: the value at share x (n - 1) between the two neighbours, as worked out on paper."""
    v = sorted(values)
    at = share * (len(v) - 1)
    low = int(at)
    return v[low] + (v[min(low + 1, len(v) - 1)] - v[low]) * (at - low)


def test_usual_and_slow_time_are_the_middle_value_and_the_95th_percentile(database):
    user(database)
    runs = [10 * (i + 1) for i in range(20)] + [1000]   # 21 finished jobs: one very slow
    for i, r in enumerate(runs):
        job(database, i, run=r, wait=i)
    t = model_record.measure(database, 30, NOW)[WF]["times"]
    assert t["jobs"] == 21
    assert t["usual"] == round(by_hand(runs, 0.5), 1) == 110.0          # by hand: the 11th of 21
    assert t["slow"] == round(by_hand(runs, 0.95), 1) == 200.0          # 0.95 x 20 = 19: the 20th, 200 s
    assert t["wait"] == 10.0                                             # the queue apart: waits 0..20, middle 10
    groups = model_record.measure(database, 30, NOW)[WF]["groups"]
    assert groups == [{"jobs": 21, "usual": 110.0, "slow": 200.0, "wait": 10.0, "resolution": "", "length": "up to 5 s"}]


def test_groups_by_resolution_and_length(database):
    user(database)
    for i in range(20):
        job(database, i, run=30, settings={"options": {"resolution": "720p"}}, length=5)
        job(database, 100 + i, run=90, settings={"resolution": 1080}, length=10)
    groups = {(g["resolution"], g["length"]): g for g in model_record.measure(database, 30, NOW)[WF]["groups"]}
    assert groups[("720p", "up to 5 s")]["usual"] == 30 and groups[("1080p or more", "6 to 10 s")]["usual"] == 90


def test_too_few_jobs_say_no_number(database):
    user(database)
    for i in range(19):
        job(database, i)
    item = model_record.measure(database, 30, NOW)[WF]
    assert item["times"] == {"jobs": 19, "usual": None, "slow": None, "wait": None}
    assert item["outcome"]["rate"] is None and model_record.line_of(item) == ""
    assert model_record.lines_for({WF: item}) == {}


def test_cancelled_jobs_are_not_counted_and_the_users_failures_are_apart(database):
    user(database)
    for i in range(18):
        job(database, i)
    for i in range(5):
        job(database, 50 + i, status="cancelled")
    job(database, 60, status="failed", error="The video model's content filter refused this.")
    job(database, 61, status="failed", error="'9:7' is not a choice for Shape.")
    job(database, 62, status="failed", error="ComfyUI is not answering (connection refused)")
    job(database, 63, status="failed", error="CUDA out of memory")
    job(database, 64, status="failed", error="The job timed out")
    job(database, 65, status="failed", error="Something odd")
    out = model_record.measure(database, 30, NOW)[WF]
    assert out["outcome"]["done"] == 18 and out["outcome"]["failed"] == 6 and out["outcome"]["jobs"] == 24
    assert out["outcome"]["users"] == 2 and out["outcome"]["own_jobs"] == 22
    assert out["outcome"]["rate"] == round(18 / 22, 3)                  # the user's content and setting left out
    assert {f["group"]: (f["jobs"], f["users"]) for f in out["failures"]} == {
        "content": (1, True), "settings": (1, True), "down": (1, False), "memory": (1, False), "slow": (1, False), "other": (1, False)}
    assert [f["words"] for f in out["failures"]] == ["Content refused", "Out of memory", "Too slow",
                                                   "Provider or server down", "Wrong settings", "Other"]


def test_made_again_counts_takes_followed_by_a_later_take(database):
    user(database)
    for i in range(20):
        job(database, i, shot=("s{}".format(i), 1), ago=7200)
    for i in range(4):   # four shots made again (one failed take still counts as made again)
        job(database, 100 + i, shot=("s{}".format(i), 2), status="failed" if i == 0 else "done", ago=3600)
    job(database, 200, shot=("s5", 2), status="cancelled", ago=3600)   # a cancelled take is not a take
    again = model_record.measure(database, 30, NOW)[WF]["again"]
    assert again == {"jobs": 23, "again": 4, "rate": round(4 / 23, 3)}


def test_clear_problems_come_from_the_checks_verdicts(database):
    user(database)
    with as_everyone():
        for i in range(25):
            database.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, review, created) "
                         "VALUES (1, ?, 'image', 'n', 'f.png', '{}', '{}', ?, to_timestamp(?))",
                         (WF, json.dumps({"passed": i >= 5, "checks": []}), NOW - 60))
        database.run("INSERT INTO generations (user_id, workflow, kind, name, filename, settings, context, review, created) "
                     "VALUES (1, ?, 'image', 'n', 'f.png', '{}', '{}', '\"\"', to_timestamp(?))", (WF, NOW - 60))
    assert model_record.measure(database, 30, NOW)[WF]["problems"] == {"jobs": 25, "clear": 5, "rate": 0.2}


def test_the_period_counts_only_its_jobs(database):
    user(database)
    for i in range(20):
        job(database, i, ago=10 * 86400)
    assert WF not in model_record.measure(database, 7, NOW)
    assert model_record.measure(database, 30, NOW)[WF]["times"]["jobs"] == 20


def test_the_agents_line_and_its_budget(database):
    user(database)
    for i in range(40):
        job(database, i, run=80, shot=("s{}".format(i), 1), ago=7200)
    for i in range(5):
        job(database, 100 + i, shot=("s{}".format(i), 2), ago=3600)
    found = model_record.agent_lines(database, NOW)
    assert model_record.line_of(found[WF]) == "Here: usually 80 s, 100 % finish, 1 in 9 made again."
    assert model_record.agent_lines(database, NOW + 60) is found            # worked out once a day
    many = {"video/@m{}".format(i): found[WF] for i in range(60)}
    lines = model_record.lines_for(many)
    assert sum(model_record.tokens_of(t) + 4 for t in lines.values()) <= model_record.LINES_TOKENS
    assert all("made again" not in t for t in lines.values())              # shortened first, then fewer
    assert model_record.tokens_of(agent.HERE_NOTE) + model_record.LINES_TOKENS <= 300


def test_the_line_goes_in_the_workflows_part_of_the_message_only():
    schema = {"id": WF, "title": "FastH3", "description": "A video model", "controls": [{"role": "prompt", "id": "1:t", "type": "text"}],
              "refs": [], "options": [], "here": "Here: usually 80 s, 96 % finish."}
    offered = agent.offer(schema)
    assert offered["here"] == "Here: usually 80 s, 96 % finish."
    part = agent.workflows_part([offered], [offered])
    assert agent.HERE_NOTE in part and "96 % finish" in part
    assert agent.workflow_line(offered)["here"] == offered["here"]
    assert "here" not in json.loads(agent.workflow_info([offered], WF).split("\n\n")[0])
    plain = agent.offer(dict(schema, here=""))
    assert "here" not in plain and agent.HERE_NOTE not in agent.workflows_part([plain], [plain])


# ---------------------------------------------------------------- the console route

def test_the_console_shows_the_record_to_its_roles(client):
    from test_api import console, register
    from test_staff_roles import staff_member
    me = register(client)
    with as_everyone():
        for i in range(20):
            client.app.state.db.run(
                "INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, cost, created, started, finished) "
                "VALUES (?, ?, 'n', ?, 'video', '{}', 'done', 10, to_timestamp(?), to_timestamp(?), to_timestamp(?))",
                ("r{}".format(i), me["id"], WF, NOW - 100, NOW - 90, NOW - 90 + 40))
    found = console(client).get("/api/admin/workflows/record?days=7").json()
    assert found["days"] == 7 and found["enough"] == 20
    assert found["models"][WF]["times"]["usual"] == 40 and found["models"][WF]["cost"]["jobs"] == 20
    assert client.get("/api/admin/workflows/record").status_code in (401, 404)   # the studio's sign-in never opens it
    desk, _, _ = staff_member(client, "support")
    seen = desk.get("/api/admin/workflows/record").json()   # support reads Workflows, not Economics
    assert seen["models"][WF]["times"]["jobs"] == 20 and "cost" not in seen["models"][WF]
    console(client).put("/api/admin/users/{}".format(client.app.state.db.one(
        "SELECT id FROM users WHERE email = 'carol@example.com'")["id"]), json={"role": "finance"})
    assert desk.get("/api/admin/workflows/record").status_code == 403   # finance does not read Workflows


# ---------------------------------------------------------------- a model that cannot run now

def keys_state(database, model="fast_h3", **key):
    with as_everyone():
        pid = database.one("INSERT INTO providers (kind, name, base_url, active, created) VALUES ('comfyui', 'Zoro', '', 1, ?) "
                           "RETURNING id", (NOW,))["id"]
        kid = database.one("INSERT INTO provider_keys (provider_id, label, secret, active, status, last_error, last_checked, "
                           "last_used, cooldown_until, created) VALUES (?, 'k', '', 1, ?, ?, to_timestamp(?), to_timestamp(?), "
                           "to_timestamp(?), ?) RETURNING id",
                           (pid, key.get("status", "ok"), key.get("error", ""), key.get("checked"), key.get("used"),
                            key.get("cool"), NOW))["id"]
        database.run("INSERT INTO provider_models (provider_id, key_id, model_id, name, capability, seen_at) "
                     "VALUES (?, ?, ?, 'FastH3', 'image_to_video', ?)", (pid, kid, model, NOW))


def test_a_model_whose_server_does_not_answer_is_down(database):
    keys_state(database, error="ComfyUI is not answering (connection refused)", checked=NOW - 60, used=NOW - 3600)
    found = model_down.read(database, NOW)
    assert model_down.reason_of(found, WF) == "not_answering"
    assert model_down.said("FastH3", "not_answering") == "FastH3 is not answering."


def test_a_key_that_worked_since_its_failed_check_is_not_down(database):
    keys_state(database, error="ComfyUI is not answering (connection refused)", checked=NOW - 3600, used=NOW - 60)
    keys_state(database, model="pika", cool=NOW + 600)
    found = model_down.read(database, NOW)
    assert model_down.reason_of(found, WF) is None
    assert model_down.reason_of(found, "video/@pika") == "resting"


def test_an_ended_cooldown_or_a_permission_error_is_not_down(database):
    # router.cool: rate limited (error and check written, never a use); its cooldown is over now
    keys_state(database, status="rate_limited", error="429 Too Many Requests: rate limit", checked=NOW - 120, cool=NOW - 60)
    # a key never used whose last note is "not allowed this model" (a permission, not its server)
    keys_state(database, model="pika", error="This key is not allowed to use this model.", checked=NOW - 60)
    # a key never used, checked well: nothing wrong
    keys_state(database, model="wan", checked=NOW - 60)
    # a failed check long ago says nothing now
    keys_state(database, model="old", error="connection refused", checked=NOW - 7200)
    found = model_down.read(database, NOW)
    assert found["models"] == {}


def test_a_key_never_used_whose_check_did_not_answer_is_down(database):
    keys_state(database, error="ComfyUI did not answer: connection timed out", checked=NOW - 60)
    assert model_down.reason_of(model_down.read(database, NOW), WF) == "not_answering"


def test_a_studio_busy_failure_never_marks_a_model_down_nor_counts_against_it(database):
    user(database)
    for i in range(3):
        job(database, i, status="failed", error="Every key that can make FastH3 is busy or resting: try again in a moment.",
            ago=600 - i)
    assert model_down.reason_of(model_down.read(database, NOW), WF) is None
    for i in range(20):
        job(database, 10 + i)
    out = model_record.measure(database, 30, NOW)[WF]["outcome"]
    assert out["busy"] == 3 and out["users"] == 0 and out["own_jobs"] == 20 and out["rate"] == 1.0


@pytest.mark.parametrize("error,group", [
    ("The job took too long and was stopped.", "slow"),
    ("ComfyUI timed out after 600 s", "slow"),
    ("The prompt is too long: 5,000 characters.", "settings"),
    ("'9:7' is not a choice for Shape.", "settings"),
    ("Value must be at least 4 (ComfyUI validation)", "other"),
    ("input is not supported by this node", "other"),
    ("Every key that can make X is busy or resting: try again in a moment.", "busy"),
    ("HTTP 502 Bad Gateway", "down"),
    ("CUDA out of memory", "memory"),
    ("The video model's content filter refused this.", "content"),
    ("This request violates our usage policies.", "content"),
    ("The model is not allowed to make this picture.", "content"),
    ("The render took too long: stopped after 600 s.", "slow"),
])
def test_why_a_job_failed_is_grouped_model_trouble_first(error, group):
    assert model_record.group_of(error) == group


def test_the_agent_lines_never_keep_an_error_for_the_day(monkeypatch):
    calls = []

    def broken(db, days, now=None):
        calls.append(now)
        raise RuntimeError("the database went away")
    monkeypatch.setattr(model_record, "measure", broken)
    assert model_record.agent_lines(None, NOW) == {} and model_record.agent_lines(None, NOW + 60) == {}
    assert len(calls) == 1                                           # not asked again at once
    monkeypatch.setattr(model_record, "measure", lambda db, days, now=None: {"x": 1})
    assert model_record.agent_lines(None, NOW + model_record.KEPT + 1) == {"x": 1}   # tried again after 5 minutes


def test_a_model_whose_last_jobs_failed_as_down_is_failing(database):
    user(database)
    for i in range(3):
        job(database, i, status="failed", error="Connection refused by the server", ago=600 - i)
    assert model_down.reason_of(model_down.read(database, NOW), WF) == "failing"
    job(database, 9, status="done", ago=60)   # one finished since: up again
    assert model_down.reason_of(model_down.read(database, NOW), WF) is None


def near_state(monkeypatch, paid=(), adjusted=None):
    """A state whose catalog knows which models are paid, and step_card's rebuild and price played: nothing queued."""
    from scene.api import step_card

    async def load(wid):
        return {"id": wid, "profile": {"provider": {"limits": {"paid": wid in paid}}}}

    async def rebuilt(state, project, pinned, step, change):
        return ({"id": change["workflow"]}, {"title": change["workflow"]}, {}, [], None, None, (adjusted or {}).get(change["workflow"], {}))

    async def card_price(*a, **k):
        return {"credits": 12, "text": "about 1 min"}
    monkeypatch.setattr(step_card, "rebuilt", rebuilt)
    monkeypatch.setattr(step_card, "card_price", card_price)
    return SimpleNamespace(catalog=SimpleNamespace(load=load), jobs=SimpleNamespace(add=lambda *a, **k: pytest.fail("a job was started")))


def step(*menu):
    return {"workflow_title": "FastH3", "settings": {"workflow": WF}, "menu": {"workflows": [{"id": WF, "title": "FastH3"}, *menu]}}


def test_a_down_model_offers_the_nearest_usable_one_and_starts_nothing(monkeypatch):
    state = near_state(monkeypatch, paid=("video/@seedance",), adjusted={"video/@short": {"duration": "5 s instead of 8"}})
    found = {"models": {"fast_h3": "not_answering", "h3": "resting"}, "workflows": {}}
    monkeypatch.setattr(model_down, "fresh", lambda db, now=None: found)
    planned = step({"id": "video/@seedance", "title": "Seedance"},        # paid: after the free ones
                   {"id": "video/@h3", "title": "MiniMax H3"},            # down itself
                   {"id": "video/@wan", "title": "Wan", "why": "It takes no first frame."},
                   {"id": "video/@short", "title": "Short"},              # would change the length
                   {"id": "video/@pika", "title": "Pika H3 Flex"})
    asyncio.run(model_down.mark_step(SimpleNamespace(db=None, **vars(state)), 1, [], planned, 1))
    assert planned["settings"]["workflow"] == WF                            # never switched without a click
    assert planned["down"] == {"said": "FastH3 is not answering.", "reason": "not_answering",
                               "nearest": {"id": "video/@pika", "title": "Pika H3 Flex", "credits": 12, "time": "about 1 min", "paid": False}}


def test_a_paid_model_is_offered_only_when_no_free_one_fits(monkeypatch):
    state = near_state(monkeypatch, paid=("video/@seedance",))
    found = {"models": {"fast_h3": "not_answering"}, "workflows": {}}
    near = asyncio.run(model_down.nearest(state, 1, [], step({"id": "video/@seedance", "title": "Seedance"}), 1, found))
    assert near["id"] == "video/@seedance" and near["paid"] is True


def test_comfyui_only_never_offers_a_locked_paid_model(client, studio, monkeypatch):
    """The card's menu as the studio builds it (workspace._menu: _org_kept and _org_locked) for an organization on
    ComfyUI models only: its paid video model is locked, so it is never the nearest, even when every step fits."""
    from scene.api import step_card, workspace
    from test_org_models import COMFY_VIDEO, PAID_VIDEO, choose, comfy_job

    async def rebuilt(state, project, pinned, step, change):   # every model fits this step (locking alone decides)
        return ({"id": change["workflow"]}, {"title": change["workflow"]}, {}, [], None, None, {})

    async def card_price(*a, **k):
        return {"credits": 30, "text": "about 1 min"}
    monkeypatch.setattr(step_card, "rebuilt", rebuilt)
    monkeypatch.setattr(step_card, "card_price", card_price)
    ref, film = studio
    state = client.app.state
    with as_everyone():
        ada = state.db.one("SELECT * FROM users WHERE email = 'ada@example.com'")
    found = {"models": {"h3_test": "not_answering"}, "workflows": {}}

    def nearest_now():
        menu = [w for w in client.portal.call(workspace._menu, state, ada, film) if w["kind"] == "video"]
        planned = {"workflow_title": "H3 test", "settings": comfy_job(film), "menu": {"workflows": menu}}
        return menu, client.portal.call(model_down.nearest, state, film, [], planned, ada["id"], found)
    choose(client, ref, "comfyui")
    menu, near = nearest_now()
    locked = {w["id"] for w in menu if w.get("locked")}
    assert PAID_VIDEO in locked and near is None
    choose(client, ref, "both")   # the same step where paid models may be used: the paid one is offered (there is no other free video model)
    menu, near = nearest_now()
    assert near is not None and near["id"] in locked   # a model of the paid provider, locked a moment ago


def test_a_model_that_runs_gets_no_note(monkeypatch):
    state = near_state(monkeypatch)
    monkeypatch.setattr(model_down, "fresh", lambda db, now=None: {"models": {}, "workflows": {}})
    planned = dict(step(), down={"said": "old"})
    asyncio.run(model_down.mark_step(SimpleNamespace(db=None, **vars(state)), 1, [], planned, 1))
    assert "down" not in planned


def test_a_waiting_job_of_a_down_model_says_so(monkeypatch):
    monkeypatch.setattr(model_down, "_kept", {"at": NOW, "found": {"models": {"fast_h3": "not_answering"}, "workflows": {}}})
    said = model_down.job_note(WF, "FastH3")
    assert said.startswith("FastH3 is not answering.") and "credits come back" in said
    assert model_down.job_note("video/@pika", "Pika") == ""


# ---------------------------------------------------------------- the content filter's stand-in

def test_a_stand_in_result_says_made_with_x_because_y_refused_it():
    said = jobs.made_how(False, "Pika H3 Flex", "FastH3")
    assert said.startswith("Made with Pika H3 Flex, because FastH3 refused it")
    both = jobs.made_how(True, "Pika H3 Flex", "FastH3")
    assert both.startswith("Made with Pika H3 Flex") and "without its sound" in both
    assert jobs.made_how(True, None).startswith("Made without its sound")


def test_the_numbers_are_everyones_also_inside_a_persons_request(database):
    import contextvars
    from scene import db as db_module
    user(database)
    user(database, 2)
    for i in range(20):
        job(database, i)

    def as_the_other_person():
        db_module.act_for(2)   # a request of user 2, who made none of these jobs
        return model_record.measure(database, 30, NOW)
    assert contextvars.copy_context().run(as_the_other_person)[WF]["times"]["jobs"] == 20


# ---------------------------------------------------------------- the stand-in asks first (the user's answer, 1 Jan)

Y, X = "video/@seedance_2_5", "video/@kling_4_0"


def refusing(client, monkeypatch):
    """The studio as the user meets a refusal: Seedance's content filter flags every try, Kling stands in for it (and
    costs 30 credits a second; Seedance its kind's 20)."""
    from scene.providers.base import RequestProblem
    from test_api import console, register
    monkeypatch.setattr(jobs, "FILTER_STAND_IN", {"seedance_2_5": ("kling_4_0",)})
    if not client.get("/api/auth/me").status_code == 200:
        register(client)
    assert console(client).put("/api/admin/pricing/workflow", json={"workflow": X, "credits_per_second": 30,
                                                                     "base_credits": 0}).status_code == 200
    fake = client.provider
    start = fake.start

    async def flagging(key, model, input, metadata, idempotency_key):
        if model == "seedance_2_5" and fake.flagging:
            fake._call("start", key, model=model, input=input, metadata=metadata, idempotency=idempotency_key)
            raise RequestProblem("The generated video was flagged by the content filter.", "", "content_filter")
        return await start(key, model, input, metadata, idempotency_key)
    fake.flagging = True
    monkeypatch.setattr(fake, "start", flagging)
    return fake


def all_jobs(client):
    with as_everyone():
        return client.app.state.db.all("SELECT id, workflow, settings, cost, status, seconds_requested, provider FROM jobs "
                                       "ORDER BY created")


def settings_of(row):
    return json.loads(row["settings"]) if isinstance(row["settings"], str) else row["settings"]


def refused_job(client):
    from orgs_help import org_balance
    from test_api import after, post_job
    before = org_balance(client)
    queued = post_job(client).json()
    failed = after(client, queued["id"])
    assert failed["status"] == "failed" and org_balance(client) == before           # refused: its credits came back
    return failed, before


def test_a_refused_job_only_offers_the_stand_in_and_nothing_runs_on_it_without_a_click(client, monkeypatch):
    fake = refusing(client, monkeypatch)
    failed, before = refused_job(client)
    started = [c["model"] for c in fake.calls if c["op"] == "start"]
    assert started and set(started) == {"seedance_2_5"}                              # never on Kling by itself
    offer = failed["provider"]["stand_in"]
    rows = all_jobs(client)
    assert len(rows) == 1 and offer["title"] == "Kling 4.0" and offer["refused"] == "Seedance 2.5"
    assert offer["credits"] == 30 * rows[0]["seconds_requested"] != rows[0]["cost"]   # X's own price, not Y's
    assert "until you click" in (failed.get("reason") or "") + (failed.get("error") or "")


def test_the_click_makes_one_job_on_the_stand_in_charged_once_at_the_price_shown(client, monkeypatch):
    from orgs_help import org_balance
    from test_api import after
    fake = refusing(client, monkeypatch)
    failed, before = refused_job(client)
    shown = failed["provider"]["stand_in"]["credits"]
    dear = client.post("/api/jobs/{}/stand-in".format(failed["id"]), json={"max_credits": shown - 1})
    assert dear.status_code == 409 and len(all_jobs(client)) == 1                   # never more than the card showed
    made = client.post("/api/jobs/{}/stand-in".format(failed["id"]), json={"max_credits": shown})
    assert made.status_code == 200, made.text
    twice = client.post("/api/jobs/{}/stand-in".format(failed["id"]), json={"max_credits": shown})   # no press id
    assert twice.status_code == 409 and len(all_jobs(client)) == 2                  # one job, however often it is sent
    assert made.json()["credits"] == shown and org_balance(client) == before - shown   # charged once
    done = after(client, made.json()["id"])
    assert done["status"] == "done" and done["workflow"] == Y                        # built as Y, made on X
    assert [c["model"] for c in fake.calls if c["op"] == "start"][-1] == "kling_4_0"
    with as_everyone():
        item = client.app.state.db.one("SELECT context FROM generations WHERE job_id = ?", (done["id"],))
    context = json.loads(item["context"]) if isinstance(item["context"], str) else item["context"]
    assert context["content_filter"].startswith("Made with Kling 4.0, because Seedance 2.5 refused it")
    found = model_record.measure(client.app.state.db, 30)
    assert found[X]["times"]["jobs"] == 1 and found[Y]["outcome"]["failed"] == 1   # counted under the model that made it
    seen = [j for j in client.get("/api/jobs").json()["jobs"] if j["id"] == failed["id"]][0]
    assert seen["provider"]["stand_in_taken"] is True


def test_a_stand_in_never_comes_from_settings_sent_from_outside_nor_from_a_retry(client, monkeypatch):
    from test_api import after, post_job
    fake = refusing(client, monkeypatch)
    fake.flagging = False
    queued = post_job(client, stand_in="kling_4_0", made_on=X)                   # a page trying to pick the stand-in
    assert queued.status_code == 200, queued.text
    row = [r for r in all_jobs(client) if r["id"] == queued.json()["id"]][0]
    assert "stand_in" not in settings_of(row) and "made_on" not in settings_of(row)
    after(client, queued.json()["id"])
    assert "kling_4_0" not in [c["model"] for c in fake.calls if c["op"] == "start"]   # made on its own model
    # a job made on the stand-in, failed, and run again: on its own model, at its own price, never on the stand-in
    fake.flagging = True
    failed, _ = refused_job(client)
    made = client.post("/api/jobs/{}/stand-in".format(failed["id"]), json={}).json()
    after(client, made["id"])
    with as_everyone():
        client.app.state.db.run("UPDATE jobs SET status = 'failed' WHERE id = ?", (made["id"],))
    again = client.post("/api/jobs/{}/retry".format(made["id"]), json={})
    assert again.status_code == 200, again.text
    row = [r for r in all_jobs(client) if r["id"] == again.json()["id"]][0]
    assert "stand_in" not in settings_of(row) and "made_on" not in settings_of(row)
    assert row["cost"] == failed["cost"] != made["credits"]


def test_a_stand_in_taken_away_before_its_job_runs_fails_it_cleanly(client, monkeypatch):
    from orgs_help import org_balance
    from test_api import after
    refusing(client, monkeypatch)
    failed, before = refused_job(client)
    made = client.post("/api/jobs/{}/stand-in".format(failed["id"]), json={})
    assert made.status_code == 200
    monkeypatch.setattr(jobs, "FILTER_STAND_IN", {})   # no longer a stand-in by the time it runs (or asked again)
    row = after(client, made.json()["id"])
    if row["status"] == "failed":   # it ran after the change: refused at run time, its credits back
        assert "can no longer be made" in (row.get("reason") or row.get("error") or "") and org_balance(client) == before
    assert client.post("/api/jobs/{}/stand-in".format(failed["id"]), json={}).status_code == 409


def test_the_run_refuses_a_stand_in_that_is_not_one(monkeypatch):
    """jobs._check_stand_in: settings that somehow hold a stand-in the studio does not offer never run on it."""
    from scene.jobs import JobManager
    from scene.providers import base as provider_base
    monkeypatch.setattr(jobs, "FILTER_STAND_IN", {"seedance_2_5": ("kling_4_0",)})

    async def load(wid):
        return {"id": wid, "profile": {"provider": {"limits": {"paid": wid.endswith("veo")}}}}
    m = SimpleNamespace(catalog=SimpleNamespace(load=load), model_problem=lambda *a: None)
    wf = {"profile": {"provider": {"model": "seedance_2_5", "capability": "text_to_video"}}}
    for other in ("veo", "wan_3", 7):
        with pytest.raises(provider_base.RequestProblem, match="can no longer be made"):
            asyncio.run(JobManager._check_stand_in(m, {"project_id": 1}, wf, other))
    asyncio.run(JobManager._check_stand_in(m, {"project_id": 1}, wf, "kling_4_0"))   # the one offered: allowed
    m.model_problem = lambda *a: "Kling is locked here."
    with pytest.raises(provider_base.RequestProblem):
        asyncio.run(JobManager._check_stand_in(m, {"project_id": 1}, wf, "kling_4_0"))


def test_a_paid_stand_in_is_never_offered(client, monkeypatch):
    refusing(client, monkeypatch)
    failed, _ = refused_job(client)
    load = client.app.state.catalog.load

    async def paid_kling(wid):
        wf = await load(wid)
        if wid == X:
            wf = json.loads(json.dumps(wf))
            wf["profile"]["provider"]["limits"] = dict(wf["profile"]["provider"].get("limits") or {}, paid=True)
        return wf
    monkeypatch.setattr(client.app.state.catalog, "load", paid_kling)
    refused = client.post("/api/jobs/{}/stand-in".format(failed["id"]), json={})
    assert refused.status_code == 409 and "paid model is never offered" in refused.json()["detail"]
    assert len(all_jobs(client)) == 1


def test_comfyui_only_refuses_a_stand_in_it_may_not_use(client, studio, monkeypatch):
    """Apart from the paid check: Kling is a free model here, but locked for an organization on ComfyUI models only."""
    from test_org_models import choose
    ref, film = studio
    refusing(client, monkeypatch)
    with as_everyone():   # a refused job of this organization's project, as the manager leaves it
        me = client.app.state.db.one("SELECT id FROM users WHERE email = 'ada@example.com'")["id"]
        client.app.state.db.run(
            "INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, error, cost, seconds_requested, project_id, "
            "provider, created) VALUES ('refused', ?, 'Fox', ?, 'video', ?, 'failed', 'flagged', 100, 5, ?, ?, now())",
            (me, Y, json.dumps({"workflow": Y, "values": {}, "project_id": film}), film,
             json.dumps({"stand_in": {"model": "kling_4_0", "workflow": X, "title": "Kling 4.0", "refused": "Seedance 2.5",
                                      "credits": 150}})))
    choose(client, ref, "comfyui")
    refused = client.post("/api/jobs/refused/stand-in", json={})
    assert refused.status_code == 409 and "paid model is never" not in refused.json()["detail"]
    assert [r["id"] for r in all_jobs(client)] == ["refused"]
