"""Every OpenRouter video model of 24 Dec 2026 (providers/openrouter.py MODELS, migration 0032): each one offered with its
own lengths, resolutions, shapes, frames and sound; the body it sends; its price at each resolution, never below cost;
the lengths and sizes it does not make refused before credits are taken; the estimate, the charge and the length sent
agreeing for the fixed-length models and for the talking videos billed by their voice track; the four traps (old price
rows, stand-ins, naming a model in chat, the agent's message); the console's Offer all to everyone; the migration.

The fake OpenRouter lists exactly what OpenRouter listed that day (openrouter_video_models_2026-12-24.json, read from the
free GET /videos/models). No test makes a paid call."""

from orgs_help import set_credits  # Task 5: credits are an organization's
import asyncio
import importlib.util
import io
import json
import math
import wave
from pathlib import Path

import psycopg
import pytest

from scene import agent, jobs
from scene.providers import openrouter, registry
from scene.providers import workflows as provider_workflows
from scene.providers.base import RequestProblem
from scene.providers.openrouter import OpenRouter
from scene.comfy import workflows
from test_api import console, register
from test_openrouter import KEY, FakeOpenRouter, adapter_for, balance, card, ended, png, post, quick  # noqa: F401 (quick: a fixture)
from test_schema import scratch  # noqa: F401 (a fixture)

HERE = Path(__file__).resolve().parent
LISTED = json.loads((HERE / "openrouter_video_models_2026-12-24.json").read_text(encoding="utf-8"))["data"]
CR_PER_USD = 880   # ₹88 a dollar, ₹100 per 1,000 credits
OFFERED = [m for m in openrouter.offered_ids()]
CLIPS = [m for m in OFFERED if not openrouter.MODELS[m].get("needs")]
AVATARS = [m for m in OFFERED if openrouter.MODELS[m].get("needs")]
KEPT_OFF = [m for m in openrouter.MODELS if openrouter.MODELS[m].get("off")]


def migration(name):
    path = HERE.parent / "migrations" / "versions" / name
    spec = importlib.util.spec_from_file_location(name[:-3], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


M32 = migration("0032_openrouter_all_models.py")
M29 = migration("0029_openrouter.py")


def workflow_of(model_id):
    return provider_workflows.workflow_id(openrouter.MODELS[model_id].get("capability", "text_to_video"), model_id)


def price_row(model_id):
    """(credits a second at factor 1, {tier: factor}, least a job) of a model, from the migrations."""
    wid = workflow_of(model_id)
    if wid in M32.PRICES:
        return M32.PRICES[wid]
    per_second, f1080 = M29.PRICES[wid]
    return per_second, {"720": 1.0, "1080": f1080}, None


class FullOpenRouter(FakeOpenRouter):
    """The fake OpenRouter listing every model as it was listed on 24 Dec 2026."""

    def __init__(self):
        super().__init__()
        self.models = json.loads(json.dumps(LISTED))


def listed_models(fake=None):
    openrouter._listed.update(at=0.0, models=None)
    return {m["id"]: m for m in asyncio.run(adapter_for(fake or FullOpenRouter()).models(KEY))}


def priced_all(db):
    """Migrations 0029's and 0032's price rows on the test database."""
    for module in (M29, M32):
        said = []
        module.sql = said.append
        module.upgrade()
        for statement in said:
            if "workflow_pricing" in statement or "INTO settings" in statement:
                db.run(statement)


def with_all(client, fake, credits=10_000_000):
    """The admin signed in, every model's price row, and a key on the OpenRouter card that lists them all."""
    register(client)
    set_credits(client.app.state.db, credits)
    priced_all(client.app.state.db)
    client.app.state.credits.pricing_changed()
    provider = card(client)
    client.app.state.router.adapters[provider["id"]] = adapter_for(fake)
    said = console(client).post("/api/admin/providers/keys", json={"provider_id": provider["id"], "secret": KEY, "label": "Studio"}).json()
    assert said["saved"] and said["check"]["ok"], said
    return provider["id"]


def schema_of(client, wid):
    rows = [r for r in registry.models(client.app.state.db) if r["model_id"] == provider_workflows.model_id_of(wid)]
    wf = provider_workflows.build(rows[0])
    return wf, workflows.describe(wf)


def settings(schema, wid, seconds=None, **options):
    roles = {c["role"]: c["id"] for c in schema["controls"] if c["role"]}
    values = {roles["prompt"]: "A lighthouse at dawn, waves below."}
    if seconds is not None:
        values[roles["duration"]] = seconds
    return {"workflow": wid, "values": values, "options": options}


def voice(seconds, rate=16000):
    """A WAV voice track of that many seconds (silence)."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * int(rate * seconds))
    return out.getvalue()


# ---------------------------------------------------------------- the allow-list

def test_the_allow_list_has_all_37_and_matches_the_listing():
    assert len(openrouter.MODELS) == 37 and {e["id"] for e in openrouter.MODELS.values()} == {m["id"] for m in LISTED}
    assert len(OFFERED) == 36 and set(KEPT_OFF) == {"flux_video_upscale"}   # the others' videos and voices go by link
    assert all("/" not in m and "." not in m for m in openrouter.MODELS)   # workflows.model_id_of splits at the last "/"
    by_id = {m["id"]: m for m in LISTED}
    for model_id in OFFERED:   # our table's price is OpenRouter's listed price at each resolution
        entry = openrouter.MODELS[model_id]
        skus = by_id[entry["id"]]["pricing_skus"]
        for resolution, ours in entry["usd"].items():
            assert openrouter.listed_price(entry, resolution, skus) == pytest.approx(ours), (model_id, resolution)
    assert OpenRouter.price_changes({m["id"]: m for m in LISTED}) == []


def test_every_model_listed_is_offered_with_its_own_limits(quick):
    found = listed_models()
    assert set(found) == set(OFFERED)
    for model_id, model in found.items():
        entry, limits, props = openrouter.MODELS[model_id], model["limits"], model["input_schema"]["properties"]
        assert limits["paid"] and limits["no_chain"] and model["can_cancel"] is False
        # a talking video's one picture; Seedance its own count (30 for 2.6 and 2.5, 9 for 2.0); the others none
        assert limits["max_reference_images"] == (1 if "image" in entry.get("needs", ()) else entry.get("refs", 0))
        assert (props.get("reference_images") or {}).get("maxItems") == (entry.get("refs") or None)
        assert ("refs" in entry) == model_id.startswith("seedance_")
        if entry.get("needs"):
            continue
        assert set(limits["aspect_ratios"]) <= set(openrouter.SHAPES) and limits["aspect_ratios"] == list(entry["shapes"])
        assert not set(limits["resolutions"]) & {"360p", "4K"}
        lengths = limits["seconds"].get("allowed") or list(range(limits["seconds"]["min"], limits["seconds"]["max"] + 1))
        assert lengths == list(entry["lengths"]) and props["duration"]["default"] in lengths
    assert found["happywan"]["limits"]["seconds"] == {"min": 2, "max": 45}
    for grok in ("grok_imagine_1_5", "grok_imagine_1_5_lite", "grok_imagine"):
        assert found[grok]["limits"]["seconds"]["min"] == 4   # never 1: a short clip with a picture sells below cost
    for model_id, allowed in (("veo_3_1", [4, 6, 8]), ("veo_3_1_fast", [4, 6, 8]), ("veo_3_1_lite", [4, 6, 8]),
                              ("mischief_2", [5, 10, 15]), ("mischief_1", [3, 5]), ("hailuo_2_3", [6, 10])):
        assert found[model_id]["limits"]["seconds"]["allowed"] == allowed
    h3 = found["minimax_h3_2k"]
    assert "resolution" not in h3["input_schema"]["properties"] and h3["limits"]["resolutions"] == ["2K"]
    assert found["minimax_h3_max"]["limits"]["resolutions"] == ["480p", "768p"]
    assert found["heygen_video"]["limits"]["resolutions"] == ["480p", "768p", "1080p"]
    assert found["muse_video_2"]["limits"]["frames"] == [] and found["heygen_video"]["limits"]["frames"] == []
    assert found["mischief_1"]["input_schema"]["required"] == ["prompt", "first_frame"]
    for silent in ("runway_gen_4_5", "hailuo_2_3", "minimax_h3_max", "mischief_1"):
        assert "sound" not in found[silent]["input_schema"]["properties"] and found[silent]["limits"]["sound"] == "none"
    for always in ("veo_3_1", "gemini_omni_1_2_flash"):
        assert found[always]["limits"]["sound"] == "yes"
    assert "sound" in found["veo_3_1"]["input_schema"]["properties"]          # Veo takes generate_audio
    assert "sound" not in found["gemini_omni_1_2_flash"]["input_schema"]["properties"]   # listed with no switch


@pytest.mark.parametrize("model_id", OFFERED)
def test_a_model_no_longer_listed_is_not_offered(quick, model_id):
    fake = FullOpenRouter()
    fake.models = [m for m in fake.models if m["id"] != openrouter.MODELS[model_id]["id"]]
    found = listed_models(fake)
    assert model_id not in found and len(found) == len(OFFERED) - 1


def test_the_models_kept_off_are_never_offered_and_say_why(quick):
    found = listed_models()
    assert not set(KEPT_OFF) & set(found)
    shown = {m["id"]: m for m in openrouter.catalog({m["id"] for m in LISTED}, set(found))}
    for model_id in KEPT_OFF:
        assert not shown[model_id]["offered"] and "1080p its price is set for" in shown[model_id]["why"]
        with pytest.raises(RequestProblem):
            OpenRouter().body(model_id, {"prompt": "x"})
    assert shown["veo_3_1"]["offered"] and shown["veo_3_1"]["why"] == ""
    assert "does not list it" in openrouter.catalog(set(), set())[0]["why"]


# ---------------------------------------------------------------- the body sent

def frames_given(entry):
    return {f: "data:image/png;base64,AA" for f in entry["frames"]}


@pytest.mark.parametrize("model_id", CLIPS)
def test_the_body_of_every_model_at_every_resolution(model_id):
    adapter, entry = OpenRouter(), openrouter.MODELS[model_id]
    shortest = min(entry["lengths"])
    for resolution in entry["resolutions"]:
        given = dict({"prompt": "A fox.", "duration": shortest, "resolution": resolution, "aspect_ratio": entry["shapes"][-1],
                      "sound": False}, **frames_given(entry))
        body = adapter.body(model_id, given)
        assert body["model"] == entry["id"] and body["duration"] == shortest and body["aspect_ratio"] == entry["shapes"][-1]
        assert body["resolution"] == resolution and "input_references" not in body
        assert [f["frame_type"] for f in body.get("frame_images", [])] == list(entry["frames"])
        if entry["sound"] == "switch":
            assert body["generate_audio"] is False
        else:
            assert "generate_audio" not in body   # no switch: never sent
        assert set(body) <= {"model", "prompt", "duration", "resolution", "aspect_ratio", "generate_audio", "frame_images"}


@pytest.mark.parametrize("model_id", CLIPS)
def test_lengths_sizes_and_shapes_not_listed_are_refused(model_id):
    adapter, entry = OpenRouter(), openrouter.MODELS[model_id]
    base = dict({"prompt": "A fox.", "duration": min(entry["lengths"])}, **({"first_frame": "data:a"} if entry.get("first_frame_required") else {}))
    missing = [n for n in range(1, 47) if n not in entry["lengths"]]
    for wrong in missing + [-1, 4.5, True]:
        with pytest.raises(RequestProblem):
            adapter.body(model_id, dict(base, duration=wrong))
    for resolution in ("360p", "4K", "2K", "1440p"):
        if resolution not in entry["resolutions"]:
            with pytest.raises(RequestProblem):
                adapter.body(model_id, dict(base, resolution=resolution))
    for shape in ("21:9", "9:21", "2:3"):
        with pytest.raises(RequestProblem):
            adapter.body(model_id, dict(base, aspect_ratio=shape))


def test_the_special_bodies():
    adapter = OpenRouter()
    assert adapter.body("minimax_h3_2k", {"prompt": "A fox.", "duration": 5})["resolution"] == "2K"   # no choice, sent as 2K
    with pytest.raises(RequestProblem, match="first frame"):
        adapter.body("mischief_1", {"prompt": "A fox.", "duration": 3})
    with pytest.raises(RequestProblem, match="can't take a first frame"):
        adapter.body("muse_video_2", {"prompt": "A fox.", "duration": 4, "first_frame": "data:a"})
    with pytest.raises(RequestProblem, match="4, 6 or 8 seconds"):
        adapter.body("veo_3_1", {"prompt": "A fox.", "duration": 5})
    assert "quality" not in adapter.body("flux_3_1_video", {"prompt": "A fox.", "duration": 5})   # priced "high", none sent


# ---------------------------------------------------------------- prices

@pytest.mark.parametrize("model_id", list(openrouter.MODELS))
def test_every_price_is_at_or_above_cost_at_every_resolution(model_id):
    per_second, factors, least = price_row(model_id)
    entry = openrouter.MODELS[model_id]
    for resolution in entry["usd"]:
        tier = openrouter.tier(resolution)
        price = per_second * (factors.get(tier, 1.0) if tier else 1.0)
        if tier:
            assert tier in factors, (model_id, resolution)   # every tier its own: the studio's factors never apply
        cost = openrouter.usd_per_second(model_id, resolution) * CR_PER_USD
        assert price >= cost * 1.25, (model_id, resolution, price, cost)   # about 30% over cost
        # the shortest clip, with every frame it takes (some models charge for each picture), at least the least a job
        lengths = entry.get("lengths") or (1,)
        frames = len(entry.get("frames") or ())
        job_price = max(math.ceil(round(price * min(lengths), 6)), least or 0)
        job_cost = openrouter.usd_cost(model_id, resolution, min(lengths), pictures=frames) * CR_PER_USD
        assert job_price >= job_cost, (model_id, resolution, job_price, job_cost)
    assert per_second == math.ceil(per_second / 5) * 5   # rounded up to 5 credits


def test_two_units_and_the_least_a_job_costs():
    assert openrouter.usd_per_second("seedance_2_5", "1080p") == pytest.approx(1920 * 1080 * 24 / 1024 * 0.0000117)
    assert openrouter.usd_per_second("seedance_2_5", "720p") == pytest.approx(1112 * 834 * 24 / 1024 * 0.0000107)
    assert openrouter.usd_per_second("flux_3_1_video", "720p") == pytest.approx(0.12)   # cents a second / 100
    assert openrouter.usd_per_second("mischief_1", "480p") == pytest.approx(0.005)
    assert openrouter.usd_cost("runway_aleph_2", "", 1) == pytest.approx(0.56)   # a 1 s edit costs us 56 cents
    assert openrouter.usd_cost("grok_imagine_1_5", "480p", 4, pictures=2) == pytest.approx(0.34)
    assert openrouter.usd_per_second("flux_video_upscale", "") == pytest.approx(1920 * 1080 / 1e6 * 0.035)


def test_a_changed_price_in_cents_is_an_alert():
    listed = {m["id"]: json.loads(json.dumps(m)) for m in LISTED}
    listed["black-forest-labs/flux-3-1-video"]["pricing_skus"]["cents_per_second_output_high_720p"] = "15"
    alerts = OpenRouter.price_changes(listed)
    assert alerts == ["OpenRouter's price for FLUX 3.1 Video at 720p is now $0.15 a second (our table: $0.12): check its "
                      "price in Pricing."]


def test_prices_charged_at_each_resolution(client, quick):
    with_all(client, FullOpenRouter())
    credits = client.app.state.credits
    assert credits.cost("video/@seedance_2_5", 10, {"resolution": "480p"}) == 1246   # 124.55 a second, rounded up
    assert credits.cost("video/@seedance_2_5", 10, {"resolution": "1080p"}) == 6519
    assert credits.cost("video/@minimax_h3_max", 10, {"resolution": "768p"}) == 950   # 768p: the 720 tier
    assert credits.cost("video/@hailuo_2_3", 10, {"resolution": "1080p"}) == 950      # its own 1080 factor of 1
    assert credits.cost("video/@minimax_h3_2k", 5, {}) == 750
    assert credits.cost("video/@runway_aleph_2", 1, {}) == 645   # the least a job costs
    for model_id in OFFERED:
        assert credits.enabled(workflow_of(model_id), {"role": "admin"}) and not credits.enabled(workflow_of(model_id), {"role": "user"})


def test_the_pricing_page_shows_each_models_own_resolutions_in_its_unit(client, quick):
    with_all(client, FullOpenRouter())
    # Task 9: these prices were set at ₹88 a dollar, the value stored on the live studio until it is changed, and are
    # checked here against cost itself (least markup 1): at the new least of 1.3, three of them warn until repriced
    console(client).put("/api/admin/pricing", json={"inr_per_usd": 88, "least_markup": 1})
    listed = {w["id"]: w for w in console(client).get("/api/admin/pricing").json()["workflows"]}
    heygen = listed["video/@heygen_video"]["paid"]
    assert [(r["resolution"], r["price"], r["unit"]) for r in heygen["rows"]] == [
        ("480p", 22.9, "second"), ("768p", 45, "second"), ("1080p", 86, "second"),
        ("each picture given", None, "image")]   # Task 9: OpenRouter's fee a picture given, beside our price of one (none yet)
    assert heygen["warnings"] == []
    assert [r["resolution"] for r in listed["video/@minimax_h3_2k"]["paid"]["rows"]] == ["2K", "each picture given"]   # Task 9: its fee a picture given
    assert listed["video/@seedance_2_5"]["paid"]["rows"][0]["unit"] == "video_token"
    assert all(not w["paid"]["warnings"] for w in listed.values() if w.get("paid"))


# ---------------------------------------------------------------- the estimate, the charge and the length sent agree

@pytest.mark.parametrize("model_id, seconds, wrong", [("veo_3_1", 6, 5), ("mischief_2", 10, 7), ("mischief_1", 5, 4),
                                                     ("hailuo_2_3", 10, 8)])
def test_a_fixed_length_is_estimated_charged_and_sent_the_same(client, quick, model_id, seconds, wrong):
    fake = FullOpenRouter()
    with_all(client, fake)
    wid = workflow_of(model_id)
    wf, schema = schema_of(client, wid)
    assert schema["seconds"]["allowed"] == list(openrouter.MODELS[model_id]["lengths"])
    entry = openrouter.MODELS[model_id]
    resolution = entry["resolutions"][-1]
    job = settings(schema, wid, seconds, resolution=resolution, aspect_ratio=entry["shapes"][0])
    files = {"ref:" + schema["slots"]["first_frame"]: ("start.png", png(), "image/png")} if entry.get("first_frame_required") else None
    estimate = client.post("/api/estimate", json=job).json()
    before = balance(client)
    said = post(client, job, files).json()
    row = ended(client, said["id"])
    per_second, factors, _ = price_row(model_id)
    expected = math.ceil(round(per_second * factors.get(openrouter.tier(resolution), 1.0) * seconds, 6))
    assert estimate["credits"] == said["credits"] == expected and balance(client) == before - expected
    assert row["status"] == "done" and fake.posts[-1]["duration"] == seconds
    # a length the model does not make is refused before any credits are taken, and nothing is sent
    posts = len(fake.posts)
    refused = post(client, dict(job, values=dict(job["values"], **{next(c["id"] for c in schema["controls"] if c["role"] == "duration"): wrong})), files)
    assert refused.status_code == 400 and "makes clips of" in refused.json()["detail"]
    assert balance(client) == before - expected and len(fake.posts) == posts


def test_mischief_1_without_a_first_frame_is_refused_before_credits(client, quick):
    fake = FullOpenRouter()
    with_all(client, fake)
    wf, schema = schema_of(client, "video/@mischief_1")
    before = balance(client)
    refused = post(client, settings(schema, "video/@mischief_1", 3, resolution="720p", aspect_ratio="16:9"))
    assert refused.status_code == 400 and balance(client) == before and fake.posts == []


def test_minimax_h3_2k_has_no_resolution_choice_and_is_sent_as_2k(client, quick):
    fake = FullOpenRouter()
    with_all(client, fake)
    wf, schema = schema_of(client, "video/@minimax_h3_2k")
    assert not any(o["id"] == "resolution" for o in schema["options"])
    said = post(client, settings(schema, "video/@minimax_h3_2k", 5, aspect_ratio="16:9")).json()
    assert said["credits"] == 750 and ended(client, said["id"])["status"] == "done"
    assert fake.posts[-1]["resolution"] == "2K" and fake.posts[-1]["duration"] == 5


# ---------------------------------------------------------------- talking videos, billed by the voice track

def avatar_job(client, model_id="heygen_avatar_6"):
    wid = workflow_of(model_id)
    wf, schema = schema_of(client, wid)
    slots = {r["kind"]: r["id"] for r in schema["refs"]}
    return wid, schema, slots, settings(schema, wid)


def test_a_talking_video_is_billed_by_its_voice_track_rounded_up(client, quick):
    fake = FullOpenRouter()
    with_all(client, fake)
    wid, schema, slots, job = avatar_job(client)
    assert schema["confirm"] and "right to use" in schema["confirm"][0]["message"]   # asked before the job
    assert not any(c["role"] == "duration" for c in schema["controls"])   # no length: the voice's
    before = balance(client)
    said = post(client, job, {"ref:" + slots["image"]: ("face.png", png(), "image/png"),
                              "ref:" + slots["audio"]: ("voice.wav", voice(2.3), "audio/wav")}).json()
    assert said.get("credits") == 3 * 115, said   # 2.3 s billed as 3
    row = ended(client, said["id"])
    assert row["status"] == "done" and balance(client) == before - 345
    body = fake.posts[-1]
    assert body["model"] == "heygen/heygen-avatar-6" and body["resolution"] == "1080p" and "duration" not in body
    assert [r["type"] for r in body["input_references"]] == ["image_url", "audio_url"]
    assert body["input_references"][1]["audio_url"]["url"].startswith("data:audio/wav;base64,")


def test_a_voice_track_too_long_or_unmeasurable_is_refused_before_credits(client, quick):
    fake = FullOpenRouter()
    with_all(client, fake)
    wid, schema, slots, job = avatar_job(client, "heygen_avatar_6_turbo")
    before = balance(client)
    face = ("face.png", png(), "image/png")
    long = post(client, job, {"ref:" + slots["image"]: face, "ref:" + slots["audio"]: ("voice.wav", voice(30.4), "audio/wav")})
    assert long.status_code == 400 and "up to 30 seconds" in long.json()["detail"]
    broken = post(client, job, {"ref:" + slots["image"]: face, "ref:" + slots["audio"]: ("voice.wav", b"not a sound", "audio/wav")})
    assert broken.status_code == 400   # refused as a file that is not a sound, or as one that can't be measured
    # a length the browser claims is never used: the server measures (none here)
    claimed = post(client, dict(job, source_seconds=1), {"ref:" + slots["image"]: face,
                                                         "ref:" + slots["audio"]: ("voice.wav", b"nope", "audio/wav")})
    assert claimed.status_code == 400
    assert balance(client) == before and fake.posts == []


# ---------------------------------------------------------------- the four traps

def test_an_old_cheap_price_row_is_raised_and_made_admins_only(database):
    database.run("INSERT INTO workflow_pricing (workflow, credits_per_second, factors, enabled, admins_only) "
                 "VALUES ('video/@seedance_2_5', 20, ?, 1, 0)", (json.dumps({"resolution": {"480": 0.3, "1080": 3.0}}),))
    database.run("INSERT INTO workflow_pricing (workflow, credits_per_second, enabled, admins_only) "
                 "VALUES ('video/@veo_3_1', 600, 1, 0)")
    priced_all(database)
    old = database.one("SELECT * FROM workflow_pricing WHERE workflow = 'video/@seedance_2_5'")
    factors = old["factors"] if isinstance(old["factors"], dict) else json.loads(old["factors"])
    assert old["credits_per_second"] == 265 and old["admins_only"] == 1
    assert factors["resolution"] == {"480": 0.47, "720": 1.0, "1080": 3.0}   # raised where below, kept where above
    higher = database.one("SELECT * FROM workflow_pricing WHERE workflow = 'video/@veo_3_1'")
    assert higher["credits_per_second"] == 600 and higher["admins_only"] == 1   # never lowered
    mark = json.loads(database.one("SELECT value FROM settings WHERE key = ?", (M32.MARK,))["value"])
    assert "video/@seedance_2_5" not in mark and "video/@veo_3_1" not in mark and "video/@happywan" in mark


def test_a_paid_job_never_moves_to_another_model_on_its_own(monkeypatch):
    assert not set(jobs.FILTER_STAND_IN) & set(openrouter.MODELS)
    assert not any(set(v) & set(openrouter.MODELS) for v in jobs.FILTER_STAND_IN.values())
    # even a stand-in named by hand is passed over when it is a paid model, or its workflow is paid
    monkeypatch.setattr(jobs, "FILTER_STAND_IN", {"free_a": ("veo_3_1", "free_paid_b")})

    async def load(wid):
        return {"profile": {"provider": {"limits": {"paid": True}}}}
    m = type("M", (), {})()
    m.catalog = type("C", (), {"load": staticmethod(load)})()
    assert asyncio.run(jobs.JobManager._stand_in(m, "free_a", "text_to_video")) is None


def test_naming_a_model_in_chat_unlocks_the_longest_name_only():
    models = [{"id": workflow_of(m), "title": openrouter.MODELS[m]["name"]} for m in OFFERED]
    named = agent.named_models
    assert named("Make it with Veo 3.1 Fast please", models) == {"video/@veo_3_1_fast"}
    assert named("use seedance 2.5 flash", models) == {"video/@seedance_2_5_flash"}
    assert named("Seedance 2.5 Flash for the intro, Seedance 2.5 for the end", models) == {
        "video/@seedance_2_5_flash", "video/@seedance_2_5"}
    assert named("try video/@seedance_2_5_flash", models) == {"video/@seedance_2_5_flash"}
    assert named("Veo 3.1", models) == {"video/@veo_3_1"}
    assert named("Grok Imagine Video 1.5 Lite", models) == {"video/@grok_imagine_1_5_lite"}
    assert named("Wan 3.0 Prime and HappyWan", models) == {"video/@wan_3_0_prime", "video/@happywan"}
    assert named("Veo 3.10 is not a model", models) == set()
    assert named("nothing named here", models) == set()


def test_the_agent_gets_one_short_line_of_names_and_a_price_when_it_asks():
    held = [{"title": openrouter.MODELS[m]["name"], "id": workflow_of(m), "price": "{} credits a second".format(price_row(m)[0])}
            for m in OFFERED]
    said = agent.paid_part(held)
    assert "\n" not in said and "credits" not in said.split("). ", 1)[1] and len(said) < 1100
    assert all(agent.paid_family(h["title"]) in said for h in held)   # makers and families, not every name
    assert agent.paid_info(held, "Veo 3.1") .startswith("Veo 3.1 (video/@veo_3_1) is a paid model, not one you plan with: 460")
    assert "460" in agent.paid_info(held, "video/@veo_3_1") and agent.paid_info(held, "video/@h3") is None


# ---------------------------------------------------------------- the console: Offer all to everyone

def test_offer_all_to_everyone_asks_first_then_opens_them_and_admins_only_goes_back(client, quick):
    with_all(client, FullOpenRouter())
    shown = card(client)
    videos = [m for m in shown["catalog"] if m["kind"] == "video"]
    assert len(videos) == 37 and sum(m["offered"] for m in videos) == 36
    assert all(m["audience"] == "admins" for m in videos if m["offered"])
    # Task 9: opening them needs prices at or above cost × 1.3 with the pictures each takes: reprice them first
    preview = console(client).get("/api/admin/pricing/reprice").json()
    workflows = [m["workflow"] for m in preview["models"] if m["kind"] == "video"]
    assert console(client).post("/api/admin/pricing/reprice", json={"workflows": workflows, "token": preview["token"],
                                                                    "confirm": True}).status_code == 200
    asked = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "everyone"})
    assert asked.status_code == 409 and "all 36 OpenRouter video models" in asked.json()["detail"]
    assert "paid from the studio's OpenRouter balance" in asked.json()["detail"]
    credits = client.app.state.credits
    assert not credits.enabled("video/@veo_3_1", {"role": "user"})   # nothing changed by asking
    done = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "everyone", "confirm": True})
    assert done.status_code == 200
    credits.pricing_changed()
    assert all(credits.enabled(workflow_of(m), {"role": "user"}) for m in OFFERED)
    assert not credits.enabled("upscaler/@flux_video_upscale", {"role": "user"})   # kept off: stays admins only
    back = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "admins"})
    assert back.status_code == 200
    credits.pricing_changed()
    assert not any(credits.enabled(workflow_of(m), {"role": "user"}) for m in OFFERED)


def test_offer_all_is_refused_while_a_price_is_missing_or_below_cost(client, quick):
    with_all(client, FullOpenRouter())
    # Task 9: these prices were set at ₹88 a dollar, the value stored on the live studio until it is changed
    console(client).put("/api/admin/pricing", json={"inr_per_usd": 88})
    db, credits = client.app.state.db, client.app.state.credits
    db.run("UPDATE workflow_pricing SET credits_per_second = 300 WHERE workflow = 'video/@veo_3_1'")   # cost is 352
    db.run("UPDATE workflow_pricing SET credits_per_second = NULL WHERE workflow = 'video/@wan_3_0'")
    credits.pricing_changed()
    refused = console(client).put("/api/admin/providers/openrouter/audience", json={"audience": "everyone", "confirm": True})
    said = refused.json()["detail"]
    assert refused.status_code == 400 and "Veo 3.1: 30 credits a second at 720p is below its cost of 35.2 × 1.3" in said   # Task 8: the words say credits (10 stored units each)
    assert "Wan 3.0: no price of its own" in said
    credits.pricing_changed()
    assert not any(credits.enabled(workflow_of(m), {"role": "user"}) for m in OFFERED)   # none opened


# ---------------------------------------------------------------- the migration

def test_the_migration_twice_changes_nothing_more(database):
    priced_all(database)
    first = database.all("SELECT * FROM workflow_pricing ORDER BY workflow")
    mark = database.one("SELECT value FROM settings WHERE key = ?", (M32.MARK,))["value"]
    priced_all(database)
    assert database.all("SELECT * FROM workflow_pricing ORDER BY workflow") == first
    assert database.one("SELECT value FROM settings WHERE key = ?", (M32.MARK,))["value"] == mark
    assert len([r for r in first if r["workflow"] in M32.PRICES]) == 35
    assert all(r["admins_only"] == 1 and r["enabled"] == 1 for r in first if r["workflow"] in M32.PRICES)


def test_the_migration_up_and_down_keeps_a_raised_row(scratch):  # noqa: F811
    from scene import schema
    schema.upgrade(scratch, "0031")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO workflow_pricing (workflow, credits_per_second, enabled, admins_only) "
                     "VALUES ('video/@seedance_2_0', 30, 1, 0)")
    schema.upgrade(scratch, "0032")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        rows = dict(conn.execute("SELECT workflow, credits_per_second FROM workflow_pricing WHERE admins_only = 1").fetchall())
        assert all(rows[w] == p for w, (p, _, _) in M32.PRICES.items()) and rows["video/@seedance_2_0"] == 175
        least = conn.execute("SELECT min_credits FROM workflow_pricing WHERE workflow = 'video/@runway_aleph_2'").fetchone()[0]
        assert least == 645
    schema.downgrade(scratch, "0031")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        left = [r[0] for r in conn.execute("SELECT workflow FROM workflow_pricing WHERE workflow = ANY(%s)",
                                           (list(M32.PRICES),)).fetchall()]
        assert left == ["video/@seedance_2_0"]   # its own rows gone; the raised one stays raised
        assert conn.execute("SELECT credits_per_second FROM workflow_pricing WHERE workflow = 'video/@seedance_2_0'").fetchone()[0] == 175
        assert conn.execute("SELECT count(*) FROM settings WHERE key = %s", (M32.MARK,)).fetchone()[0] == 0
    schema.upgrade(scratch)


def test_each_seedance_refuses_one_picture_over_its_limit_before_credits(quick):
    found = listed_models()
    for model_id, most in (("seedance_2_6", 30), ("seedance_2_6_flash", 30), ("seedance_2_5", 30),
                           ("seedance_2_5_flash", 30), ("seedance_2_0", 9), ("seedance_2_0_fast", 9), ("seedance_2_0_mini", 9)):
        model = found[model_id]
        wf = provider_workflows.build(dict(model, model_id=model_id))
        schema = workflows.describe(wf)
        assert wf["profile"]["refs"]["max"] == most and schema["prompt_chars"] == 10000
        slots = ["ref_{}".format(n) for n in range(1, most + 2)]
        schema = dict(schema, refs=schema["refs"] + [{"id": s, "kind": "image"} for s in slots])
        fits = {s: {"comfy_name": s + ".png"} for s in slots[:most]}
        assert provider_workflows.limits_problem(wf, schema, {"refs": fits}) == ""
        over = dict(fits, **{slots[-1]: {"comfy_name": "x.png"}})
        said = provider_workflows.limits_problem(wf, schema, {"refs": over})
        assert said == "{} takes at most {} reference pictures; this job gives {}.".format(model["name"], most, most + 1)
