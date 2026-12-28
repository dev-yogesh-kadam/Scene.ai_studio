"""OpenRouter's paid video models (providers/openrouter.py, migrations 0029 and 0032): the console card and its key,
Seedance 2.6 Flash and Seedance 2.6 offered while OpenRouter lists them (the other 35: test_openrouter_models.py), the call, never paying twice (idempotency, restarts, no automatic paid
retries, a cancel that asks first), prices, admins only, and the agent never moving to a paid model on its own.

Everything runs against a fake OpenRouter (httpx.MockTransport): no test makes a paid call."""

from orgs_help import org_balance  # Task 5: credits are an organization's
from orgs_help import set_credits  # Task 5: credits are an organization's
import asyncio
import base64
import importlib.util
import io
import json
import time
from pathlib import Path

import httpx
import psycopg
import pytest

import fake_models
from scene import agent
from scene.jobs import JobManager
from scene.providers import base, openrouter, registry
from scene.providers import workflows as provider_workflows
from scene.providers.base import KeyProblem, ProviderProblem, RequestProblem
from scene.providers.openrouter import OpenRouter
from scene.comfy import workflows
from test_api import ADMIN, console, register
from test_schema import scratch  # noqa: F401 (a fixture)

KEY = "sk-or-v1-0123456789abcdefTEST"
FLASH, FULL = "video/@seedance_2_6_flash", "video/@seedance_2_6"
API = "https://openrouter.ai/api/v1"


def listed_entry(model_id, name, resolutions=("720p", "1080p", "4K"), skus=None):
    return {"id": model_id, "name": name, "supported_resolutions": list(resolutions),
            "supported_aspect_ratios": ["16:9", "4:3", "1:1", "3:4", "9:16", "21:9"],
            "supported_durations": [-1] + list(range(4, 31)), "supported_frame_images": ["first_frame", "last_frame"],
            "generate_audio": True, "pricing_skus": skus or {}}


FLASH_SKUS = {"video_tokens": "0.0000047", "video_tokens_1080p": "0.0000042"}
FULL_SKUS = {"video_tokens": "0.0000117", "video_tokens_1080p": "0.0000128", "video_tokens_4k": "0.0000052"}


class FakeOpenRouter:
    """OpenRouter's video API as the docs of 24 Dec 2026 describe it. `script`: what the next POSTs do ("timeout_after"
    takes the job and drops the answer, "500", "409", or an httpx.Response). `hold`: jobs stay in progress."""

    def __init__(self):
        self.key = {"label": "sk-or-v1-012...TEST", "limit": 50, "limit_remaining": 42.5, "usage": 7.5,
                    "limit_reset": None, "is_management_key": False, "is_provisioning_key": False}
        self.models = [listed_entry("bytedance/seedance-2.6-flash", "ByteDance: Seedance 2.6 Flash", ("720p", "1080p"), FLASH_SKUS),
                       listed_entry("bytedance/seedance-2.6", "ByteDance: Seedance 2.6", skus=FULL_SKUS),
                       listed_entry("google/veo-4", "Veo 4")]
        self.jobs, self.by_key, self.posts, self.script = {}, {}, [], []
        self.hold, self.finish, self.download_fails, self.cost = False, "completed", 0, 0.41
        self.downloads, self.hosts, self.polling_url = 0, set(), None

    @property
    def made(self):
        """Jobs OpenRouter made (each one charged)."""
        return len(self.jobs)

    def __call__(self, request):
        self.hosts.add(request.url.host)
        if request.headers.get("authorization") != "Bearer " + KEY:
            return httpx.Response(401, json={"error": {"code": 401, "message": "The API key is missing or invalid."}})
        path = request.url.path
        if path == "/api/v1/key":
            return httpx.Response(200, json={"data": self.key})
        if path == "/api/v1/videos/models":
            return httpx.Response(200, json={"data": self.models})
        if path == "/api/v1/videos" and request.method == "POST":
            return self.post(request)
        if path.endswith("/content"):
            self.downloads += 1
            if self.download_fails < 0 or self.downloads <= self.download_fails:
                return httpx.Response(502, json={"error": {"code": 502, "message": "storage hiccup"}})
            return httpx.Response(200, content=fake_models.OUTPUT)
        if path.startswith("/api/v1/videos/"):
            return self.poll(path.rsplit("/", 1)[-1])
        return httpx.Response(404, json={"error": {"code": 404, "message": "no such route"}})

    def post(self, request):
        body = json.loads(request.content)
        self.posts.append(body)
        action = self.script.pop(0) if self.script else None
        if isinstance(action, httpx.Response):
            return action
        if action == "500":
            return httpx.Response(500, json={"error": {"code": 500, "message": "upstream"}})
        idem = request.headers.get("idempotency-key")
        if idem in self.by_key:
            if self.by_key[idem][0] != body:
                return httpx.Response(422, json={"error": {"code": 422, "message": "Idempotency key reused",
                                                           "metadata": {"reason": "idempotency_key_reused"}}})
            if action == "409":
                return httpx.Response(409, json={"error": {"code": 409, "message": "still in progress"}})
            job_id = self.by_key[idem][1]
        else:
            job_id = "vid_{}".format(len(self.jobs) + 1)
            self.jobs[job_id] = {"body": body, "polls": 0}
            self.by_key[idem] = (body, job_id)
        if action == "timeout_after":
            raise httpx.ReadTimeout("the answer was lost", request=request)
        return httpx.Response(202, json={"id": job_id, "polling_url": self.polling_url or API + "/videos/" + job_id,
                                         "status": "pending", "generation_id": "gen_" + job_id})

    def poll(self, job_id):
        job = self.jobs.get(job_id)
        if job is None:
            return httpx.Response(404, json={"error": {"code": 404, "message": "not found"}})
        job["polls"] += 1
        if self.hold:
            return httpx.Response(200, json={"id": job_id, "status": "in_progress", "status_detail": "generating"})
        if self.finish == "completed":
            return httpx.Response(200, json={"id": job_id, "status": "completed", "usage": {"cost": self.cost, "is_byok": False},
                                             "unsigned_urls": [API + "/videos/{}/content?index=0".format(job_id)]})
        if self.finish == "flagged":
            return httpx.Response(200, json={"id": job_id, "status": "failed", "error": "The output was flagged by moderation."})
        return httpx.Response(200, json={"id": job_id, "status": self.finish, "error": "it broke"})


def png(width=64, height=36, color=(200, 80, 40)):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def quick(monkeypatch):
    """No real waiting: polls, retries and downloads at once."""
    monkeypatch.setattr(OpenRouter, "POLL_FIRST", 0.02)
    monkeypatch.setattr(OpenRouter, "POLL_MOST", 0.05)
    monkeypatch.setattr(openrouter, "SUBMIT_FIRST_WAIT", 0.01)
    monkeypatch.setattr(openrouter, "SUBMIT_MOST_WAIT", 0.02)
    monkeypatch.setattr(openrouter, "DOWNLOAD_WAITS", (0.01, 0.01, 0.01))
    openrouter._listed.update(at=0.0, models=None)
    openrouter._listed_images.update(at=0.0, models=None)
    openrouter._image_prices.update(at=0.0, lines={})
    yield
    openrouter._listed.update(at=0.0, models=None)
    openrouter._listed_images.update(at=0.0, models=None)
    openrouter._image_prices.update(at=0.0, lines={})


def adapter_for(fake):
    return OpenRouter(http=httpx.AsyncClient(transport=httpx.MockTransport(fake)))


def card(client):
    """The OpenRouter provider as the console lists it."""
    return next(p for p in console(client).get("/api/admin/providers").json()["providers"] if p["kind"] == "openrouter")


def priced(db):
    """The migration's price rows (each test starts on an empty database): only its INSERTs, not its kind check."""
    migration, said = load_migration(), []
    migration.sql = said.append
    migration.upgrade()
    for statement in said:
        if "INSERT INTO workflow_pricing" in statement:
            db.run(statement)


def with_openrouter(client, fake, **key):
    """The admin (Ada) signed in, the fake OpenRouter behind the migration's provider with its prices, and a key added
    on its card."""
    register(client)
    set_credits(client.app.state.db, 100000)   # paid clips cost far more than sign-up's 500
    priced(client.app.state.db)
    client.app.state.credits.pricing_changed()
    provider = card(client)
    client.app.state.router.adapters[provider["id"]] = adapter_for(fake)
    said = console(client).post("/api/admin/providers/keys", json=dict({"provider_id": provider["id"], "secret": KEY,
                                                                         "label": "Studio"}, **key)).json()
    assert said["saved"] and said["check"]["ok"], said
    return provider["id"], said["key_id"]


def form(client, workflow):
    """(the workflow, its schema) as the studio builds it from the models the key unlocked."""
    rows = [r for r in registry.models(client.app.state.db) if r["model_id"] == provider_workflows.model_id_of(workflow)]
    wf = provider_workflows.build(rows[0])
    return wf, workflows.describe(wf)


def settings_for(client, workflow=FLASH, seconds=4, resolution="720p", **more):
    wf, schema = form(client, workflow)
    roles = {c["role"]: c["id"] for c in schema["controls"] if c["role"]}
    return dict({"workflow": workflow, "values": {roles["prompt"]: "A lighthouse at dawn, waves below.", roles["duration"]: seconds},
                 "options": {"resolution": resolution, "aspect_ratio": "16:9"}}, **more), schema


def post(client, settings, files=None):
    return client.post("/api/jobs", data={"settings": json.dumps(settings)}, files=files or {})


def queued(client, settings, files=None):
    """A job queued: its id (the answer's words when it was refused)."""
    said = post(client, settings, files)
    assert said.status_code == 200, said.text
    return said.json()["id"]


def job_row(client, job_id):
    return client.app.state.db.one("SELECT * FROM jobs WHERE id = ?", (job_id,))


def ended(client, job_id, seconds=20):
    for _ in range(int(seconds / 0.05)):
        row = job_row(client, job_id)
        if row["status"] not in ("queued", "running"):
            return row
        time.sleep(0.05)
    raise AssertionError("job {} still {}".format(job_id, row["status"]))


def until(check, seconds=10):
    for _ in range(int(seconds / 0.05)):
        found = check()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError("never happened")


def balance(client):
    return org_balance(client)


def note(row):
    value = row["provider"]
    return (json.loads(value) if value else {}) if isinstance(value, str) else (value or {})


# ---------------------------------------------------------------- the kind, the card and its key

def test_the_kind_is_a_model_provider_with_a_key_and_a_fixed_address():
    assert base.KINDS["openrouter"] == "OpenRouter" and "openrouter" in base.MODEL_KINDS and "openrouter" in base.ONE_ONLY
    assert "openrouter" not in base.SELF_HOSTED and "openrouter" not in base.NO_SECRET and "openrouter" not in base.KEYLESS
    assert OpenRouter(base_url="http://elsewhere").base_url == API


def test_the_card_shows_with_no_key_and_a_saved_key_shows_only_its_last_4(client, quick, capsys):
    register(client)
    provider = card(client)
    assert provider["keys"] == [] and provider["one_only"] and provider["models"] == 0 and not provider["agent"]
    fake = FakeOpenRouter()
    client.app.state.router.adapters[provider["id"]] = adapter_for(fake)
    said = console(client).post("/api/admin/providers/keys", json={"provider_id": provider["id"], "secret": KEY, "label": "Studio"}).json()
    assert said["saved"] and said["check"]["ok"] and said["check"]["models"] == 2
    assert said["check"]["usd"]["left"] == 42.5 and said["check"]["credits"] is None   # dollars, never studio credits
    shown = card(client)
    [k] = shown["keys"]
    assert k["last4"] == "TEST" and k["usd"] == {"limit": 50, "left": 42.5, "used": 7.5, "resets": ""}
    assert [m["name"] for u in k["unlocks"] for m in u["models"]] == ["Seedance 2.6", "Seedance 2.6 Flash"]
    every = json.dumps(console(client).get("/api/admin/providers").json()) + capsys.readouterr().out
    every += json.dumps(client.app.state.db.all("SELECT * FROM audit_log"), default=str)
    assert KEY not in every and KEY[:-4] not in every
    # removing the key brings back "No key yet"; the card itself is never removed
    assert console(client).delete("/api/admin/providers/keys/{}".format(k["id"])).status_code == 200
    assert card(client)["keys"] == []
    refused = console(client).delete("/api/admin/providers/{}".format(provider["id"]))
    assert refused.status_code == 400 and "switch it off" in refused.json()["detail"]
    assert console(client).put("/api/admin/providers/{}".format(provider["id"]), json={"active": False}).json()


def test_the_general_add_key_never_makes_a_second_openrouter(client, quick):
    register(client)
    provider = card(client)
    client.app.state.router.adapters[provider["id"]] = adapter_for(FakeOpenRouter())
    said = console(client).post("/api/admin/providers/keys", json={"kind": "openrouter", "secret": KEY}).json()
    assert said["saved"] and said["provider_id"] == provider["id"]
    assert [p["kind"] for p in said["providers"]].count("openrouter") == 1 and said["one_only"] == ["openrouter", "elevenlabs"]
    with pytest.raises(ValueError):
        registry.add_provider(client.app.state.db, "openrouter")


def test_a_key_that_works_with_no_limit_or_little_left_is_flagged(quick):
    fake = FakeOpenRouter()
    said = asyncio.run(adapter_for(fake).whoami(KEY))
    assert said["alerts"] == [] and said["key"]["max_concurrent"] == 2 and said["credits"] == {}
    fake.key.update(limit=None, limit_remaining=None)
    assert openrouter.NO_LIMIT in asyncio.run(adapter_for(fake).whoami(KEY))["alerts"]
    fake.key.update(limit=50, limit_remaining=3.2)
    assert any("Less than $5" in a for a in asyncio.run(adapter_for(fake).whoami(KEY))["alerts"])


def test_an_invalid_key_and_a_management_key_are_refused(quick):
    fake = FakeOpenRouter()
    with pytest.raises(KeyProblem) as wrong:
        asyncio.run(adapter_for(fake).whoami("sk-or-v1-wrongwrongwrong"))
    assert wrong.value.status == "invalid"
    fake.key["is_management_key"] = True
    with pytest.raises(KeyProblem) as managing:
        asyncio.run(adapter_for(fake).whoami(KEY))
    assert managing.value.status == "invalid" and "management key" in str(managing.value)


def test_a_changed_price_is_an_alert(quick):
    fake = FakeOpenRouter()
    fake.models[0]["pricing_skus"] = dict(FLASH_SKUS, video_tokens="0.0000052")
    alerts = asyncio.run(adapter_for(fake).whoami(KEY))["alerts"]
    assert any("Seedance 2.6 Flash at 720p" in a and "0.0000052" in a for a in alerts)


# ---------------------------------------------------------------- the models

def test_only_the_allowed_models_still_listed_are_offered_with_the_studios_limits(quick):
    fake = FakeOpenRouter()
    found = {m["id"]: m for m in asyncio.run(adapter_for(fake).models(KEY))}
    assert set(found) == {"seedance_2_6_flash", "seedance_2_6"}   # Veo 4 is listed by OpenRouter, never offered
    full = found["seedance_2_6"]
    assert full["limits"]["resolutions"] == ["720p", "1080p"]   # 4K left out
    assert full["limits"]["aspect_ratios"] == ["16:9", "9:16", "1:1", "4:3", "3:4"]   # 21:9 left out
    assert full["limits"]["seconds"] == {"min": 4, "max": 30} and full["input_schema"]["properties"]["duration"]["default"] == 5
    assert full["limits"]["paid"] and full["limits"]["no_chain"] and full["limits"]["max_reference_images"] == 30
    assert full["input_schema"]["properties"]["reference_images"] == {
        "type": "array", "maxItems": 30, "title": "Reference pictures", "x-tag": "@Image{n}",
        "items": {"type": "string", "x-file": "image"}}
    assert full["input_schema"]["properties"]["prompt"]["maxLength"] == 10000
    assert "/" not in full["id"] and full["can_cancel"] is False
    fake.models = fake.models[1:]   # Flash no longer listed
    openrouter._listed.update(at=0.0, models=None)
    assert [m["id"] for m in asyncio.run(adapter_for(fake).models(KEY))] == ["seedance_2_6"]


def test_both_ids_are_known_loaded_and_listed(client, quick):
    with_openrouter(client, FakeOpenRouter())
    catalog = client.app.state.catalog
    for wid in (FLASH, FULL):
        assert provider_workflows.is_provider_id(wid) and provider_workflows.model_id_of(wid) in openrouter.MODELS

    async def look():
        return [await catalog.known(w) for w in (FLASH, FULL)], [(await catalog.load(w))["id"] for w in (FLASH, FULL)], \
            {i["id"]: i for i in await catalog.listing()}
    known, loaded, listing = client.portal.call(look) if hasattr(client, "portal") and client.portal else asyncio.run(look())
    assert known == [True, True] and loaded == [FLASH, FULL]
    assert listing[FLASH]["title"] == "Seedance 2.6 Flash" and listing[FULL]["title"] == "Seedance 2.6"
    assert listing[FLASH]["resolution"] == "1080p" and listing[FLASH]["seconds"] == {"min": 4, "max": 30} and listing[FLASH]["sound"]
    wf, schema = form(client, FLASH)
    assert wf["profile"]["title"] == "Seedance 2.6 Flash" and not schema["chain"] and wf["profile"]["hints"] == []
    assert schema["slots"].get("first_frame") and schema["slots"].get("last_frame")
    assert "OpenRouter" not in json.dumps(wf["profile"])   # users see the model's name only


# ---------------------------------------------------------------- the call

def test_the_body_text_frames_and_the_refused_mix():
    adapter = OpenRouter()
    body = adapter.body("seedance_2_6_flash", {"prompt": "A fox.", "duration": 4, "resolution": "720p", "aspect_ratio": "9:16", "sound": False})
    assert body == {"model": "bytedance/seedance-2.6-flash", "prompt": "A fox.", "duration": 4, "resolution": "720p",
                    "aspect_ratio": "9:16", "generate_audio": False}
    frames = adapter.body("seedance_2_6", {"prompt": "A fox.", "duration": 5, "first_frame": "data:image/png;base64,AA",
                                           "last_frame": "data:image/png;base64,BB"})
    assert [(f["frame_type"], f["image_url"]["url"]) for f in frames["frame_images"]] == [
        ("first_frame", "data:image/png;base64,AA"), ("last_frame", "data:image/png;base64,BB")]
    refs = adapter.body("seedance_2_6", {"prompt": "A fox.", "reference_images": ["data:image/png;base64,CC"]})
    assert refs["input_references"] == [{"type": "image_url", "image_url": {"url": "data:image/png;base64,CC"}}]
    with pytest.raises(RequestProblem) as mixed:
        adapter.body("seedance_2_6", {"prompt": "A fox.", "first_frame": "data:a", "reference_images": ["data:b"]})
    assert str(mixed.value) == "Seedance 2.6 takes either a first/last frame or reference pictures, not both."
    for wrong in (-1, 3, 31, 4.5):
        with pytest.raises(RequestProblem):
            adapter.body("seedance_2_6", {"prompt": "A fox.", "duration": wrong})
    with pytest.raises(RequestProblem):
        adapter.body("seedance_2_6", {"prompt": "A fox.", "aspect_ratio": "21:9"})


def test_a_picture_is_a_data_url_and_a_large_one_is_shrunk_on_a_copy(tmp_path):
    small = png()
    said = asyncio.run(OpenRouter().upload(KEY, name="a.png", data=small))
    assert said == "data:image/png;base64," + base64.b64encode(small).decode()
    big = png(4000, 2250)
    source = tmp_path / "big.png"
    source.write_bytes(big)
    shrunk = asyncio.run(OpenRouter().upload(KEY, path=source))
    from PIL import Image
    picture = Image.open(io.BytesIO(base64.b64decode(shrunk.split(",", 1)[1])))
    assert shrunk.startswith("data:image/jpeg;base64,") and max(picture.size) == openrouter.PICTURE_SIDE
    assert source.read_bytes() == big   # the user's file is never changed
    assert asyncio.run(OpenRouter().upload(KEY, path=source)) == shrunk   # the same every time (a resend's body)


def test_the_refused_mix_takes_no_credits(client, quick, monkeypatch):
    with_openrouter(client, FakeOpenRouter())
    wf, schema = form(client, FLASH)
    limits = dict(wf["profile"]["provider"]["limits"], max_reference_images=4)
    monkeypatch.setitem(wf["profile"]["provider"], "limits", limits)
    first = schema["slots"]["first_frame"]
    refs = {first: {"comfy_name": "a.png"}, "ref_1": {"comfy_name": "b.png"}}
    schema = dict(schema, refs=schema["refs"] + [{"id": "ref_1", "kind": "image"}])
    said = provider_workflows.limits_problem(wf, schema, {"refs": refs})
    assert said == "Seedance 2.6 Flash takes either a first/last frame or reference pictures, not both."   # its real name
    assert provider_workflows.limits_problem(wf, schema, {"refs": {first: {"comfy_name": "a.png"}}}) == ""


def test_text_only_first_frame_and_first_and_last_frame_are_made_and_charged_once(client, quick):
    fake = FakeOpenRouter()
    with_openrouter(client, fake)
    before = balance(client)
    settings, schema = settings_for(client)
    plain = post(client, settings).json()
    assert plain["credits"] == 480   # 4 s at 120 credits a second, 720p
    row = ended(client, plain["id"])
    assert row["status"] == "done" and fake.made == 1 and balance(client) == before - 480
    assert note(row)["cost_usd"] == 0.41 and note(row)["job"] == "vid_1"
    assert "frame_images" not in fake.posts[0] and fake.posts[0]["model"] == "bytedance/seedance-2.6-flash"
    first, last = schema["slots"]["first_frame"], schema["slots"]["last_frame"]
    one = {"id": queued(client, settings, {"ref:" + first: ("start.png", png(), "image/png")})}
    assert ended(client, one["id"])["status"] == "done"
    assert [f["frame_type"] for f in fake.posts[-1]["frame_images"]] == ["first_frame"]
    assert fake.posts[-1]["frame_images"][0]["image_url"]["url"].startswith("data:image/png;base64,")
    both = post(client, settings, {"ref:" + first: ("start.png", png(), "image/png"),
                                   "ref:" + last: ("end.png", png(color=(1, 2, 3)), "image/png")}).json()
    assert ended(client, both["id"])["status"] == "done"
    assert [f["frame_type"] for f in fake.posts[-1]["frame_images"]] == ["first_frame", "last_frame"]
    assert fake.made == 3 and fake.hosts == {"openrouter.ai"}
    # nothing personal is sent: no name, email or project, only what makes the clip
    assert all(set(p) <= {"model", "prompt", "duration", "resolution", "aspect_ratio", "generate_audio", "frame_images",
                          "input_references"} for p in fake.posts)
    assert ADMIN["email"] not in json.dumps(fake.posts)
    # a member's list never shows what OpenRouter charged in dollars
    shown = next(j for j in client.get("/api/jobs").json()["jobs"] if j["id"] == plain["id"])
    assert "cost_usd" not in json.dumps(shown)
    # the console's Jobs does
    assert note(console(client).get("/api/admin/jobs/" + plain["id"]).json())["cost_usd"] == 0.41


# ---------------------------------------------------------------- never paying twice

def test_a_submit_that_times_out_after_it_was_taken_is_one_job_and_one_charge(client, quick):
    fake = FakeOpenRouter()
    fake.script = ["timeout_after", "500", "409"]
    with_openrouter(client, fake)
    before = balance(client)
    settings, _ = settings_for(client)
    row = ended(client, post(client, settings).json()["id"])
    assert row["status"] == "done" and fake.made == 1 and len(fake.posts) == 4
    assert all(p == fake.posts[0] for p in fake.posts)   # the identical body every time
    assert balance(client) == before - 480


def test_a_submit_never_resolved_fails_without_another_key(client, quick, monkeypatch):
    fake = FakeOpenRouter()
    monkeypatch.setattr(openrouter, "SUBMIT_FOR", 0.2)
    fake.script = ["500"] * 100
    with_openrouter(client, fake)
    before = balance(client)
    settings, _ = settings_for(client)
    row = ended(client, post(client, settings).json()["id"])
    assert row["status"] == "failed" and "may have started" in row["error"] and fake.made == 0
    assert balance(client) == before   # refunded as any failed job


def restarted(client):
    """The app's restart, as JobManager.__init__ does it on the same database."""
    state = client.app.state
    JobManager(state.db, state.catalog, state.credits, state.outputs, lambda *a, **k: None, state.storage_dir / "tmp")
    state.jobs._wake()


def crash(client, job_id):
    """The worker following a job stops as if the app had died: the row stays 'running'."""
    jobs = client.app.state.jobs
    for task in list(jobs.working):
        jobs.loop.call_soon_threadsafe(task.cancel)
    until(lambda: not jobs.working)
    jobs.router.running.clear()


def test_a_restart_before_the_submit_fails_and_refunds(client, quick):
    with_openrouter(client, FakeOpenRouter())
    db = client.app.state.db
    before = balance(client)
    console(client).put("/api/admin/queue", json={"paused": True})
    settings, _ = settings_for(client)
    job_id = post(client, settings).json()["id"]
    db.run("UPDATE jobs SET status = 'running' WHERE id = ?", (job_id,))   # taken, not sent yet, when the app stopped
    restarted(client)
    row = job_row(client, job_id)
    assert row["status"] == "failed" and "restarted" in row["error"] and balance(client) == before


def test_a_restart_between_the_submit_and_the_saved_id_gets_the_same_job_back(client, quick):
    fake = FakeOpenRouter()
    fake.hold = True
    with_openrouter(client, fake)
    before = balance(client)
    settings, _ = settings_for(client)
    job_id = post(client, settings).json()["id"]
    until(lambda: note(job_row(client, job_id)).get("job"))
    crash(client, job_id)
    db = client.app.state.db
    kept = {k: v for k, v in note(job_row(client, job_id)).items() if k not in ("job", "request_id")}
    db.run("UPDATE jobs SET provider = ? WHERE id = ?", (json.dumps(kept), job_id))   # only the "sent" mark
    restarted(client)
    until(lambda: len(fake.posts) == 2)
    fake.hold = False
    row = ended(client, job_id)
    assert row["status"] == "done" and fake.made == 1 and fake.posts[0] == fake.posts[1]
    assert note(row)["job"] == "vid_1" and balance(client) == before - 480


def test_a_restart_while_rendering_follows_the_saved_id(client, quick):
    fake = FakeOpenRouter()
    fake.hold = True
    with_openrouter(client, fake)
    settings, _ = settings_for(client)
    job_id = post(client, settings).json()["id"]
    until(lambda: note(job_row(client, job_id)).get("job"))
    crash(client, job_id)
    restarted(client)
    until(lambda: job_row(client, job_id)["status"] == "running")
    fake.hold = False
    row = ended(client, job_id)
    assert row["status"] == "done" and len(fake.posts) == 1 and fake.made == 1


def test_a_comfyui_job_still_fails_on_a_restart(client):
    register(client)
    db = client.app.state.db
    user = db.one("SELECT id FROM users LIMIT 1")["id"]
    db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, cost, created, provider) "
           "VALUES ('cmf1', ?, 'x', 'video/@h3', 'video', '{}', 'running', 5, 1, ?)", (user, json.dumps({"kind": "comfyui"})))
    restarted(client)
    assert job_row(client, "cmf1")["status"] == "failed"


# ---------------------------------------------------------------- cancel

def test_a_cancel_before_the_submit_refunds_and_sends_nothing(client, quick):
    fake = FakeOpenRouter()
    with_openrouter(client, fake)
    before = balance(client)
    console(client).put("/api/admin/queue", json={"paused": True})
    settings, _ = settings_for(client)
    job_id = post(client, settings).json()["id"]
    assert client.delete("/api/jobs/" + job_id).status_code == 200
    assert job_row(client, job_id)["status"] == "cancelled" and balance(client) == before and fake.posts == []


def test_a_cancel_after_the_submit_asks_first_then_files_the_clip_and_charges_it(client, quick):
    fake = FakeOpenRouter()
    fake.hold = True
    provider_id, key_id = with_openrouter(client, fake)
    before = balance(client)
    settings, _ = settings_for(client)
    job_id = post(client, settings).json()["id"]
    until(lambda: note(job_row(client, job_id)).get("job"))
    asked = client.delete("/api/jobs/" + job_id)
    assert asked.status_code == 409 and asked.json()["detail"] == "This clip is already being made and will still be charged. Stop waiting for it?"
    assert console(client).delete("/api/admin/jobs/" + job_id).status_code == 409   # the console asks too
    assert client.delete("/api/jobs/{}?confirm=true".format(job_id)).status_code == 200
    assert job_id not in [j["id"] for j in client.get("/api/jobs").json()["jobs"]]   # stopped waiting
    fake.hold = False
    row = ended(client, job_id)
    assert row["status"] == "done" and note(row)["let_go"] and balance(client) == before - 480
    assert client.app.state.db.one("SELECT 1 FROM generations WHERE job_id = ?", (job_id,))   # in the library
    router = client.app.state.router
    router._spend.clear()
    assert router.spent_today(key_id) == 480   # the key's daily cap counts it


# ---------------------------------------------------------------- failures

@pytest.mark.parametrize("finish, words", [("failed", "it broke"), ("expired", "expired"), ("flagged", "content filter")])
def test_a_failed_expired_or_blocked_job_refunds_and_is_never_tried_again(client, quick, finish, words):
    fake = FakeOpenRouter()
    fake.finish = finish
    with_openrouter(client, fake)
    before = balance(client)
    settings, _ = settings_for(client)
    row = ended(client, post(client, settings).json()["id"])
    assert row["status"] == "failed" and words in row["error"] and balance(client) == before
    assert len(fake.posts) == 1   # no content filter ladder, no stand-in: one paid try


def test_a_prompt_blocked_at_submit_fails_once_in_plain_words(client, quick):
    fake = FakeOpenRouter()
    fake.script = [httpx.Response(403, json={"error": {"code": 403, "message": "Your input was flagged",
                                                       "metadata": {"reasons": ["violence"], "flagged_input": "x"}}})]
    _, key_id = with_openrouter(client, fake)
    row = ended(client, post(client, settings_for(client)[0]).json()["id"])
    assert row["status"] == "failed" and "content filter" in row["error"] and len(fake.posts) == 1
    assert registry.key(client.app.state.db, key_id)["status"] == "ok"   # the key stays healthy


def test_a_failed_download_is_tried_again_never_the_job(client, quick):
    fake = FakeOpenRouter()
    fake.download_fails = 2
    with_openrouter(client, fake)
    row = ended(client, queued(client, settings_for(client)[0]))
    assert row["status"] == "done" and fake.downloads == 3 and fake.made == 1
    fake.download_fails = -1
    row = ended(client, queued(client, settings_for(client)[0]))
    assert row["status"] == "failed" and "could not be downloaded" in row["error"] and fake.made == 2
    assert note(row)["job"] == "vid_2"   # kept for an admin to fetch


def test_a_polling_or_download_address_on_another_host_is_refused(quick):
    fake = FakeOpenRouter()
    fake.polling_url = "https://evil.example/api/v1/videos/vid_1"
    with pytest.raises(RequestProblem) as refused:
        asyncio.run(adapter_for(fake).start(KEY, "seedance_2_6_flash", {"prompt": "A fox.", "duration": 4}, {}, "k1"))
    assert "another host" in str(refused.value)
    assert not openrouter.safe("http://openrouter.ai/x") and not openrouter.safe("https://openrouter.ai.evil.example/x")
    assert not openrouter.safe("https://user:pw@openrouter.ai/x") and openrouter.safe(API + "/videos/1/content?index=0")
    with pytest.raises(ProviderProblem):
        asyncio.run(adapter_for(fake).fetch_output(KEY, "vid_1", 0, "x.mp4", [{"url": "https://cdn.example/v.mp4"}]))
    assert fake.hosts <= {"openrouter.ai"}


def answer(status, message="", metadata=None, headers=None):
    return httpx.Response(status, headers=headers or {}, json={"error": {"code": status, "message": message, "metadata": metadata or {}}})


def test_every_row_of_the_error_table():
    p = openrouter.problem
    assert isinstance(p(answer(401)), KeyProblem) and p(answer(401)).status == "invalid"
    busy = p(answer(402, "busy", {"limit_source": "openrouter_in_flight_budget"}, {"Retry-After": "12"}))
    assert isinstance(busy, KeyProblem) and busy.status == "rate_limited" and busy.retry_after == 12
    assert p(answer(402, "Insufficient credits")).status == "no_credit"
    assert p(answer(403, "Budget limit exceeded", {"limit_source": "openrouter_key_limit"})).status == "no_credit"
    flagged = p(answer(403, "flagged", {"reasons": ["violence"]}))
    assert isinstance(flagged, RequestProblem) and flagged.code == "content_filter"
    limited = p(answer(429, "slow down", headers={"Retry-After": "3"}))
    assert isinstance(limited, KeyProblem) and limited.status == "rate_limited" and limited.retry_after == 3
    for status in (400, 413, 422):
        assert isinstance(p(answer(status, "bad")), RequestProblem)
    assert isinstance(p(answer(404, "No endpoints found")), ProviderProblem)
    assert p(answer(400, "ZDR is enforced for this key")).code == "zdr" and "Zero Data Retention" in str(p(answer(400, "zdr")))
    assert isinstance(p(answer(503, "down")), ProviderProblem)
    leaked = p(answer(400, "bad image data:image/png;base64,QUJD and key sk-or-v1-secret123"))
    assert "base64,QUJD" not in str(leaked) and "sk-or-v1-secret123" not in str(leaked)


def test_retry_after_is_honoured_on_a_rate_limited_submit(quick):
    fake = FakeOpenRouter()
    fake.script = [answer(429, "slow down", headers={"Retry-After": "7"})]
    with pytest.raises(KeyProblem) as limited:
        asyncio.run(adapter_for(fake).start(KEY, "seedance_2_6_flash", {"prompt": "A fox.", "duration": 4}, {}, "k2"))
    assert limited.value.retry_after == 7 and fake.made == 0


# ---------------------------------------------------------------- prices and who may use them

def test_prices_at_both_resolutions_and_admins_only(client, quick):
    fake = FakeOpenRouter()
    with_openrouter(client, fake)
    credits = client.app.state.credits
    assert credits.cost(FLASH, 10, {"resolution": "720p"}) == 1200 and credits.cost(FLASH, 10, {"resolution": "1080p"}) == 2400
    assert credits.cost(FULL, 10, {"resolution": "720p"}) == 2900 and credits.cost(FULL, 10, {"resolution": "1080p"}) == 7134
    assert credits.enabled(FLASH, {"role": "admin"}) and not credits.enabled(FLASH, {"role": "user"})
    # a member who sends the id directly is refused, nothing charged
    client.post("/api/auth/logout")
    client.post("/api/auth/register", json={"name": "Bob", "email": "bob@example.com", "password": "another one"})
    bob_before = balance(client)
    refused = post(client, settings_for(client)[0])
    assert refused.status_code == 400 and balance(client) == bob_before and fake.posts == []


def test_our_cost_is_shown_beside_our_price_with_warnings(client, quick):
    with_openrouter(client, FakeOpenRouter())
    # Task 9: these prices were set at ₹88 a dollar, the value stored on the live studio until it is changed (the code's
    # default is now 100): checked at it
    console(client).put("/api/admin/pricing", json={"inr_per_usd": 88})
    listed = {w["id"]: w for w in console(client).get("/api/admin/pricing").json()["workflows"]}
    flash = listed[FLASH]["paid"]
    # the cost at 720p is at its largest size in the shapes offered: 4:3's 1112 × 834
    assert [(r["resolution"], r["price"], r["cost"]) for r in flash["rows"]] == [("720p", 120, 89.9), ("1080p", 240, 179.6)]
    assert flash["warnings"] == [] and listed[FLASH]["provider_price"] == ""
    client.app.state.db.run("UPDATE workflow_pricing SET credits_per_second = 80 WHERE workflow = ?", (FLASH,))
    client.app.state.credits.pricing_changed()
    flash = {w["id"]: w for w in console(client).get("/api/admin/pricing").json()["workflows"]}[FLASH]["paid"]
    assert any(w.startswith("Below cost at 720p") for w in flash["warnings"])


def test_a_model_with_no_price_of_its_own_is_refused_never_priced_at_the_video_rate(client, quick):
    fake = FakeOpenRouter()
    with_openrouter(client, fake)
    db = client.app.state.db
    db.run("UPDATE workflow_pricing SET credits_per_second = NULL WHERE workflow = ?", (FLASH,))
    client.app.state.credits.pricing_changed()
    before = balance(client)
    refused = post(client, settings_for(client)[0])
    assert refused.status_code == 400 and "no price of its own" in refused.json()["detail"]
    assert balance(client) == before and fake.posts == []


# ---------------------------------------------------------------- the agent

def test_a_failed_h3_job_never_becomes_a_seedance_job():
    from scene import jobs
    for model in ("h3_all_in_one", "video_minimax_h3", "seedance_2_5"):
        assert not set(jobs.FILTER_STAND_IN.get(model, ())) & set(openrouter.MODELS)
    assert not any(set(v) & set(openrouter.MODELS) for v in jobs.FILTER_STAND_IN.values())


def test_the_agent_is_told_of_paid_models_in_one_line_only():
    from scene import agent
    assert agent.paid_part([]) == ""
    said = agent.paid_part([{"title": "Seedance 2.6 Flash", "id": FLASH, "price": "120 credits a second"},
                            {"title": "Seedance 2.6", "id": FULL, "price": "290 credits a second"}])
    assert "never plan a step on one" in said and "MiniMax H3 stays the first choice" in said
    # families only (over a hundred names would not be one short line), one line, no prices
    assert "video: Seedance (2)" in said and "Seedance 2.6 Flash" not in said and "credits" not in said and "\n" not in said


# ---------------------------------------------------------------- the migration

def load_migration():
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0029_openrouter.py"
    spec = importlib.util.spec_from_file_location("migration_0029", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_running_the_migration_twice_leaves_one_card_and_keeps_a_changed_price(database):
    migration = load_migration()
    said = []
    migration.sql = said.append
    priced(database)
    database.run("UPDATE workflow_pricing SET credits_per_second = 150 WHERE workflow = ?", (FLASH,))
    migration.upgrade()
    for statement in said:
        database.run(statement)
    fake_models.allow_kind(database)   # the migration's kinds check left out the tests' own kind: put it back
    rows = database.all("SELECT * FROM providers WHERE kind = 'openrouter'")
    assert len(rows) == 1 and rows[0]["legacy"] == "openrouter:main"
    assert database.one("SELECT credits_per_second FROM workflow_pricing WHERE workflow = ?", (FLASH,))["credits_per_second"] == 150


def test_the_migration_up_and_down(scratch):  # noqa: F811
    from scene import schema
    schema.upgrade(scratch, "0028")
    schema.upgrade(scratch, "0029")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT count(*) FROM providers WHERE kind = 'openrouter'").fetchone()[0] == 1
        rows = dict(conn.execute("SELECT workflow, credits_per_second FROM workflow_pricing WHERE admins_only = 1 "
                                 "AND workflow LIKE 'video/@seedance_2_6%'").fetchall())
        assert rows == {FLASH: 120, FULL: 290}
    schema.downgrade(scratch, "0028")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT count(*) FROM providers WHERE kind = 'openrouter'").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM workflow_pricing WHERE workflow LIKE 'video/@seedance_2_6%'").fetchone()[0] == 0
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO providers (kind, name, base_url, active, priority) VALUES ('openrouter', 'x', '', 1, 0)")
    schema.upgrade(scratch)


# ---------------------------------------------------------------- reference pictures (Seedance)

def noise_png(side=1100, seed=1):
    """A picture that hardly compresses: about 3.6 MB as a PNG."""
    import random
    from PIL import Image
    data = random.Random(seed).randbytes(side * side * 3)
    out = io.BytesIO()
    Image.frombytes("RGB", (side, side), data).save(out, "PNG", compress_level=1)
    return out.getvalue()


def test_fourteen_pictures_make_one_job_in_order_at_the_price_of_its_seconds(client, quick):
    fake = FakeOpenRouter()
    with_openrouter(client, fake)
    before = balance(client)
    settings, schema = settings_for(client, seconds=30)
    settings["options"]["aspect_ratio"] = "9:16"
    pictures = {"ref:ref_{}".format(n): ("p{}.png".format(n), png(color=(n * 10, 5, 5)), "image/png") for n in range(1, 15)}
    said = post(client, settings, pictures).json()
    assert said["credits"] == 3600   # 30 s at 120 credits a second, 720p: the pictures add nothing
    row = ended(client, said["id"])
    assert row["status"] == "done" and fake.made == 1 and balance(client) == before - 3600
    sent = fake.posts[-1]
    assert "frame_images" not in sent and sent["duration"] == 30 and sent["aspect_ratio"] == "9:16"
    urls = [r["image_url"]["url"] for r in sent["input_references"]]
    assert len(urls) == 14
    from PIL import Image
    colors = [Image.open(io.BytesIO(base64.b64decode(u.split(",", 1)[1]))).convert("RGB").getpixel((0, 0))[0] for u in urls]
    assert colors == [n * 10 for n in range(1, 15)]   # @Image1 is the first sent


def test_one_picture_over_the_limit_or_frames_with_pictures_take_no_credits(client, quick):
    fake = FakeOpenRouter()
    with_openrouter(client, fake)
    before = balance(client)
    settings, schema = settings_for(client)
    too_many = {"ref:ref_{}".format(n): ("p{}.png".format(n), png(), "image/png") for n in range(1, 32)}
    refused = post(client, settings, too_many)
    assert refused.status_code >= 400 and "30" in refused.text
    first = schema["slots"]["first_frame"]
    mixed = post(client, settings, {"ref:" + first: ("start.png", png(), "image/png"), "ref:ref_1": ("a.png", png(), "image/png")})
    assert mixed.status_code >= 400 and "Seedance 2.6 Flash takes either a first/last frame or reference pictures" in mixed.text
    assert fake.made == 0 and balance(client) == before


def test_large_pictures_are_shrunk_to_fit_the_request_the_same_way_every_time():
    adapter = OpenRouter()
    big = "data:image/png;base64," + base64.b64encode(noise_png()).decode()
    assert len(big) > 4_000_000
    input = {"prompt": "A fox.", "duration": 10, "reference_images": [big] * 14}
    body = adapter.body("seedance_2_6_flash", input)
    assert len(json.dumps(body)) < openrouter.REQUEST_BYTES < openrouter.OPENROUTER_MOST_BYTES and len(body["input_references"]) == 14
    thirty = adapter.body("seedance_2_5", dict(input, reference_images=[big] * 30))   # the most Seedance 2.5 takes
    assert len(json.dumps(thirty)) < openrouter.OPENROUTER_MOST_BYTES and len(thirty["input_references"]) == 30
    assert adapter.body("seedance_2_6_flash", input) == body   # a resend's body is identical
    small = adapter.body("seedance_2_6_flash", {"prompt": "A fox.", "reference_images": [big] * 2})
    assert small["input_references"][0]["image_url"]["url"] == big   # what fits is sent as it is
    with pytest.raises(RequestProblem) as over:
        adapter.body("seedance_2_6_flash", {"prompt": "A fox.", "reference_images": ["data:image/png;base64,AA"] * 31})
    assert "at most 30" in str(over.value)
    with pytest.raises(RequestProblem) as none:
        adapter.body("veo_3_1", {"prompt": "A fox.", "duration": 4, "reference_images": ["data:image/png;base64,AA"]})
    assert "takes no reference pictures" in str(none.value)


def test_a_long_prompt_is_not_cut_at_4000_characters(client, quick):
    with_openrouter(client, FakeOpenRouter())
    wf, schema = form(client, FLASH)
    assert agent.prompt_chars(schema) == 10000
    long = "Shot 1: a fox runs. " * 400   # 8,000 characters
    assert OpenRouter().body("seedance_2_6_flash", {"prompt": long})["prompt"] == long.strip()
    with pytest.raises(RequestProblem):
        OpenRouter().body("seedance_2_6_flash", {"prompt": "x" * 10001})


def test_the_agent_sees_the_limit_and_one_step_keeps_all_fourteen_pictures_in_order(client, quick):
    with_openrouter(client, FakeOpenRouter())
    wf, schema = form(client, FLASH)
    offered = agent.offer(schema)
    assert offered["max_reference_images"] == 30 and "never both" in offered["frames_or_refs"]
    listed = [r for r in offered["references"] if "slots" in r][0]
    assert listed["slots"].startswith("ref_1 to ref_30") and "@Image1" in listed["named_in_prompt"]
    selection = {100 + n: {"name": "p{}.png".format(n), "kind": "image"} for n in range(1, 15)}
    step = {"tool": "generate", "workflow": FLASH, "prompt": "Shot 1 (0-2 s): @Image1 …", "duration": 30, "start_from": 0,
            "uses": [{"item": 100 + n, "asset": 0, "slot": "ref_{}".format(n)} for n in range(1, 15)]}
    uses = agent.uses_for(schema, step, selection)
    assert [u["id"] for u in uses] == [100 + n for n in range(1, 15)] and [u["slot"] for u in uses] == ["ref_{}".format(n) for n in range(1, 15)]
    settings, start = agent.settings_for(schema, step, set(selection), None, {u["slot"] for u in uses}, {u["id"] for u in uses})
    assert start is None and settings["values"][[c["id"] for c in schema["controls"] if c["role"] == "duration"][0]] == 30
