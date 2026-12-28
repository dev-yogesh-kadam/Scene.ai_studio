"""Task 9: prices that cover their real cost (5-credit-prices.md, with 8-organization-credits-only.md section 5).

Every number here is a stored unit (10 units = 1 credit shown, Task 8). Paid providers are never called: the prices
come from the dollar tables in code (no OpenRouter key here, so no listed price), and Claude's tokens are counted, not
sent."""

import json
import math
import time
from pathlib import Path

import pytest

from orgs_help import my_org, org_balance, org_id
from scene import credits as credits_module, repricing
from scene.api import providers as providers_api
from scene.config import Settings
from scene.credits import Credits
from scene.db import as_everyone
from scene.providers import elevenlabs, openrouter, openrouter_images as images
from scene.providers import workflows as provider_workflows
from test_api import DURATION, JOB, PROMPT, after, console, register
from test_schema import scratch  # noqa: F401 (a fixture)

# 5-credit-prices.md, "Expected video prices": units a second at factor 1 (₹100 a dollar, markup 1.5), and factors
EXPECTED = {
    "Seedance 2.6": (385, {"720": 1, "1080": 2.43}),
    "Seedance 2.6 Flash": (155, {"720": 1, "1080": 1.98}),
    "Seedance 2.5": (350, {"480": 0.46, "720": 1, "1080": 2.44}),
    "Seedance 2.5 Flash": (230, {"480": 0.46, "720": 1}),
    "Seedance 2.0": (230, {"480": 0.44, "720": 1, "1080": 2.45}),
    "Seedance 2.0 Fast": (185, {"480": 0.44, "720": 1}),
    "Seedance 2.0 Mini": (115, {"480": 0.44, "720": 1}),
    "HappyWan Prime": (210, {"480": 0.49, "720": 1, "1080": 2}),
    "HappyWan": (150, {"480": 0.5, "720": 1, "1080": 2}),
    "Wan 3.0 Prime": (210, {"480": 0.49, "720": 1, "1080": 2}),
    "Wan 3.0": (150, {"480": 0.5, "720": 1, "1080": 2}),
    "HappyHorse 1.1": (150, {"720": 1, "1080": 1.28}),
    "HappyHorse 1.0": (150, {"720": 1, "1080": 1.7}),
    "Veo 3.1": (600, {"720": 1, "1080": 1}),
    "Veo 3.1 Fast": (150, {"720": 1, "1080": 1.2}),
    "Veo 3.1 Lite": (75, {"720": 1, "1080": 1.6}),
    "Gemini Omni 1.2 Flash": (105, {"720": 1, "1080": 1.49}),
    "Gemini Omni 1.1 Flash": (105, {"720": 1, "1080": 1.49}),
    "Grok Imagine Video 1.5": (210, {"480": 0.58, "720": 1, "1080": 1.79}),
    "Grok Imagine Video 1.5 Lite": (45, {"480": 0.67, "720": 1, "1080": 4.67}),
    "Grok Imagine Video": (105, {"480": 0.72, "720": 1}),
    "FLUX 3.1 Video": (180, {"720": 1, "1080": 1.84}),
    "FLUX 3 Video": (225, {"720": 1, "1080": 1.6}),
    "MiniMax H3 2K": (195, {}),
    "MiniMax H3 Max": (120, {"480": 0.63, "720": 1}),
    "Hailuo 2.3": (125, {"1080": 1}),
    "Muse Video 2": (120, {"720": 1}),
    "Runway Gen-4.5": (180, {"720": 1}),
    "HeyGen Video": (55, {"480": 0.55, "720": 1, "1080": 2.05}),
    "Mischief 2": (30, {"720": 1}),
    "Mischief 1": (15, {"480": 0.5, "720": 1}),
    "HeyGen Avatar 6": (150, {"1080": 1}),
    "HeyGen Avatar 6 Turbo": (75, {"1080": 1}),
    "HeyGen Avatar IV": (75, {"1080": 1}),
    "FLUX Video Edit": (45, {}),
    "Runway Aleph 2.0": (420, {}),
    "FLUX Video Upscale": (110, {}),
}
BY_NAME = {e["name"]: m for m, e in openrouter.MODELS.items()}
SEEDANCE_26 = "video/@seedance_2_6"
ALEPH = provider_workflows.workflow_id("video_to_video", "runway_aleph_2")
SPEECH, SOUND = "audio/@speech", "audio/@eleven_sound_effects"


def admin(client, dollar=100):
    """The admin signed in (with an organization) and the landed dollar set: the code's default is 100, set here so a
    test never leans on what the test database holds."""
    me = register(client)
    assert console(client).put("/api/admin/pricing", json={"inr_per_usd": dollar}).status_code == 200
    return me


def wid(model_id):
    return provider_workflows.workflow_id(openrouter.MODELS[model_id].get("capability", "text_to_video"), model_id)


# ---------------------------------------------------------------- the dollar and the markups

def test_the_defaults_and_the_console_settings(client):
    register(client)
    pricing = console(client).get("/api/admin/pricing").json()
    assert (credits_module.INR_PER_USD, credits_module.PAID_MARKUP, credits_module.AGENT_MARKUP, credits_module.LEAST_MARKUP) == (100, 1.5, 1.25, 1.3)
    assert (pricing["paid_markup"], pricing["agent_markup"], pricing["least_markup"], pricing["low_inr_per_usd"]) == (1.5, 1.25, 1.3, 98)
    desk = console(client)
    assert desk.put("/api/admin/pricing", json={"paid_markup": 1.6, "agent_markup": 1.2, "least_markup": 1.35}).status_code == 200
    pricing = desk.get("/api/admin/pricing").json()
    assert (pricing["paid_markup"], pricing["agent_markup"], pricing["least_markup"]) == (1.6, 1.2, 1.35)
    refused = desk.put("/api/admin/pricing", json={"paid_markup": 0.9})   # below 1 would sell below cost
    assert refused.status_code == 400 and "between 1 and 10" in refused.json()["detail"]
    for body in ({"least_markup": 1.7}, {"paid_markup": 1.3}, {"paid_markup": 1.4, "least_markup": 1.45}):   # least above paid
        refused = desk.put("/api/admin/pricing", json=body)
        assert refused.status_code == 400 and "can't be above the markup for paid models" in refused.json()["detail"], body
    assert desk.put("/api/admin/pricing", json={"paid_markup": 1.35, "least_markup": 1.35}).status_code == 200   # equal is allowed
    assert desk.get("/api/admin/pricing").json()["least_markup"] == 1.35
    desk.put("/api/admin/pricing", json={"paid_markup": 1.6})
    audit = [e["detail"] for e in desk.get("/api/admin/audit").json()["entries"] if e["action"] == "Changed pricing"]
    assert any("paid markup: 1.5 to 1.6" in a for a in audit)


def test_a_stored_dollar_is_never_changed(client):
    """Only a new installation starts at 100: a value already stored (the live ₹88) stays until an admin changes it."""
    register(client)
    with as_everyone():
        client.app.state.db.set_setting("inr_per_usd", 88)
    assert client.app.state.credits.inr_per_usd == 88
    assert console(client).get("/api/admin/pricing").json()["inr_per_usd"] == 88   # the page warns: below 98


# ---------------------------------------------------------------- reprice the paid models

def test_every_video_price_is_the_expected_table():
    assert set(EXPECTED) == {e["name"] for e in openrouter.MODELS.values()}
    for name, (per_second, factors) in EXPECTED.items():
        new = repricing.video_price(BY_NAME[name], 1000, 1.5)
        assert new["credits_per_second"] == per_second, name
        assert new["factors"] == {k: float(v) for k, v in factors.items()}, name
    assert repricing.video_price("runway_aleph_2", 1000, 1.5)["min_credits"] == 840
    assert repricing.video_price("grok_imagine_1_5", 1000, 1.5)["per_picture"] == 15   # $0.01 a picture given
    assert repricing.video_price("minimax_h3_2k", 1000, 1.5)["per_picture"] == 60
    # OpenRouter listing a higher price wins; a lower one never lowers ours
    assert repricing.video_price("happywan", 1000, 1.5, {"720p": 0.2})["credits_per_second"] == 300
    assert repricing.video_price("happywan", 1000, 1.5, {"720p": 0.05})["credits_per_second"] == 150


def test_rounding():
    assert repricing.up_to(381.47, 5) == 385 and repricing.up_to(385, 5) == 385 and repricing.up_to(2.4237, 0.01) == 2.43
    assert repricing.up_to(2.0, 0.01) == 2.0 and repricing.up_to(22.5, 1) == 23
    table, _ = repricing.picture_price("nano_banana_3", 1000, 1.5)
    assert table["prices"] == {"1K|": 51, "2K|": 76, "4K|": 171}   # $0.0336 × 1,500 = 50.4, up to 51
    assert repricing.eleven_price(elevenlabs.SPEECH, 1000, 1.5) == ("credits_per_1000_chars", 120)
    assert repricing.eleven_price(elevenlabs.SOUND, 1000, 1.5) == ("base_credits", 60)


def test_reprice_shows_a_preview_and_changes_only_what_was_ticked(client, monkeypatch):
    admin(client)
    desk, state = console(client), client.app.state
    # today's price, as migration 0029 set it on the live studio (admins only)
    state.db.run("INSERT INTO workflow_pricing (workflow, credits_per_second, factors, enabled, admins_only) VALUES (?, 290, ?, 1, 1) "
                 "ON CONFLICT (workflow) DO UPDATE SET credits_per_second = 290, factors = excluded.factors",
                 (SEEDANCE_26, json.dumps({"resolution": {"720": 1, "1080": 2.46}})))
    state.credits.pricing_changed()
    before = state.credits.pricing(SEEDANCE_26)

    async def known(workflow):   # OpenRouter's models are in the catalog once a key is added (none here: nothing is called)
        return True
    monkeypatch.setattr(state.catalog, "known", known)
    # a price an admin changed by hand starts unticked
    assert desk.put("/api/admin/pricing/workflow", json={"workflow": "video/@veo_3_1", "credits_per_second": 500}).status_code == 200
    preview = desk.get("/api/admin/pricing/reprice").json()
    assert state.credits.pricing(SEEDANCE_26) == before   # the preview changes nothing
    models = {m["workflow"]: m for m in preview["models"]}
    seed = models[SEEDANCE_26]
    assert seed["tick"] and not seed["by_hand"] and seed["changed"]
    assert [(r["what"], r["now"], r["new"]) for r in seed["rows"]] == [("720p", 290, 385), ("1080p", 713.4, 935.55)]
    assert seed["rows"][0]["cost"] == pytest.approx(254.31, abs=0.01) and seed["rows"][0]["margin_new"] == 51
    assert models["video/@veo_3_1"]["by_hand"] and not models["video/@veo_3_1"]["tick"]
    assert desk.post("/api/admin/pricing/reprice", json={"workflows": [SEEDANCE_26]}).status_code == 400   # not confirmed
    assert desk.post("/api/admin/pricing/reprice", json={"workflows": ["video/@nope"], "confirm": True}).status_code == 400
    ticked = [m["workflow"] for m in preview["models"] if m["tick"]]
    assert desk.post("/api/admin/pricing/reprice", json={"workflows": ticked, "confirm": True}).status_code == 400   # no preview
    done = desk.post("/api/admin/pricing/reprice", json={"workflows": ticked, "token": preview["token"], "confirm": True}).json()
    assert set(done["repriced"]) == set(ticked)
    credits = state.credits
    assert credits.cost(SEEDANCE_26, 10, {"resolution": "720p"}) == 3850
    assert credits.cost(SEEDANCE_26, 10, {"resolution": "1080p"}) == math.ceil(385 * 2.43 * 10)
    assert credits.cost(ALEPH, 1) == 840 and credits.cost(ALEPH, 4) == 1680   # its least a job; past it, by the second
    assert credits.pricing("video/@veo_3_1")["credits_per_second"] == 500       # unticked: kept
    assert credits.character_cost(SPEECH, 1000) == 120 and credits.cost(SOUND, 30) == 60
    # who it is offered to is kept
    assert credits.pricing(SEEDANCE_26)["admins_only"] == before["admins_only"]
    entries = [e for e in desk.get("/api/admin/audit").json()["entries"] if e["action"] == repricing.REPRICED]
    seen = next(e for e in entries if e["target"] == SEEDANCE_26)
    assert "29 cr/s" in seen["detail"] and "38.5 cr/s" in seen["detail"] and " to " in seen["detail"]
    # repriced once, the preview says nothing more is to change and ticks nothing
    again = desk.get("/api/admin/pricing/reprice").json()
    assert not any(m["tick"] for m in again["models"] if m["workflow"] in ticked)


def test_a_picture_given_to_a_paid_video_model_is_priced(client):
    admin(client)
    desk = console(client)
    grok = wid("grok_imagine_1_5")
    token = desk.get("/api/admin/pricing/reprice").json()["token"]
    assert desk.post("/api/admin/pricing/reprice", json={"workflows": [grok], "token": token, "confirm": True}).status_code == 200
    credits = client.app.state.credits
    plain = credits.cost(grok, 4, {"resolution": "720p"})
    assert plain == 840 and credits.cost(grok, 4, {"resolution": "720p", "pictures": 2}) == 870
    # a model with no price for pictures is priced as before, whatever is given
    assert credits.cost(SEEDANCE_26, 4, {"resolution": "720p", "pictures": 9}) == credits.cost(SEEDANCE_26, 4, {"resolution": "720p"})


def test_no_paid_model_is_priced_below_cost_times_the_least_markup_at_any_setting(client):
    """The property: repriced at the default markup, and at a markup of exactly the least, every paid model at every
    resolution, size, quality, length and number of pictures it allows is at or above its cost × 1.3."""
    for dollar, markup in ((100, 1.5), (100, 1.3), (93.5, 1.3), (120, 1.45)):
        _check_all(client, dollar, markup)
        client.cookies.clear()
        client.console.cookies.clear()


def _check_all(client, dollar, markup):
    with as_everyone():
        db = client.app.state.db
        db.set_setting("inr_per_usd", dollar)
        db.set_setting("paid_markup", markup)
    state = client.app.state
    credits = state.credits
    repricing.apply(state, [w for w, *_ in repricing.paid_models()])
    per_usd, least = credits.credits_per_usd, credits.least_markup
    for model_id, entry in openrouter.MODELS.items():
        workflow = wid(model_id)
        lengths = entry.get("lengths") or range(1, openrouter.LONGEST_SOURCE + 1)
        pictures = len(entry.get("frames") or ()) if entry.get("usd_per_image") else 0
        for resolution in entry["usd"]:
            for seconds in lengths:
                for given in range(pictures + 1):
                    chosen = {"resolution": resolution if openrouter.tier(resolution) else None, "pictures": given}
                    price = credits.cost(workflow, seconds, chosen)
                    cost = openrouter.usd_cost(model_id, resolution, seconds, None, given) * per_usd
                    assert price >= cost * least - 1e-9, (model_id, resolution, seconds, given, price, cost, dollar, markup)
    for model_id in images.priced_ids():
        entry = images.IMAGES[model_id]
        table = credits.image_table(provider_workflows.workflow_id("image", model_id))
        for key in entry["usd"]:
            resolution, _, quality = key.partition("|")
            for given in range(entry["refs"][1] + 1):
                for prompt in (0, 4000):
                    chosen = {"resolution": resolution, "quality": quality, "references": given, "prompt_bytes": prompt}
                    cost = images.usd_cost(model_id, resolution, quality, given, prompt) * per_usd
                    assert credits.table_price(table, chosen) >= cost * least - 1e-9, (model_id, key, given, prompt)
    for count in (1, 50, 999, 1000, 1001, 4999, 5000):
        assert credits.character_cost(SPEECH, count) >= count / 1000 * elevenlabs.USD_PER_1000_CHARACTERS * per_usd * least
    assert credits.cost(SOUND, 30) >= elevenlabs.USD_PER_SOUND * per_usd * least


def test_below_cost_times_the_least_markup_warns_and_blocks_offer_all(client, monkeypatch):
    admin(client)
    state = client.app.state
    repricing.apply(state, [wid(m) for m in openrouter.MODELS])
    monkeypatch.setattr(openrouter, "offered_ids", lambda: ["seedance_2_6", "grok_imagine_1_5"])
    assert providers_api.openrouter_problems(state) == []
    # Seedance 2.6 a second at 720p costs us 254.3 units: 300 is above cost, but below cost × 1.3 (330.6)
    state.db.run("UPDATE workflow_pricing SET credits_per_second = 300 WHERE workflow = ?", (SEEDANCE_26,))
    state.credits.pricing_changed()
    found = providers_api.openrouter_problems(state)
    assert len(found) == 1 and found[0].startswith("Seedance 2.6: 30 credits a second at 720p is below its cost of 25.43 × 1.3")
    # a picture given is part of it: Grok with no price for pictures, at its shortest clip with both frames
    state.db.run("UPDATE workflow_pricing SET credits_per_second = 385 WHERE workflow = ?", (SEEDANCE_26,))
    grok = wid("grok_imagine_1_5")
    factors = json.loads(state.credits.pricing(grok)["factors"])
    factors.pop("per_picture")
    factors["resolution"]["480"] = 0.5
    state.db.run("UPDATE workflow_pricing SET factors = ? WHERE workflow = ?", (json.dumps(factors), grok))
    state.credits.pricing_changed()
    found = providers_api.openrouter_problems(state)
    assert len(found) == 1 and "a 4 s clip at 480p with 2 pictures" in found[0]


def test_saving_a_models_factors_keeps_its_other_prices(client):
    """The console's model dialog saves resolution and quality factors: a picture table, a price a picture given and
    length factors stay."""
    admin(client)
    desk, state = console(client), client.app.state
    video = JOB["workflow"]   # the test studio's video model (the console knows it)
    own = {"per_picture": 15, "length": {"10": 1.5}, "image_prices": {"prices": {"|": 9}}, "models": {"m": {"720": 3.0}}}
    state.db.run("INSERT INTO workflow_pricing (workflow, factors) VALUES (?, ?) ON CONFLICT (workflow) DO UPDATE SET factors = excluded.factors",
                 (video, json.dumps(own)))
    state.credits.pricing_changed()
    assert desk.put("/api/admin/pricing/workflow/factors", json={"workflow": video, "resolution": {"480": 0.6}}).status_code == 200
    kept = json.loads(state.credits.pricing(video)["factors"])
    assert kept == dict(own, resolution={"480": 0.6}, quality={})


# ---------------------------------------------------------------- MiniMax H3 on our server

def test_h3_length_factors_and_suggested_prices(client):
    admin(client)
    desk, credits = console(client), client.app.state.credits
    H3 = repricing.H3
    # before: the video rate (20 a second), as today, with no length factors
    assert credits.cost(H3, 10, {"resolution": 720, "quality": "high", "duration": 10}) == 200
    stored = credits.pricing(H3)
    preview = desk.get("/api/admin/pricing/h3").json()
    assert credits.pricing(H3) == stored   # the preview changes nothing
    row = next(r for r in preview["rows"] if (r["resolution"], r["quality"], r["seconds"]) == ("720p", "high", 10))
    assert (row["now"], row["new"]) == (200, 600)
    assert desk.post("/api/admin/pricing/h3", json={}).status_code == 400
    done = desk.post("/api/admin/pricing/h3", json={"confirm": True}).json()
    price = lambda r, q, s: credits.cost(H3, s, {"resolution": r, "quality": q, "duration": s})  # noqa: E731
    assert (price(720, "high", 5), price(720, "high", 10), price(720, "high", 15)) == (200, 600, 1200)
    assert price(720, "medium", 5) == 120
    assert price(768, "high", 5) == 200                         # 768p is priced as 720p
    assert price(720, "high", 3) == 120                         # up to 5 s: factor 1
    assert price(720, "high", 6) == 360                         # over 5 s: the 10 s step's 1.5, on its whole length
    assert price(720, "high", 12) == 960 and price(720, "high", 20) == 1600   # past the last step: its factor
    assert price(480, "low", 5) == 24 and price(1080, "medium", 15) == 1440
    # every cell of the preview is what is charged after
    assert all(r["new"] == price(int(r["resolution"][:-1]), r["quality"], r["seconds"]) for r in done["rows"])
    audit = next(e for e in desk.get("/api/admin/audit").json()["entries"] if e["action"] == "Applied suggested H3 prices")
    assert audit["target"] == H3 and "4 cr/s" in audit["detail"]


def test_h3_starts_on_medium_quality():
    path = Path(__file__).resolve().parents[1] / "comfy_workflows" / "video" / "h3_all_in_one.studio.json"
    profile = json.loads(path.read_text(encoding="utf-8"))
    quality = next(o for o in profile["options"] if o["id"] == "quality")
    assert quality["default"] == "medium" and "high" in [c["id"] for c in quality["choices"]]


def test_length_steps():
    steps = credits_module.length_steps({"length": {"15": 2, "5": 1, "10": 1.5, "x": 3, "20": "no"}})
    assert steps == [(5.0, 1.0), (10.0, 1.5), (15.0, 2.0)]
    assert [credits_module.length_factor(steps, s) for s in (0, 5, 5.01, 10, 14, 15, 60)] == [1, 1, 1.5, 1.5, 2, 2, 2]
    assert credits_module.length_steps({}) == [] and credits_module.length_factor([], 99) == 1.0


def test_a_model_without_length_factors_is_priced_as_before_and_the_estimate_is_the_charge(client):
    """The organization pays exactly what the estimate said, with length factors and without."""
    register(client)
    quote = lambda seconds: client.post("/api/estimate", json={**JOB, "values": {PROMPT: "She waves.", DURATION: seconds}}).json()  # noqa: E731
    assert [quote(s)["credits"] for s in (5, 10)] == [100, 200]   # 20 a second, as before
    db, credits = client.app.state.db, client.app.state.credits
    db.run("INSERT INTO workflow_pricing (workflow, factors) VALUES (?, ?) ON CONFLICT (workflow) DO UPDATE SET factors = excluded.factors",
           (JOB["workflow"], json.dumps({"length": {"5": 1, "10": 1.5}})))
    credits.pricing_changed()
    said = quote(10)
    assert said["credits"] == 300 and said["payer"] == "Ada's team"
    before = org_balance(client)
    queued = client.post("/api/jobs", data={"settings": json.dumps({**JOB, "values": {PROMPT: "She waves.", DURATION: 10}})}).json()
    assert queued["credits"] == 300 and after(client, queued["id"])["status"] == "done"
    assert org_balance(client) == before - 300
    with as_everyone():
        paid = db.one("SELECT org_id FROM credit_events WHERE job_id = ? AND reason = 'generation'", (queued["id"],))
    assert paid["org_id"] == org_id(client, my_org(client)["ref"])


# ---------------------------------------------------------------- Claude's prices

# platform.claude.com/docs/en/about-claude/pricing, read 26 Dec 2026: (input, output, cache read, 1 h cache write)
PAGE = {"claude-opus-5-5": (4, 20, 0.20, 8), "claude-opus-5-6": (4, 20, 0.20, 8), "claude-sonnet-5-5": (2, 10, 0.10, 4),
        "claude-sonnet-5-6": (2, 10, 0.10, 4), "sonnet": (2, 10, 0.10, 4), "claude-sonnet-5": (2, 10, 0.20, 4),
        "haiku": (0.10, 0.50, 0.01, 0.20), "claude-haiku-4-5": (1, 5, 0.10, 2), "claude-opus-5": (5, 25, 0.50, 10),
        "claude-opus-4-8": (5, 25, 0.50, 10), "claude-opus-4-7": (5, 25, 0.50, 10), "claude-opus-4-6": (5, 25, 0.50, 10),
        "claude-fable-5-2": (8, 40, 0.20, 16), "claude-fable-5-1": (10, 50, 0.25, 20), "claude-fable-5": (10, 50, 1.00, 20),
        "opus": (4, 20, 0.20, 8)}


def test_every_claude_model_offered_has_the_page_price():
    offered = [m.strip() for m in Settings.claude_models.split(",") if m.strip()]   # the code's default list
    example = json.loads((Path(__file__).resolve().parents[2] / "config.example.json").read_text(encoding="utf-8"))
    offered += [m.strip() for m in example["claude_models"].split(",")]
    for name in offered:
        assert name in PAGE, name
        assert Credits.token_prices("claude/" + name) == PAGE[name], name
    for name, prices in PAGE.items():
        assert Credits.token_prices("claude/" + name) == prices, name


def test_haiku_over_100k_is_dearer_for_one_request_only():
    one = {"prompt": 150_000, "cached": 100_000, "written": 0, "answer": 1_000}
    low = (50_000 * 0.10 + 1_000 * 0.50 + 100_000 * 0.01) / 1e6
    high = (50_000 * 0.50 + 1_000 * 2.50 + 100_000 * 0.05) / 1e6
    assert Credits.token_usd("claude/haiku", one) == pytest.approx(low)                     # a turn's sum: the lower price
    assert Credits.token_usd("claude/haiku", one, one_request=True) == pytest.approx(high)  # one request over 100,000
    assert Credits.token_usd("claude/haiku", dict(one, prompt=100_000), one_request=True) == pytest.approx(
        (0 + 1_000 * 0.50 + 100_000 * 0.01) / 1e6)                                           # at 100,000: the lower
    assert Credits.token_prices("claude/claude-haiku-4-5", 500_000) == (1, 5, 0.10, 2)       # only Haiku 5.5
    assert Credits.token_usd("gemini/flash", one) is None


def test_the_agents_markup_multiplies_tokens_never_a_flat_price(client):
    register(client)
    credits = client.app.state.credits
    used = {"prompt": 100_000, "cached": 90_000, "written": 9_000, "answer": 2_000}   # $0.134 at Opus 5.5's prices
    assert credits.token_cost("claude/claude-opus-5-5", used, markup=False) == 134
    assert credits.token_cost("claude/claude-opus-5-5", used) == 168             # × 1.25
    console(client).put("/api/admin/pricing", json={"agent_markup": 2})
    assert credits.token_cost("claude/claude-opus-5-5", used) == 268
    console(client).put("/api/admin/pricing/llm", json={"model": "claude/claude-opus-5-5", "credits": 50})
    assert credits.message_cost("claude/claude-opus-5-5", used) == 50           # a flat price is not multiplied
    assert console(client).get("/api/admin/pricing/llm").json()["agent_markup"] == 2


# ---------------------------------------------------------------- Economics

def test_economics_counts_every_real_cost_and_old_credits_apart(client):
    me = admin(client)
    db, desk = client.app.state.db, console(client)
    org = org_id(client, my_org(client)["ref"])
    now = time.time()

    def add(job, workflow, status, cost, server, run, paid_usd=None, org_paid=True):
        provider = json.dumps({"paid": True, "cost_usd": paid_usd}) if paid_usd is not None else None
        db.run("INSERT INTO jobs (id, user_id, name, workflow, kind, settings, status, cost, seconds_requested, server, created, "
               "started, finished, org_id, provider) VALUES (?, ?, 'x', ?, 'video', '{}', ?, ?, 5, ?, ?, ?, ?, ?, ?)",
               (job, me["id"], workflow, status, cost, server, now - 10, now - run, now, org if org_paid else None, provider))
    add("a", SEEDANCE_26, "done", 1500, "OpenRouter", 120, paid_usd=1.27)     # value ₹150, cost $1.27 = ₹127
    add("b", SEEDANCE_26, "failed", 1500, "OpenRouter", 60, paid_usd=0.5)     # failed, still charged by OpenRouter
    add("c", "video/@cheap", "done", 100, "OpenRouter", 60, paid_usd=2.0)     # sold below cost
    add("d", "video/@h3_all_in_one", "done", 200, "Zoro", 3600)               # an hour on Zoro
    add("e", "video/@h3_all_in_one", "done", 300, "Zoro", 600, org_paid=False)   # paid with old welcome credits
    with as_everyone():
        zoro = db.one("SELECT id FROM servers WHERE name = 'Zoro'")
    report = desk.get("/api/admin/economics?days=7").json()
    rows = {r["id"]: r for r in report["workflows"]}
    seed = rows[SEEDANCE_26]
    assert seed["credits"] == 1500 and seed["revenue_inr"] == 150 and seed["provider_inr"] == pytest.approx(177)
    assert seed["electricity_inr"] == 0 and seed["hardware_inr"] == 0      # no GPU of ours ran it
    assert seed["profit_inr"] == pytest.approx(150 - 177) and seed["profit_inr"] < 0
    assert rows["video/@cheap"]["profit_inr"] == pytest.approx(10 - 200)
    h3 = rows["video/@h3_all_in_one"]
    assert h3["credits"] == 200 and h3["old_credits"] == 300 and h3["revenue_inr"] == 20
    if zoro is None or h3["hardware_inr"] is None:   # the servers' purchase price, life or hours are not set: "not set"
        assert h3["hardware_inr"] is None and h3["partial"]
    # the hardware's hour: (purchase − salvage) / (months × hours a month)
    with as_everyone():
        if zoro is None:
            db.run("INSERT INTO servers (name, renders, active, generation_power_w, purchase_price_inr, salvage_value_inr, life_months, "
                   "productive_hours, created) VALUES ('Zoro', 1, 1, 950, 400000, 40000, 36, 200, ?)", (now,))
        else:
            db.run("UPDATE servers SET purchase_price_inr = 400000, salvage_value_inr = 40000, life_months = 36, productive_hours = 200 "
                   "WHERE name = 'Zoro'")
    report = desk.get("/api/admin/economics?days=7").json()
    h3 = {r["id"]: r for r in report["workflows"]}["video/@h3_all_in_one"]
    assert h3["hardware_inr"] == pytest.approx(3600 / 3600 * 50 + 600 / 3600 * 50)   # ₹50 an hour, both runs on our GPU
    assert h3["profit_inr"] == pytest.approx(20 - h3["electricity_inr"] - h3["hardware_inr"])
    assert report["hardware"]["Zoro"] == 50 and "Zoro" not in report["no_hardware"]
    assert report["totals"]["old_credits"] == 300 and report["totals"]["provider_inr"] == pytest.approx(377)


def test_economics_shows_the_agents_tokens_and_old_spending_as_history(client):
    me = admin(client)
    db = client.app.state.db
    org = org_id(client, my_org(client)["ref"])
    with as_everyone():
        db.run("INSERT INTO credit_events (user_id, amount, reason, note, created, org_id, model, cost_usd) "
               "VALUES (?, -168, 'agent', '', ?, ?, 'claude/claude-opus-5-5', 0.134)", (me["id"], time.time(), org))
        db.run("INSERT INTO credit_events (user_id, amount, reason, note, created) VALUES (?, -40, 'generation', '', ?)",
               (me["id"], time.time()))   # spent from old personal credits
        db.run("INSERT INTO credit_events (user_id, amount, reason, note, created) VALUES (?, -500, 'old credits closed', '', ?)",
               (me["id"], time.time()))   # closing them is not use: left out
    report = console(client).get("/api/admin/economics?days=7").json()
    agent = next(r for r in report["workflows"] if r["id"] == "agent")
    assert agent["credits"] == 168 and agent["revenue_inr"] == pytest.approx(16.8) and agent["token_inr"] == pytest.approx(13.4)
    assert agent["profit_inr"] == pytest.approx(3.4)
    assert report["totals"]["old_credits_ever"] == 40 and report["totals"]["token_inr"] == pytest.approx(13.4)


def test_confirm_writes_what_the_preview_showed_or_asks_for_a_new_preview(client):
    admin(client)
    desk, credits = console(client), client.app.state.credits
    preview = desk.get("/api/admin/pricing/reprice").json()
    assert desk.get("/api/admin/pricing/reprice").json()["token"] == preview["token"]   # the same prices, the same token
    desk.put("/api/admin/pricing", json={"paid_markup": 1.6})   # the prices change after the preview
    refused = desk.post("/api/admin/pricing/reprice", json={"workflows": [SEEDANCE_26], "token": preview["token"], "confirm": True})
    assert refused.status_code == 409 and refused.json()["detail"] == repricing.CHANGED
    assert credits.pricing(SEEDANCE_26) is None or credits.pricing(SEEDANCE_26)["credits_per_second"] != 410   # nothing written
    again = desk.get("/api/admin/pricing/reprice").json()
    shown = next(m for m in again["models"] if m["workflow"] == SEEDANCE_26)["rows"][0]["new"]
    assert desk.post("/api/admin/pricing/reprice", json={"workflows": [SEEDANCE_26], "token": again["token"], "confirm": True}).status_code == 200
    assert credits.cost(SEEDANCE_26, 1, {"resolution": "720p"}) == shown == 410   # 254.31 × 1.6 = 406.9, up to 410


def test_the_h3_preview_is_what_is_charged_whatever_its_row_held(client):
    """A row with a base price, a least and multipliers of its own: the suggested prices reset them, and the preview's
    new price is credits.costs on the row as it will be."""
    admin(client)
    desk, state = console(client), client.app.state
    H3 = repricing.H3
    state.db.run("INSERT INTO workflow_pricing (workflow, credits_per_second, base_credits, min_credits, resolution_multiplier, "
                 "quality_multiplier, factors) VALUES (?, 25, 30, 500, 1.5, 2, ?)", (H3, json.dumps({"models": {"x": {"720": 9}}})))
    state.credits.pricing_changed()
    preview = desk.get("/api/admin/pricing/h3").json()
    desk.post("/api/admin/pricing/h3", json={"confirm": True})
    credits = state.credits
    for row in preview["rows"]:
        chosen = {"resolution": int(row["resolution"][:-1]), "quality": row["quality"], "duration": row["seconds"]}
        assert row["new"] == credits.cost(H3, row["seconds"], chosen), row
    stored = credits.pricing(H3)
    assert (stored["base_credits"], stored["min_credits"], stored["resolution_multiplier"], stored["quality_multiplier"]) == (None, None, 1, 1)
    assert json.loads(stored["factors"])["models"] == {"x": {"720": 9}}   # other factors kept
    assert credits.cost(H3, 10, {"resolution": 720, "quality": "high", "duration": 10}) == 600


# ---------------------------------------------------------------- work saved before H3's default changed

def h3_workflow():
    from test_comfyui_provider import built
    return built("h3_all_in_one")


def test_options_are_written_into_new_work_and_saved_work_keeps_what_it_was_priced_at():
    from scene.comfy import workflows
    schema = workflows.describe(h3_workflow())
    quality = next(o for o in schema["options"] if o["id"] == "quality")
    assert (quality["default"], quality["saved_default"]) == ("medium", "high")
    new = workflows.pin_options(schema, {"options": {"sound": "off"}}, fresh=True)
    assert new["options"]["quality"] == "medium" and new["options"]["sound"] == "off"
    assert set(new["options"]) == {o["id"] for o in schema["options"]}           # every option written in
    old = workflows.pin_options(schema, {"options": {"sound": "off"}})           # saved before the change: as it was priced
    assert old["options"]["quality"] == "high"
    asked = workflows.pin_options(schema, {"options": {"quality": "low"}})
    assert asked["options"]["quality"] == "low"                                  # a choice made is never changed
    assert workflows.pin_options(schema, dict(new))["options"] == new["options"]  # pinned once, the same ever after
    assert workflows.context(schema, {})["quality"] == "medium"                  # a new form starts on medium


def test_an_old_plan_is_priced_and_queued_at_high_and_a_new_one_at_medium(client, monkeypatch):
    import asyncio
    from scene import jobs as jobs_module
    from scene.comfy import workflows
    me = register(client)
    state = client.app.state
    real = state.catalog.load

    async def load(workflow_id):
        return h3_workflow() if workflow_id == repricing.H3 else await real(workflow_id)
    monkeypatch.setattr(state.catalog, "load", load)
    schema = workflows.describe(h3_workflow())
    duration = next(c["id"] for c in schema["controls"] if c["role"] == "duration")
    saved = {"workflow": repricing.H3, "values": {duration: 5}, "options": {}}   # a step saved before: no quality in it
    price = lambda quality: state.credits.cost(repricing.H3, 5, workflows.context(schema, dict(saved, options={"quality": quality})))  # noqa: E731
    assert price("high") != price("medium")
    user = {"id": me["id"], "role": "admin"}
    steps = [{"name": "Shot", "settings": json.loads(json.dumps(saved))}]
    assert asyncio.run(state.plans.price(user, steps, [{}])) == price("high")    # an old plan: as it was priced
    fresh = [{"name": "Shot", "settings": json.loads(json.dumps(saved))}]
    asyncio.run(state.plans._pin(fresh))                                         # a new plan: today's default, written in
    assert fresh[0]["settings"]["options"]["quality"] == "medium"
    assert asyncio.run(state.plans.price(user, fresh, [{}])) == price("medium")
    # a job: queued from a plan (QUEUEING) keeps the saved default; from a page, today's
    for queueing, expected in (((1, 0), "high"), (None, "medium")):
        token = jobs_module.QUEUEING.set(queueing)
        try:
            settings = json.loads(json.dumps(saved))
            workflows.pin_options(schema, settings, fresh=jobs_module.QUEUEING.get() is None)
        finally:
            jobs_module.QUEUEING.reset(token)
        assert settings["options"]["quality"] == expected


# ---------------------------------------------------------------- migration 0043: the dollar a studio used stays

def test_0043_stores_the_old_dollar_only_where_a_studio_ran_on_it(scratch):  # noqa: F811
    import psycopg
    from scene import schema

    def value():
        with psycopg.connect(scratch) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'inr_per_usd'").fetchone()
            return row[0] if row else None

    schema.upgrade(scratch, "0043")   # a new, empty installation: nothing stored, the code's 100
    assert value() is None
    schema.downgrade(scratch, "0042")
    with psycopg.connect(scratch, autocommit=True) as conn:   # a studio in use, that never saved the dollar
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        conn.execute("INSERT INTO users (email, name, password_hash, created, credits) VALUES ('a@x.test', 'A', 'x', now(), 0)")
    schema.upgrade(scratch, "0043")
    assert value() == "88"
    with psycopg.connect(scratch, autocommit=True) as conn:   # used as stored: 88 until the console's Rates save
        assert float(conn.execute("SELECT value FROM settings WHERE key = 'inr_per_usd'").fetchone()[0]) == 88
    schema.downgrade(scratch, "0042")
    assert value() is None   # the downgrade takes back only what it wrote
    with psycopg.connect(scratch, autocommit=True) as conn:   # a dollar already stored is never touched, up or down
        conn.execute("INSERT INTO settings (key, value) VALUES ('inr_per_usd', '95')")
    schema.upgrade(scratch, "0043")
    assert value() == "95"
    schema.downgrade(scratch, "0042")
    assert value() == "95"
    schema.upgrade(scratch, "0043")
    assert value() == "95"


def test_a_studio_with_the_old_dollar_stored_is_charged_at_it(client):
    register(client)
    with as_everyone():
        client.app.state.db.set_setting("inr_per_usd", "88")   # what 0043 stores on the live studio
    used = {"prompt": 100_000, "cached": 90_000, "written": 9_000, "answer": 2_000}
    assert client.app.state.credits.inr_per_usd == 88
    assert client.app.state.credits.token_cost("claude/claude-opus-5-5", used) == math.ceil(0.134 * 880 * 1.25)
