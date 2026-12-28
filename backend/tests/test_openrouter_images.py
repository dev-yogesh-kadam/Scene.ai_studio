"""OpenRouter's picture models (providers/openrouter_images.py, the Image API; migration 0034): every model of the
allow-list (the body sent, its price at each size and quality at or above cost, pictures over its maximum refused, not
offered when OpenRouter stops listing it), never paying twice for a picture (a timeout, a 5xx, a restart in the middle,
a cancel before and after sending: one call at most, credits right each time), what comes back checked (not a picture,
too large, an SVG with a script), the migration up, down and twice, Offer all by kind, and the agent's names.

Everything runs against a fake OpenRouter (httpx.MockTransport): no test makes a paid call."""

from orgs_help import set_credits  # Task 5: credits are an organization's
import asyncio
import base64
import importlib.util
import json
import math
from pathlib import Path

import httpx
import pytest

from scene import agent
from scene.providers import openrouter, registry
from scene.providers import openrouter_images as images
from scene.providers import workflows as provider_workflows
from scene.providers.base import ProviderProblem, RequestProblem
from scene.comfy import workflows
from test_api import console, register
from test_openrouter import (KEY, FakeOpenRouter, adapter_for, balance, card, crash, ended, job_row, note, png,  # noqa: F401
                             post, quick, restarted, until)
from test_schema import scratch  # noqa: F401 (a fixture)

HERE = Path(__file__).resolve().parent
LISTING = json.loads((HERE / "openrouter_image_models_2026-12-24.json").read_text(encoding="utf-8"))["data"]
CR_PER_USD = 880   # ₹88 a dollar, ₹100 per 1,000 credits
OFFERED = images.offered_ids()
KEPT_OFF = [m for m, e in images.IMAGES.items() if e.get("off")]
NANO = "image/@nano_banana_3"


def migration():
    path = HERE.parent / "migrations" / "versions" / "0034_openrouter_image_models.py"
    spec = importlib.util.spec_from_file_location("migration_0034", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


M34 = migration()


def wid(model_id):
    return provider_workflows.workflow_id("image", model_id)


class PictureOpenRouter(FakeOpenRouter):
    """The fake OpenRouter with its Image API as the docs of 24 Dec 2026 describe it: the 70 picture models listed that
    day, their endpoints' prices, and POST /images answering with the picture. `pictures`: what the next POSTs do
    ("timeout", "500", "connect", "svg", "junk", "huge", "flagged", "hold", or an httpx.Response)."""

    def __init__(self):
        super().__init__()
        self.image_models = json.loads(json.dumps(LISTING))
        self.picture_posts, self.pictures, self.endpoint_calls, self.released = [], [], 0, False
        self.lines = {k: [dict(zip(("billable", "unit", "variant", "cost_usd"), line)) for line in v]
                      for k, v in images.LISTED.items()}

    def __call__(self, request):
        path = request.url.path
        if path.startswith("/api/v1/images") and request.headers.get("authorization") == "Bearer " + KEY:
            if path == "/api/v1/images/models":
                return httpx.Response(200, json={"data": self.image_models})
            if path.endswith("/endpoints"):
                self.endpoint_calls += 1
                model = path[len("/api/v1/images/models/"):-len("/endpoints")]
                return httpx.Response(200, json={"id": model, "endpoints": [{"provider_slug": "x", "pricing": self.lines.get(model, [])}]})
            if path == "/api/v1/images" and request.method == "POST":
                return self.picture(request)
        return super().__call__(request)

    def picture(self, request):
        action = self.pictures.pop(0) if self.pictures else None
        if action == "connect":
            raise httpx.ConnectError("no route", request=request)   # never reached OpenRouter: nothing made
        self.picture_posts.append(json.loads(request.content))
        if isinstance(action, httpx.Response):
            return action
        if action == "timeout":
            raise httpx.ReadTimeout("the answer was lost", request=request)
        if action == "500":
            return httpx.Response(502, json={"error": {"code": 502, "message": "upstream"}})
        if action == "flagged":
            return httpx.Response(403, json={"error": {"code": 403, "message": "Your input was flagged",
                                                       "metadata": {"reasons": ["violence"], "flagged_input": "x"}}})
        if action == "hold":
            return self.held()
        return self.answer(action)

    async def held(self):
        while not self.released:
            await asyncio.sleep(0.02)
        return self.answer(None)

    @staticmethod
    def answer(action):
        data, media = png(), "image/png"
        if action == "svg":
            data, media = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "image/svg+xml"
        elif action == "junk":
            data = b"not a picture at all"
        elif action == "huge":
            data = b"\x89PNG" + b"0" * (images.PICTURE_MOST + 10)
        return httpx.Response(200, json={"created": 1, "data": [{"b64_json": base64.b64encode(data).decode("ascii"),
                                                                 "media_type": media}],
                                         "usage": {"prompt_tokens": 0, "completion_tokens": 1120, "cost": 0.0336}})


@pytest.fixture
def fresh():
    openrouter._listed_images.update(at=0.0, models=None)
    openrouter._image_prices.update(at=0.0, lines={})
    yield
    openrouter._listed_images.update(at=0.0, models=None)
    openrouter._image_prices.update(at=0.0, lines={})


def priced_all(db):
    """Migration 0034's price rows on the test database (its SELECTs answered by the test database)."""
    M34.sql = db.run
    M34._rows = lambda statement: [(r["factors"], r["base_credits"]) for r in db.all(statement)]
    M34.upgrade()


def with_pictures(client, fake, credits=1_000_000):
    """The admin signed in, every picture model's price row, and a key on the OpenRouter card."""
    register(client)
    set_credits(client.app.state.db, credits)
    priced_all(client.app.state.db)
    client.app.state.credits.pricing_changed()
    provider = card(client)
    client.app.state.router.adapters[provider["id"]] = adapter_for(fake)
    said = console(client).post("/api/admin/providers/keys", json={"provider_id": provider["id"], "secret": KEY, "label": "Studio"}).json()
    assert said["saved"] and said["check"]["ok"], said
    return provider["id"], said["key_id"]


def offered_models(fake=None):
    openrouter._listed_images.update(at=0.0, models=None)
    return {m["id"]: m for m in asyncio.run(adapter_for(fake or PictureOpenRouter()).models(KEY)) if m["capability"] == "image"}


def job(client, model_id, prompt="A red bicycle by a blue door.", **options):
    rows = [r for r in registry.models(client.app.state.db) if r["model_id"] == model_id]
    schema = workflows.describe(provider_workflows.build(rows[0]))
    roles = {c["role"]: c["id"] for c in schema["controls"] if c["role"]}
    values = {roles["prompt"]: prompt} if "prompt" in roles else {}
    return {"workflow": wid(model_id), "values": values, "options": options}, schema


def sent_body(model_id, **input):
    return images.body(model_id, dict({"prompt": "a cat"}, **input), lambda words, code: RequestProblem(words, code=code))


# ---------------------------------------------------------------- the allow-list

def test_the_live_list_is_70_and_68_are_offered_or_kept_off_for_a_named_reason():
    listed = {m["id"] for m in LISTING}
    assert len(listed) == 70 and len(images.IMAGES) == 68
    ours = {e["id"] for e in images.IMAGES.values()}
    assert listed - ours == {"google/gemini-3.1-flash-image-preview", "google/gemini-3-pro-image-preview"}
    assert ours <= listed and all("/" not in m for m in images.IMAGES)
    vectors = [m for m, e in images.IMAGES.items() if e.get("vector")]
    assert len(vectors) == 6
    assert len(OFFERED) == (57 if images.SVG_READY else 51) and len(KEPT_OFF) == (11 if images.SVG_READY else 17)
    off = {m: images.IMAGES[m]["off"] for m in KEPT_OFF}
    assert sum(1 for m in off if m.startswith("gpt")) == 6 and sum(1 for m in off if m.startswith("mai")) == 4
    assert "hy_world_2_1_panorama" in off and all((m in off) != images.SVG_READY for m in vectors)
    assert all(off.values())   # each says why


def test_names_near_studios_own_comfyui_models_say_cloud():
    names = {e["name"] for e in images.IMAGES.values()}
    for name in ("MiniMax H3 Image Cloud", "MiniMax H3 Image Highspeed Cloud", "FLUX 3 Image Klein Cloud",
                 "FLUX.2 Klein 4B Cloud", "Krea 2 Medium Turbo Cloud", "Qwen Image 2.1 Pro Cloud", "Qwen Image 2.1 Turbo Cloud"):
        assert name in names
    assert "MiniMax H3 Image" not in names and "FLUX 3 Image Klein" not in names


@pytest.mark.parametrize("model_id", OFFERED)
def test_every_offered_model_sends_only_what_it_lists_and_refuses_too_many_pictures(model_id, quick, fresh):
    entry, row = images.IMAGES[model_id], next(m for m in LISTING if m["id"] == images.IMAGES[model_id]["id"])
    made = offered_models()[model_id]
    listed = row["supported_parameters"]
    body = sent_body(model_id, reference_images=["data:image/png;base64," + base64.b64encode(png()).decode()] * entry["refs"][0])
    assert body["model"] == entry["id"]
    assert set(body) - {"model", "prompt", "input_references"} <= set(listed)   # only settings the model lists
    assert body.get("n", 1) == 1 and ("n" in body) == ("n" in listed)            # one picture a job
    assert "8K" not in made["limits"]["resolutions"] and body.get("output_format") != "gif"
    assert made["limits"]["paid"] and made["limits"]["once"] and made["capability"] == "image"
    if entry.get("prompt", True):
        assert body["prompt"] == "a cat"
    else:
        assert "prompt" not in body and "prompt" not in made["input_schema"]["properties"]
    high = entry["refs"][1]
    too_many = ["data:image/png;base64," + base64.b64encode(png()).decode()] * (high + 1)
    with pytest.raises(RequestProblem):
        sent_body(model_id, reference_images=too_many)
    if entry["refs"][0]:
        with pytest.raises(RequestProblem) as none:
            sent_body(model_id)
        assert none.value.code == "needs_picture"
    if not entry.get("shapes"):
        assert "aspect_ratio" not in made["input_schema"]["properties"]   # Remove Background: no shape shown


@pytest.mark.parametrize("model_id", images.priced_ids())
def test_every_size_and_quality_is_priced_at_or_above_cost_with_every_picture_given(model_id):
    entry, table = images.IMAGES[model_id], M34.PRICES[wid(model_id)]
    assert table == images.price_table(model_id)   # the migration's numbers are the table's
    for k, usd in entry["usd"].items():
        resolution, _, quality = k.partition("|")
        for refs in sorted({0, entry["refs"][1]}):
            chosen = {"resolution": resolution, "quality": quality, "references": refs, "prompt_bytes": 5000}
            from scene.credits import Credits
            price = Credits.table_price(table, chosen)
            cost = images.usd_cost(model_id, resolution, quality, refs, 5000) * CR_PER_USD
            assert price is not None and price >= cost * 1.29, (model_id, k, refs, price, cost)


def test_a_cost_from_the_examples_in_the_brief():
    assert images.credits_of(0.02, CR_PER_USD) == 23
    assert images.price_table("seedream_5_5")["per_reference"] == 10   # $0.008 a picture given
    assert images.price_table("nano_banana_3")["prices"] == {"1K|": 39, "2K|": 58, "4K|": 130}   # 1,120 / 1,680 / 3,780 tokens
    assert images.price_table("flux_3_1_image")["prices"]["4K|high"] == math.ceil(0.21 * 880 * 1.3)


def test_a_model_is_not_offered_once_openrouter_stops_listing_it(quick, fresh):
    fake = PictureOpenRouter()
    assert set(offered_models(fake)) == set(OFFERED)
    fake.image_models = [m for m in fake.image_models if m["id"] != "google/gemini-nano-banana-3"]
    assert "nano_banana_3" not in offered_models(fake) and len(offered_models(fake)) == len(OFFERED) - 1


def test_a_listing_that_fails_keeps_the_video_models(quick, fresh):
    found = asyncio.run(adapter_for(FakeOpenRouter()).models(KEY))   # 404 on /images/models
    assert found and all(m["capability"] != "image" for m in found)


# ---------------------------------------------------------------- the call: never twice

def made_once(fake, model_id="nano_banana_3", **input):
    adapter = adapter_for(fake)
    return adapter, asyncio.run(adapter.start(KEY, model_id, dict({"prompt": "a cat", "resolution": "2K"}, **input), {}, "idem"))


def test_a_picture_is_written_at_once_followed_at_once_and_moved_into_place(quick, fresh, tmp_path):
    fake = PictureOpenRouter()
    adapter, started = made_once(fake)
    assert started["status"] == "succeeded" and started["cost_usd"] == 0.0336 and len(fake.picture_posts) == 1
    assert fake.picture_posts[0] == {"model": "google/gemini-nano-banana-3", "prompt": "a cat", "n": 1, "resolution": "2K",
                                     "aspect_ratio": "1:1"}
    answer = asyncio.run(adapter.follow(KEY, started["id"]))
    assert answer["outputs"] == [{"name": "picture.png", "type": "image", "mime": "image/png"}]
    target = tmp_path / "out.png"
    asyncio.run(adapter.fetch_output(KEY, started["id"], 0, target, answer["outputs"]))
    assert target.read_bytes() == png() and len(fake.picture_posts) == 1


@pytest.mark.parametrize("action, kind, words", [
    ("timeout", RequestProblem, "may have made this picture"),
    ("500", RequestProblem, "may have made this picture"),
    ("connect", ProviderProblem, "could not be reached"),
    ("svg", RequestProblem, "SVG"),
    ("junk", RequestProblem, "not a picture"),
    ("huge", RequestProblem, "larger than Studio takes"),
    ("flagged", RequestProblem, "content filter refused"),
])
def test_what_goes_wrong_is_never_sent_again(quick, fresh, action, kind, words):
    fake = PictureOpenRouter()
    fake.pictures = [action]
    with pytest.raises(kind) as said:
        made_once(fake)
    assert words in str(said.value)
    assert len(fake.picture_posts) == (0 if action == "connect" else 1)   # one call at most
    assert not any(f.name.startswith(images.REF_PREFIX) and f.suffix == ".svg" for f in openrouter.FOLDER.glob("*"))


def test_a_signed_link_is_fetched_without_the_key_and_only_from_openrouters_storage(quick, fresh):
    fake = PictureOpenRouter()
    hosts = []

    def handler(request):
        hosts.append((request.url.host, request.headers.get("authorization")))
        if request.url.host == "storage.googleapis.com":
            return httpx.Response(200, content=png())
        return fake(request)
    fake.pictures = [httpx.Response(200, json={"data": [{"url": "https://storage.googleapis.com/x/p.png", "media_type": "image/png"}]})]
    adapter = openrouter.OpenRouter(http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    started = asyncio.run(adapter.start(KEY, "nano_banana_3", {"prompt": "a cat"}, {}, "idem"))
    assert started["status"] == "succeeded" and ("storage.googleapis.com", None) in hosts   # no key sent there
    fake.pictures = [httpx.Response(200, json={"data": [{"url": "https://evil.example/p.png"}]})]
    with pytest.raises(RequestProblem):
        asyncio.run(adapter.start(KEY, "nano_banana_3", {"prompt": "a cat"}, {}, "idem"))
    assert not any(h == "evil.example" for h, _ in hosts)


def test_a_picture_given_to_a_megapixel_model_is_shrunk_first():
    from PIL import Image
    import io
    big = io.BytesIO()
    Image.new("RGB", (2048, 2048), (1, 2, 3)).save(big, "PNG")
    url = "data:image/png;base64," + base64.b64encode(big.getvalue()).decode()
    body = sent_body("flux_2_flex", reference_images=[url])
    sent = body["input_references"][0]["image_url"]["url"]
    picture = Image.open(io.BytesIO(base64.b64decode(sent.split(",", 1)[1])))
    assert picture.size[0] * picture.size[1] <= 1_000_000
    assert sent_body("flux_2_flex", reference_images=[url]) == body   # the same every time


# ---------------------------------------------------------------- jobs: credits right in each case

def test_a_picture_job_is_charged_its_size_and_pictures_and_filed(client, quick, fresh):
    fake = PictureOpenRouter()
    with_pictures(client, fake)
    before = balance(client)
    settings, schema = job(client, "seedream_5_5", resolution="2K", aspect_ratio="16:9")
    priced = client.post("/api/estimate", json=settings).json()
    assert priced["credits"] == 91 and priced["choices"]["resolution"] == {"1K": 23, "2K": 91}   # beside each choice
    said = post(client, settings, {"ref:ref_1": ("a.png", png(), "image/png"), "ref:ref_2": ("b.png", png(color=(1, 2, 3)), "image/png")})
    assert said.status_code == 200, said.text
    assert said.json()["credits"] == 91 + 2 * 10   # each picture given: $0.008 -> 10 credits
    row = ended(client, said.json()["id"])
    assert row["status"] == "done", row["error"]
    assert balance(client) == before - 111 and len(fake.picture_posts) == 1
    assert fake.picture_posts[0]["resolution"] == "2K" and len(fake.picture_posts[0]["input_references"]) == 2
    assert note(row)["cost_usd"] == 0.0336 and note(row)["paid"] and note(row)["once"]
    assert client.app.state.db.one("SELECT kind FROM generations WHERE job_id = ?", (row["id"],))["kind"] == "image"


def test_a_size_with_no_price_of_its_own_is_refused_never_priced_at_the_image_rate(client, quick, fresh):
    fake = PictureOpenRouter()
    with_pictures(client, fake)
    db = client.app.state.db
    db.run("DELETE FROM workflow_pricing WHERE workflow = ?", (NANO,))
    client.app.state.credits.pricing_changed()
    settings, _ = job(client, "nano_banana_3")
    refused = post(client, settings)
    assert refused.status_code == 400 and "no price of its own" in refused.json()["detail"]
    db.run("UPDATE workflow_pricing SET factors = ? WHERE workflow = 'image/@seedream_5_5'",
           (json.dumps({"image_prices": {"prices": {"1K|": 23}, "default": "1K|"}}),))
    client.app.state.credits.pricing_changed()
    settings, _ = job(client, "seedream_5_5", resolution="2K")
    refused = post(client, settings)
    assert refused.status_code == 400 and "at this size" in refused.json()["detail"] and fake.picture_posts == []


def test_an_edit_model_needs_its_picture_before_credits_are_taken(client, quick, fresh):
    fake = PictureOpenRouter()
    with_pictures(client, fake)
    before = balance(client)
    settings, schema = job(client, "recraft_remove_background")
    assert not any(c["role"] == "prompt" for c in schema["controls"]) and not schema["options"]   # no words, no shape
    refused = post(client, settings)
    said = refused.json()["detail"]
    assert refused.status_code == 400 and ("add one" in said or "Add a file" in said) and balance(client) == before
    done = post(client, settings, {"ref:ref_1": ("a.png", png(), "image/png")})
    assert done.status_code == 200 and ended(client, done.json()["id"])["status"] == "done"
    assert "prompt" not in fake.picture_posts[0] and balance(client) == before - 12


@pytest.mark.parametrize("action", ["timeout", "500", "flagged", "svg"])
def test_a_lost_or_refused_picture_fails_once_and_the_credits_come_back(client, quick, fresh, action):
    fake = PictureOpenRouter()
    fake.pictures = [action]
    with_pictures(client, fake)
    before = balance(client)
    settings, _ = job(client, "nano_banana_3")
    row = ended(client, post(client, settings).json()["id"])
    assert row["status"] == "failed" and balance(client) == before and len(fake.picture_posts) == 1
    if action in ("timeout", "500"):
        assert "may have made this picture" in row["error"]
    if action == "flagged":
        assert "content filter refused" in row["error"]   # once, in plain words, never on another model


def test_a_connection_never_made_is_not_a_paid_call(client, quick, fresh):
    fake = PictureOpenRouter()
    fake.pictures = ["connect"]
    with_pictures(client, fake)
    before = balance(client)
    settings, _ = job(client, "nano_banana_3")
    row = ended(client, post(client, settings).json()["id"])
    assert row["status"] == "failed" and balance(client) == before and fake.picture_posts == []


def test_a_restart_in_the_middle_fails_it_with_a_refund_and_never_sends_it_again(client, quick, fresh):
    fake = PictureOpenRouter()
    fake.pictures = ["hold"]
    with_pictures(client, fake)
    before = balance(client)
    settings, _ = job(client, "nano_banana_3")
    job_id = post(client, settings).json()["id"]
    until(lambda: fake.picture_posts)
    sent = note(job_row(client, job_id))
    assert sent["paid"] and sent["once"] and sent["sent"]
    crash(client, job_id)
    restarted(client)
    row = job_row(client, job_id)
    assert row["status"] == "failed" and "may have made this picture" in row["error"] and balance(client) == before
    fake.released = True
    assert len(fake.picture_posts) == 1


def test_a_cancel_before_sending_refunds_and_sends_nothing(client, quick, fresh):
    fake = PictureOpenRouter()
    with_pictures(client, fake)
    before = balance(client)
    console(client).put("/api/admin/queue", json={"paused": True})
    settings, _ = job(client, "nano_banana_3")
    job_id = post(client, settings).json()["id"]
    assert client.delete("/api/jobs/" + job_id).status_code == 200
    assert job_row(client, job_id)["status"] == "cancelled" and balance(client) == before and fake.picture_posts == []


def test_a_cancel_after_sending_asks_first_then_keeps_the_picture_and_its_charge(client, quick, fresh):
    fake = PictureOpenRouter()
    fake.pictures = ["hold"]
    with_pictures(client, fake)
    before = balance(client)
    settings, _ = job(client, "nano_banana_3")
    job_id = post(client, settings).json()["id"]
    until(lambda: fake.picture_posts)
    asked = client.delete("/api/jobs/" + job_id)
    assert asked.status_code == 409 and "will still be charged" in asked.json()["detail"]
    assert client.delete("/api/jobs/{}?confirm=true".format(job_id)).status_code == 200
    fake.released = True
    row = ended(client, job_id)
    assert row["status"] == "done" and balance(client) == before - 39 and len(fake.picture_posts) == 1
    assert client.app.state.db.one("SELECT 1 FROM generations WHERE job_id = ?", (job_id,))


# ---------------------------------------------------------------- prices read once a day, alerts

def test_endpoint_prices_are_read_once_a_day_or_on_test_and_a_change_is_an_alert(quick, fresh):
    fake = PictureOpenRouter()
    adapter = adapter_for(fake)
    assert asyncio.run(adapter.whoami(KEY))["alerts"] == [] and fake.endpoint_calls == len(OFFERED)
    asyncio.run(adapter.whoami(KEY))
    assert fake.endpoint_calls == len(OFFERED)   # the day's copy: no call again
    fake.lines["google/gemini-nano-banana-3"][0]["cost_usd"] = 0.00004

    async def tested():
        openrouter.FRESH_PRICES.set(True)
        return await adapter.whoami(KEY)
    alerts = asyncio.run(tested())["alerts"]
    assert fake.endpoint_calls == 2 * len(OFFERED)
    assert alerts == ["OpenRouter's prices for Nano Banana 3 have changed since 24 Dec 2026: check its price in Pricing."]


def test_the_console_shows_the_cost_beside_each_size(client, quick, fresh):
    with_pictures(client, PictureOpenRouter())
    # Task 9: these prices were set at ₹88 a dollar, the value stored on the live studio until it is changed (the code's
    # default is now 100): checked at it
    console(client).put("/api/admin/pricing", json={"inr_per_usd": 88})
    rows = console(client).get("/api/admin/pricing").json()["workflows"]
    nano = next(r for r in rows if r["id"] == NANO)
    paid = nano["paid"]
    assert [r["resolution"] for r in paid["rows"]] == ["1K", "2K", "4K"] and paid["warnings"] == []
    assert paid["rows"][0]["price"] == 39 and paid["rows"][0]["cost"] == round(0.0336 * 880, 1)
    client.app.state.db.run("UPDATE workflow_pricing SET factors = ? WHERE workflow = ?",
                            (json.dumps({"image_prices": dict(M34.PRICES[NANO], prices={"1K|": 20, "2K|": 58, "4K|": 130})}), NANO))
    client.app.state.credits.pricing_changed()
    rows = console(client).get("/api/admin/pricing").json()["workflows"]
    assert any("Below cost at 1K" in w for w in next(r for r in rows if r["id"] == NANO)["paid"]["warnings"])


# ---------------------------------------------------------------- Offer all, by kind

def test_offer_all_chooses_video_image_or_both_and_says_how_many(client, quick, fresh):
    with_pictures(client, PictureOpenRouter())
    # Task 9: these prices were set at ₹88 a dollar, the value stored on the live studio until it is changed (the code's
    # default is now 100): checked at it
    console(client).put("/api/admin/pricing", json={"inr_per_usd": 88})
    shown = card(client)["catalog"]
    pictures = [m for m in shown if m["kind"] == "image"]
    assert len(pictures) == 68 and sum(m["offered"] for m in pictures) == len(OFFERED)
    asked = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "everyone", "what": "image"})
    assert asked.status_code == 409 and "all {} OpenRouter picture models".format(len(OFFERED)) in asked.json()["detail"]
    credits = client.app.state.credits
    done = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "everyone", "what": "image", "confirm": True})
    assert done.status_code == 200
    credits.pricing_changed()
    assert all(credits.enabled(wid(m), {"role": "user"}) for m in OFFERED)
    both = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "everyone", "what": "both"})
    assert both.status_code == 400 and "no price of its own" in both.json()["detail"]   # the video rows are not here
    back = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "admins", "what": "image"})
    assert back.status_code == 200
    credits.pricing_changed()
    assert not any(credits.enabled(wid(m), {"role": "user"}) for m in OFFERED)


def test_offer_all_pictures_is_refused_while_one_is_below_cost(client, quick, fresh):
    with_pictures(client, PictureOpenRouter())
    # Task 9: these prices were set at ₹88 a dollar, the value stored on the live studio until it is changed (the code's
    # default is now 100): checked at it
    console(client).put("/api/admin/pricing", json={"inr_per_usd": 88})
    db = client.app.state.db
    db.run("UPDATE workflow_pricing SET factors = ? WHERE workflow = ?",
           (json.dumps({"image_prices": dict(M34.PRICES[NANO], prices={"1K|": 25, "2K|": 58, "4K|": 130})}), NANO))   # its cost is 29.6
    client.app.state.credits.pricing_changed()
    refused = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "everyone", "what": "image", "confirm": True})
    assert refused.status_code == 400 and "Nano Banana 3: 2.5 credits at 1K is below its cost of 2.96 credits × 1.3" in refused.json()["detail"]


# ---------------------------------------------------------------- the agent

def test_names_unlock_the_longest_name_only():
    models = [{"id": wid(m), "title": images.IMAGES[m]["name"]} for m in OFFERED]
    named = agent.named_models
    assert named("Make it with Nano Banana 2 Lite", models) == {wid("nano_banana_2_lite")}
    assert named("nano banana 2 please", models) == {wid("nano_banana_2")}
    assert named("Nano Banana 2.1", models) == {wid("nano_banana_2_1")}
    assert named("FLUX 3 Image Klein Cloud", models) == {wid("flux_3_image_klein")}
    assert named("FLUX 3 Image for the poster", models) == {wid("flux_3_image")}
    assert named("Seedream 5.0 Pro", models) == {wid("seedream_5_0_pro")}


def test_the_agent_gets_makers_and_families_and_looks_one_up():
    held = [{"title": images.IMAGES[m]["name"], "id": wid(m), "price": "credits a picture: 39 at 1K"} for m in OFFERED]
    said = agent.paid_part(held)
    recraft = sum(1 for m in OFFERED if m.startswith("recraft"))
    assert "\n" not in said and len(said) < 1100 and "pictures: Google Nano Banana (6)" in said and "Recraft ({})".format(recraft) in said
    assert "Nano Banana 2 Lite" not in said
    assert agent.paid_info(held, "Nano Banana 3").startswith("Nano Banana 3 (image/@nano_banana_3) is a paid model")
    family = agent.paid_info(held, "Google Nano Banana")
    assert family.count("\n- ") == 6 and "image/@nano_banana_pro" in family


# ---------------------------------------------------------------- the migration

def test_the_migration_up_twice_down_and_every_other_image_model_keeps_its_price(database):
    database.run("INSERT INTO workflow_pricing (workflow, base_credits, enabled, admins_only) VALUES ('image/image_sdxl_simple', 12, 1, 0)")
    database.run("INSERT INTO workflow_pricing (workflow, base_credits, factors, enabled, admins_only) VALUES (?, 5, ?, 1, 0)",
                 (NANO, json.dumps({"image_prices": {"prices": {"1K|": 10, "2K|": 99}, "default": "1K|"}})))
    priced_all(database)
    priced_all(database)   # twice: nothing more
    rows = {r["workflow"]: r for r in database.all("SELECT * FROM workflow_pricing WHERE workflow LIKE 'image/@%'")}
    assert len(rows) == 57 and all(r["admins_only"] == 1 and r["enabled"] == 1 for r in rows.values())
    nano = rows[NANO]
    factors = nano["factors"] if isinstance(nano["factors"], dict) else json.loads(nano["factors"])
    assert factors["image_prices"]["prices"] == {"1K|": 39, "2K|": 99, "4K|": 130}   # raised where below, never lowered
    assert nano["base_credits"] == 39
    sdxl = database.one("SELECT * FROM workflow_pricing WHERE workflow = 'image/image_sdxl_simple'")
    assert sdxl["base_credits"] == 12 and sdxl["admins_only"] == 0   # not touched
    mark = json.loads(database.one("SELECT value FROM settings WHERE key = ?", (M34.MARK,))["value"])
    assert NANO not in mark and "image/@seedream_5_5" in mark and len(mark) == 56


def test_the_migration_up_and_down_keeps_a_raised_row(scratch):  # noqa: F811
    import psycopg
    from scene import schema
    schema.upgrade(scratch, "0033")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO workflow_pricing (workflow, base_credits, enabled, admins_only) VALUES (%s, 5, 1, 0)", (NANO,))
    schema.upgrade(scratch, "0034")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        rows = {w: (b, f) for w, b, f in conn.execute(
            "SELECT workflow, base_credits, factors FROM workflow_pricing WHERE workflow = ANY(%s)", (list(M34.PRICES),)).fetchall()}
        assert len(rows) == 57 and rows[NANO][0] == 39 and rows[NANO][1]["image_prices"] == M34.PRICES[NANO]
    schema.downgrade(scratch, "0033")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        left = [r[0] for r in conn.execute("SELECT workflow FROM workflow_pricing WHERE workflow = ANY(%s)", (list(M34.PRICES),)).fetchall()]
        assert left == [NANO]   # its own rows gone; the one it found stays raised
        assert conn.execute("SELECT count(*) FROM settings WHERE key = %s", (M34.MARK,)).fetchone()[0] == 0
    schema.upgrade(scratch)


def test_existing_image_prices_are_not_changed_by_the_tables(database):
    from scene.credits import Credits
    database.run("INSERT INTO workflow_pricing (workflow, base_credits, enabled, admins_only) VALUES ('image/image_sdxl_simple', 12, 1, 0)")
    credits = Credits(database, type("S", (), {"signup_credits": 500})())
    assert credits.image_table("image/image_sdxl_simple") is None
    assert credits.cost("image/image_sdxl_simple", None, {"quality": "final"}) == 12
    assert credits.cost("image/image_ideogram_4_6_text_to_image", None, {"quality": "draft"}) == 20   # 40 × 0.5, as before


# ---------------------------------------------------------------- vector models: a PNG for the library, the SVG a download

EVIL_SVG = (b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            b'width="40" height="20" onload="alert(1)"><script>alert(2)</script><rect width="40" height="20" fill="red" '
            b'style="fill:url(https://evil.example/x)"/><image xlink:href="file:///C:/Windows/win.ini" width="5" height="5"/>'
            b'<foreignObject><div xmlns="http://www.w3.org/1999/xhtml">hi</div></foreignObject>'
            b'<a href="javascript:alert(3)"><circle r="5" fill="url(#g)"/></a></svg>')


def test_an_svg_is_cleaned_of_everything_that_runs_or_reaches_out():
    cleaned = images.clean_svg(EVIL_SVG)
    for bad in ("script", "onload", "foreignObject", "javascript:", "evil.example", "win.ini"):
        assert bad not in cleaned
    assert "url(#g)" in cleaned and "<rect" in cleaned   # its own parts are kept
    with pytest.raises(ValueError):
        images.clean_svg(b'<!DOCTYPE svg [<!ENTITY a "aaaa">]><svg xmlns="http://www.w3.org/2000/svg">&a;</svg>')
    with pytest.raises(ValueError):
        images.clean_svg(b"<html><body>not a drawing</body></html>")


@pytest.mark.skipif(not images.SVG_READY, reason="resvg-py is not installed")
def test_a_vector_model_files_a_png_and_the_cleaned_svg_as_a_download(quick, fresh, tmp_path):
    fake = PictureOpenRouter()
    fake.pictures = [httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(EVIL_SVG).decode(), "media_type": "image/svg+xml"}],
                                               "usage": {"cost": 0.08}})]
    adapter = adapter_for(fake)
    started = asyncio.run(adapter.start(KEY, "recraft_v4_vector", {"prompt": "a logo"}, {}, "idem"))
    answer = asyncio.run(adapter.follow(KEY, started["id"]))
    assert [o["name"] for o in answer["outputs"]] == ["picture.png", "drawing.svg"]
    assert answer["outputs"][1]["type"] == "text"   # never filed as a picture
    png_target, svg_target = tmp_path / "p.png", tmp_path / "d.svg"
    asyncio.run(adapter.fetch_output(KEY, started["id"], 0, png_target, answer["outputs"]))
    asyncio.run(adapter.fetch_output(KEY, started["id"], 1, svg_target, answer["outputs"]))
    assert png_target.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    kept = svg_target.read_text(encoding="utf-8")
    assert "script" not in kept and "onload" not in kept and "<rect" in kept
    assert started["id"] not in openrouter._made and len(fake.picture_posts) == 1


@pytest.mark.skipif(not images.SVG_READY, reason="resvg-py is not installed")
def test_a_vector_job_puts_the_png_in_the_library_and_serves_the_svg_only_as_a_download(client, quick, fresh):
    fake = PictureOpenRouter()
    fake.pictures = [httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(EVIL_SVG).decode(), "media_type": "image/svg+xml"}],
                                               "usage": {"cost": 0.08}})]
    with_pictures(client, fake)
    settings, _ = job(client, "recraft_v4_vector", prompt="a fox logo")
    row = ended(client, post(client, settings).json()["id"])
    assert row["status"] == "done", row["error"]
    made = client.app.state.db.all("SELECT id, kind, filename FROM generations WHERE job_id = ? ORDER BY id", (row["id"],))
    assert [m["kind"] for m in made] == ["image", "text"] and made[0]["filename"].endswith(".png")
    served = client.get("/api/library/{}/file".format(made[1]["id"]))
    assert served.status_code == 200 and served.headers["content-type"] == "application/octet-stream"
    assert served.headers["content-disposition"].startswith("attachment")
    assert served.headers["content-security-policy"] == "default-src 'none'; sandbox"
    picture = client.get("/api/library/{}/file".format(made[0]["id"]))
    assert picture.headers["content-type"] == "image/png" and "attachment" not in picture.headers.get("content-disposition", "")


def test_only_users_files_are_forced_to_download_never_the_apps_own_icons():
    from scene.main import svg_download
    svg = {"Content-Type": "image/svg+xml"}
    assert svg_download("/api/library/3/file", svg) and svg_download("/s/abc123/file", svg)
    assert not svg_download("/_app/icons/logo.svg", svg) and not svg_download("/api/library/3/file", {"Content-Type": "image/png"})
