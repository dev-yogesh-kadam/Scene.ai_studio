"""ElevenLabs as a provider (providers/elevenlabs.py, migration 0031): voiceovers (Eleven v4, audio/@speech) and sound
effects (Eleven Sound Effects, audio/@eleven_sound_effects) for every Studio user, on a fake ElevenLabs that answers as
its API pages of 24 Dec 2026 say. No test makes a real call."""

from orgs_help import org_balance  # Task 5: credits are an organization's
from orgs_help import set_credits  # Task 5: credits are an organization's
import asyncio
import importlib.util
import json
import time
from pathlib import Path

import httpx
import psycopg
import pytest

from conftest import POSTGRES
from scene import agent, health, media, vault
from scene.jobs import JobManager
from scene.providers import base, elevenlabs, registry, router as router_module
from scene.providers import workflows as provider_workflows
from scene.providers.base import KeyProblem, ProviderProblem, RequestProblem
from scene.providers.elevenlabs import ElevenLabs
from scene.comfy import workflows
from test_api import ADMIN, console, register
from test_schema import scratch  # noqa: F401 (a fixture)
from test_sharing import BOB, CAT, as_

pytestmark = pytest.mark.no_models   # ElevenLabs alone offers "speech" here (the fake studio provider has one too)

KEY = "sk_0123456789abcdef0123456789abcdefTEST"
OTHER = "sk_fedcba9876543210fedcba9876543210NEW1"
SPEECH, SOUND = "audio/@speech", "audio/@eleven_sound_effects"
VOICES = [
    {"voice_id": "VoiceMeera01", "name": "Meera", "category": "premade", "preview_url": "https://storage.example/meera.mp3",
     "labels": {"gender": "female", "accent": "indian", "language": "hi"},
     "verified_languages": [{"language": "hi", "model_id": "eleven_v4"}, {"language": "en", "model_id": "eleven_v4"}]},
    {"voice_id": "VoiceArjun02", "name": "Arjun", "category": "premade", "preview_url": "https://storage.example/arjun.mp3",
     "labels": {"gender": "male", "language": "mr"}, "verified_languages": [{"language": "mr", "model_id": "eleven_v4"}]},
    {"voice_id": "VoiceKavya03", "name": "Kavya", "category": "premade", "preview_url": "https://storage.example/kavya.mp3",
     "labels": {"gender": "female", "language": "ta"}, "verified_languages": [{"language": "ta"}]},
    {"voice_id": "VoiceJames04", "name": "James", "category": "premade", "preview_url": "https://storage.example/james.mp3",
     "labels": {"gender": "male", "accent": "british", "language": "en"}},
]


@pytest.fixture(scope="module")
def mp3s(tmp_path_factory):
    """Real MP3s, 2 s (a voiceover) and 3 s (a sound effect): the library measures what lands in it."""
    folder = tmp_path_factory.mktemp("eleven_audio")
    made = {}
    for name, seconds in (("voice", 2), ("sound", 3)):
        target = folder / (name + ".mp3")
        asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=330:duration={}".format(seconds),
                                  target))
        made[name] = target.read_bytes()
    return made


class FakeElevenLabs:
    """ElevenLabs' API as its pages describe it. `script`: what the next POSTs do ("timeout" and "dropped" lose the
    answer after the audio was made, or an httpx.Response). `denied`: paths the key may not use (403
    insufficient_permissions). `keys`: the keys it knows."""

    def __init__(self, mp3s):
        self.mp3s = mp3s
        self.keys = {KEY}
        self.sub = {"tier": "scale_2024_08_10", "character_count": 200_000, "character_limit": 2_000_000,
                    "next_character_count_reset_unix": 1798761600, "status": "active"}
        self.models = [{"model_id": "eleven_v4", "name": "Eleven v4", "can_do_text_to_speech": True,
                        "model_rates": {"character_cost_multiplier": 1.0}, "maximum_text_length_per_request": 100000},
                       {"model_id": "eleven_v3", "name": "Eleven v3", "can_do_text_to_speech": True},
                       {"model_id": "eleven_multilingual_v2", "name": "Eleven Multilingual v2", "can_do_text_to_speech": True}]
        self.posts, self.script, self.denied, self.hosts, self.during = [], [], set(), set(), []
        self.on_post = None   # called with the request before it is answered (a test looks at the studio then)

    def __call__(self, request):
        self.hosts.add(request.url.host)
        if request.headers.get("xi-api-key") not in self.keys:
            return httpx.Response(401, json={"detail": {"type": "authentication_error", "code": "invalid_api_key",
                                                        "message": "Invalid API key."}})
        path = request.url.path
        if any(path.startswith(p) for p in self.denied):
            return httpx.Response(403, json={"detail": {"type": "authorization_error", "code": "insufficient_permissions",
                                                        "message": "The API key you used is missing the permission."}})
        if path == "/v1/user/subscription":
            return httpx.Response(200, json=self.sub)
        if path == "/v1/models":
            return httpx.Response(200, json=self.models)
        if path == "/v2/voices":
            q = (request.url.params.get("search") or "").lower()
            found = [v for v in VOICES if not q or q in json.dumps(v).lower()]
            return httpx.Response(200, json={"voices": found[:int(request.url.params.get("page_size") or 10)],
                                             "has_more": False, "next_page_token": None})
        if request.method == "POST" and (path.startswith("/v1/text-to-speech/") or path == "/v1/sound-generation"):
            body = json.loads(request.content)
            self.posts.append({"path": path, "body": body, "query": dict(request.url.params)})
            if self.on_post is not None:
                self.on_post(request)
            action = self.script.pop(0) if self.script else None
            if isinstance(action, httpx.Response):
                return action
            if action == "timeout":
                raise httpx.ReadTimeout("the answer was lost", request=request)
            if action == "dropped":
                raise httpx.RemoteProtocolError("peer closed the connection", request=request)
            if path == "/v1/sound-generation":
                cost = int(body["duration_seconds"] * 40)
                return httpx.Response(200, content=self.mp3s["sound"], headers={"character-cost": str(cost), "request-id": "req-snd"})
            return httpx.Response(200, content=self.mp3s["voice"],
                                  headers={"character-cost": str(len(body["text"])), "request-id": "req-tts"})
        return httpx.Response(404, json={"detail": {"code": "not_found", "message": "no such route"}})


def adapter_for(fake, tmp_path):
    return ElevenLabs(http=httpx.AsyncClient(transport=httpx.MockTransport(fake)), folder=tmp_path / "eleven")


def load_migration():
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0031_elevenlabs.py"
    spec = importlib.util.spec_from_file_location("migration_0031", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def priced(db):
    """The migration's price rows (each test starts on an empty database): its price statements, not its kind check."""
    migration, said = load_migration(), []
    migration.sql = said.append
    migration.upgrade()
    for statement in said:
        if "workflow_pricing (" in statement or "UPDATE workflow_pricing" in statement:
            db.run(statement)


def card(client):
    return next(p for p in console(client).get("/api/admin/providers").json()["providers"] if p["kind"] == "elevenlabs")


def with_eleven(client, fake, tmp_path, **key):
    """Ada (the admin) signed in, the fake ElevenLabs behind the migration's provider with its prices, a key added on its
    card. Returns (provider id, key id)."""
    register(client)
    priced(client.app.state.db)
    client.app.state.credits.pricing_changed()
    provider = card(client)
    client.app.state.router.adapters[provider["id"]] = adapter_for(fake, tmp_path)
    said = console(client).post("/api/admin/providers/keys", json=dict({"provider_id": provider["id"], "secret": KEY,
                                                                         "label": "Studio"}, **key)).json()
    assert said["saved"] and said["check"]["ok"], said
    return provider["id"], said["key_id"]


def form(client, workflow):
    rows = [r for r in registry.models(client.app.state.db) if r["model_id"] == provider_workflows.model_id_of(workflow)]
    wf = provider_workflows.build(rows[0])
    return wf, workflows.describe(wf)


def speech_settings(client, text, voice="VoiceMeera01", language="", project_id=None):
    _, schema = form(client, SPEECH)
    roles = {c["role"]: c["id"] for c in schema["controls"] if c["role"]}
    language_id = next(c["id"] for c in schema["controls"] if c["label"] == "Language")
    settings = {"workflow": SPEECH, "values": {roles["prompt"]: text, roles["voice"]: voice, language_id: language}, "options": {}}
    if project_id:
        settings["project_id"] = project_id
    return settings


def sound_settings(client, prompt="A heavy wooden door slams shut in a stone hall", seconds=3, loop=False):
    _, schema = form(client, SOUND)
    roles = {c["role"]: c["id"] for c in schema["controls"] if c["role"]}
    return {"workflow": SOUND, "values": {roles["prompt"]: prompt, roles["duration"]: seconds},
            "options": {"loop": "on" if loop else "off"}}


def post(client, settings):
    return client.post("/api/jobs", data={"settings": json.dumps(settings)})


def queued(client, settings):
    said = post(client, settings)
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


def note(row):
    value = row["provider"]
    return (json.loads(value) if value else {}) if isinstance(value, str) else (value or {})


def balance(client):
    return org_balance(client)


def estimate(client, settings):
    return client.post("/api/estimate", json=settings)


# ---------------------------------------------------------------- the kind, the card and its key

def test_the_kind_is_a_model_provider_with_a_key_and_a_fixed_address():
    assert base.KINDS["elevenlabs"] == "ElevenLabs" and "elevenlabs" in base.MODEL_KINDS and "elevenlabs" in base.ONE_ONLY
    assert "elevenlabs" not in base.SELF_HOSTED + list(base.NO_SECRET) + list(base.KEYLESS)
    assert ElevenLabs(base_url="http://elsewhere").base_url == "https://api.elevenlabs.io"
    assert isinstance(router_module.Router(None).adapter({"id": 1, "kind": "elevenlabs", "base_url": "http://x"}), ElevenLabs)
    assert not elevenlabs.safe("https://api.elevenlabs.io.evil.com/v1") and elevenlabs.safe("https://api.elevenlabs.io/v1/models")


def test_the_card_shows_with_no_key_then_a_key_shows_its_last_4_plan_and_eleven_credits(client, mp3s, tmp_path, capsys):
    register(client)
    provider = card(client)
    assert provider["keys"] == [] and provider["one_only"] and provider["models"] == 0
    kinds = [p["kind"] for p in console(client).get("/api/admin/providers").json()["providers"]]
    assert kinds.index("elevenlabs") == kinds.index("openrouter") + 1   # directly below OpenRouter
    fake = FakeElevenLabs(mp3s)
    client.app.state.router.adapters[provider["id"]] = adapter_for(fake, tmp_path)
    said = console(client).post("/api/admin/providers/keys", json={"provider_id": provider["id"], "secret": KEY,
                                                                   "label": "Studio", "max_concurrent": None}).json()
    assert said["saved"] and said["check"]["ok"] and said["check"]["models"] == 2 and said["check"]["credits"] is None
    assert said["check"]["eleven"]["plan"] == "Scale" and said["check"]["eleven"]["left"] == 1_800_000
    assert said["check"]["alerts"] == []   # Scale covers customer use, and 90% is left
    [k] = card(client)["keys"]
    assert k["last4"] == "TEST" and k["said_max_concurrent"] == 3 and k["eleven"]["resets"] == "01 Jan 2027"
    assert sorted(m["name"] for u in k["unlocks"] for m in u["models"]) == ["Eleven Sound Effects", "Eleven v4"]
    every = json.dumps(console(client).get("/api/admin/providers").json()) + capsys.readouterr().out
    every += json.dumps(client.app.state.db.all("SELECT * FROM audit_log"), default=str)
    every += json.dumps(client.get("/api/voices").json())
    assert KEY not in every and KEY[:-4] not in every
    assert fake.hosts == {"api.elevenlabs.io"}   # the key went nowhere else
    stored = client.app.state.db.one("SELECT secret FROM provider_keys WHERE id = ?", (k["id"],))["secret"]
    assert stored.startswith(vault.MARK) and "0123456789abcdef" not in stored   # sealed by vault.py
    # the general Add key never makes a second one; the card is switched off, never removed
    again = console(client).post("/api/admin/providers/keys", json={"kind": "elevenlabs", "secret": KEY}).json()
    assert [p["kind"] for p in again["providers"]].count("elevenlabs") == 1
    assert console(client).delete("/api/admin/providers/{}".format(provider["id"])).status_code == 400


def test_a_small_plan_gets_one_note_for_admins_that_blocks_nothing(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    for tier in ("free", "starter", "creator", "pro"):
        fake.sub["tier"] = tier
        assert asyncio.run(adapter_for(fake, tmp_path).whoami(KEY))["alerts"] == [elevenlabs.PLAN_NOTE], tier
    for tier in ("scale_2024_08_10", "growing_business", "enterprise"):
        fake.sub["tier"] = tier
        assert elevenlabs.PLAN_NOTE not in asyncio.run(adapter_for(fake, tmp_path).whoami(KEY))["alerts"], tier
    fake.sub["tier"] = "pro"
    with_eleven(client, fake, tmp_path)   # saved and working, with the note
    [k] = card(client)["keys"]
    assert k["status"] == "ok" and k["alerts"] == [elevenlabs.PLAN_NOTE]
    assert ended(client, queued(client, speech_settings(client, "Namaste.")))["status"] == "done"   # it blocks nothing


def test_a_missing_permission_is_named(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    fake.denied = {"/v1/user/subscription"}
    with pytest.raises(KeyProblem) as refused:
        asyncio.run(adapter_for(fake, tmp_path).whoami(KEY))
    assert "read the subscription (User: Read)" in str(refused.value) and refused.value.code == "insufficient_permissions"
    fake.denied = {"/v1/models"}
    with pytest.raises(KeyProblem) as models:
        asyncio.run(adapter_for(fake, tmp_path).whoami(KEY))
    assert "read the models (Models: Read)" in str(models.value)
    fake.denied = {"/v2/voices"}
    assert elevenlabs.NO_VOICE_LIST in asyncio.run(adapter_for(fake, tmp_path).whoami(KEY))["alerts"]
    register(client)
    provider = card(client)
    client.app.state.router.adapters[provider["id"]] = adapter_for(fake, tmp_path)
    fake.denied = {"/v1/user/subscription"}
    said = console(client).post("/api/admin/providers/keys", json={"provider_id": provider["id"], "secret": KEY}).json()
    assert said["saved"] is False and "User: Read" in said["check"]["error"]


def test_replacing_the_key_keeps_its_label_settings_prices_and_past_jobs(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    _, key_id = with_eleven(client, fake, tmp_path, max_concurrent=5, daily_cap=4000)
    done = ended(client, queued(client, speech_settings(client, "The first voiceover, before the key changed.")))
    assert done["status"] == "done" and done["provider_key"] == key_id, done["error"]
    console(client).put("/api/admin/pricing/workflow", json={"workflow": SPEECH, "credits_per_1000_chars": 120, "min_credits": 12})
    fake.keys = {OTHER}   # the old key is revoked at ElevenLabs; a new one is pasted in its place (Edit)
    said = console(client).put("/api/admin/providers/keys/{}".format(key_id), json={"secret": OTHER}).json()
    assert said["check"]["ok"]
    [k] = card(client)["keys"]
    assert (k["id"], k["label"], k["max_concurrent"], k["daily_cap"], k["last4"], k["status"]) == (key_id, "Studio", 5, 4000, "NEW1", "ok")
    row = client.app.state.db.one("SELECT credits_per_1000_chars, min_credits FROM workflow_pricing WHERE workflow = ?", (SPEECH,))
    assert (row["credits_per_1000_chars"], row["min_credits"]) == (120, 12)
    assert job_row(client, done["id"])["provider_key"] == key_id
    assert ended(client, queued(client, speech_settings(client, "After the change.")))["status"] == "done"
    assert OTHER not in json.dumps(console(client).get("/api/admin/providers").json())


# ---------------------------------------------------------------- the models and the voices

def test_eleven_v4_is_offered_and_eleven_v3_only_when_v4_is_not_listed(mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    found = {m["id"]: m for m in asyncio.run(adapter_for(fake, tmp_path).models(KEY))}
    assert set(found) == {"speech", "eleven_sound_effects"}
    assert found["speech"]["name"] == "Eleven v4" and found["speech"]["capability"] == "speech"
    assert found["speech"]["input_schema"]["properties"]["text"]["maxLength"] == 5000
    assert "style_instructions" not in found["speech"]["input_schema"]["properties"]
    assert found["eleven_sound_effects"]["limits"]["seconds"] == {"min": 0.5, "max": 30.0}
    fake.models = [m for m in fake.models if m["model_id"] != "eleven_v4"]
    adapter = adapter_for(fake, tmp_path)
    assert {m["id"]: m for m in asyncio.run(adapter.models(KEY))}["speech"]["name"] == "Eleven v3"
    assert elevenlabs.V3_ONLY in asyncio.run(adapter.whoami(KEY))["alerts"]
    asyncio.run(adapter.start(KEY, "speech", {"text": "Hello.", "voice_id": "VoiceJames04"}, {}, "job-1"))
    assert fake.posts[-1]["body"]["model_id"] == "eleven_v3" and fake.posts[-1]["query"]["output_format"] == "mp3_44100_128"
    fake.models = [m for m in fake.models if m["model_id"] != "eleven_v3"]
    assert [m["id"] for m in asyncio.run(adapter_for(fake, tmp_path).models(KEY))] == ["eleven_sound_effects"]


def test_the_voices_are_listed_searched_and_fit_the_language(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    every = client.get("/api/voices").json()["voices"]
    assert [v["id"] for v in every] == ["VoiceMeera01", "VoiceArjun02", "VoiceKavya03", "VoiceJames04"]
    meera = every[0]
    assert (meera["name"], meera["language"], meera["gender"], meera["engine"]) == ("Meera · indian", "hi", "female", "elevenlabs")
    assert meera["preview_url"] == "https://storage.example/meera.mp3"   # ElevenLabs' sample file: playing makes nothing
    assert [v["id"] for v in client.get("/api/voices?q=arjun").json()["voices"]] == ["VoiceArjun02"]
    assert [v["id"] for v in client.get("/api/voices?language=Tamil").json()["voices"]] == ["VoiceKavya03"]
    assert [v["id"] for v in client.get("/api/voices?language=hi-IN").json()["voices"]] == ["VoiceMeera01"]
    assert fake.posts == []   # no voice was generated to list or preview them


@pytest.mark.parametrize("said, sent", [("English", "en"), ("Hindi", "hi"), ("Marathi", "mr"), ("Tamil", "ta"),
                                        ("hi-IN", "hi"), ("auto", None), ("", None)])
def test_studios_language_is_sent_as_elevenlabs_two_letter_code(said, sent):
    _, _, body = ElevenLabs().request("speech", {"text": "Hi.", "voice_id": "VoiceMeera01",
                                                 "language_code": router_module.language_tag(said)})
    assert body.get("language_code") == sent


def test_a_voiceover_in_marathi_goes_with_its_code_and_the_chosen_voice(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    row = ended(client, queued(client, speech_settings(client, "नमस्कार, आज आपण पाहूया.", voice="VoiceArjun02", language="Marathi")))
    assert row["status"] == "done"
    [sent] = fake.posts
    assert sent["path"] == "/v1/text-to-speech/VoiceArjun02" and sent["body"]["language_code"] == "mr"
    assert sent["body"]["model_id"] == "eleven_v4" and "style_instructions" not in sent["body"]


def test_text_of_5000_characters_is_taken_and_5001_refused_before_credits(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    set_credits(client.app.state.db, 10000)
    at_most = estimate(client, speech_settings(client, "a" * 5000))
    assert at_most.status_code == 200 and at_most.json()["credits"] == 475 and at_most.json()["characters"] == 5000
    before = balance(client)
    refused = post(client, speech_settings(client, "a" * 5001))
    assert refused.status_code == 400 and "5,000" in refused.json()["detail"] and "5,001" in refused.json()["detail"]
    assert balance(client) == before and fake.posts == []
    assert client.app.state.db.one("SELECT COUNT(*) AS n FROM jobs")["n"] == 0
    with pytest.raises(RequestProblem, match="5,001"):
        ElevenLabs().request("speech", {"text": "a" * 5001, "voice_id": "VoiceMeera01"})


# ---------------------------------------------------------------- prices

def test_a_voiceover_is_priced_by_its_characters_and_a_sound_effect_by_the_job(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    # Task 9: these prices were set at ₹88 a dollar, the value stored on the live studio until it is changed (the code's
    # default is now 100): checked at it
    console(client).put("/api/admin/pricing", json={"inr_per_usd": 88})
    credits = client.app.state.credits
    assert [credits.character_cost(SPEECH, n) for n in (0, 50, 105, 106, 1000, 1001, 2000)] == [10, 10, 10, 11, 95, 96, 190]
    assert estimate(client, speech_settings(client, "x" * 1000)).json()["credits"] == 95
    assert estimate(client, speech_settings(client, "Hi.")).json()["credits"] == 10   # at least 10
    assert estimate(client, sound_settings(client, seconds=3)).json()["credits"] == 45
    assert estimate(client, sound_settings(client, seconds=30)).json()["credits"] == 45
    before = balance(client)
    row = ended(client, queued(client, speech_settings(client, "y" * 1001)))
    assert row["status"] == "done" and row["cost"] == 96 and balance(client) == before - 96
    pricing = console(client).get("/api/admin/pricing").json()
    speech = next(w for w in pricing["workflows"] if w["id"] == SPEECH)
    assert (speech["credits_per_1000_chars"], speech["min_credits"], speech["example"]) == (95, 10, 95)
    assert speech["eleven"]["cost"] == pytest.approx(70.4) and speech["eleven"]["warnings"] == []   # $0.08 at ₹88
    sound = next(w for w in pricing["workflows"] if w["id"] == SOUND)
    assert sound["eleven"]["price"] == 45 and sound["eleven"]["cost"] == pytest.approx(35.2)
    console(client).put("/api/admin/pricing/workflow", json={"workflow": SPEECH, "credits_per_1000_chars": 60})
    assert "Below cost" in next(w for w in console(client).get("/api/admin/pricing").json()["workflows"]
                                if w["id"] == SPEECH)["eleven"]["warnings"][0]


def test_the_migration_never_overwrites_a_price_row_that_exists(database):
    database.run("INSERT INTO workflow_pricing (workflow, base_credits, enabled, admins_only) VALUES (?, 30, 1, 0)", (SPEECH,))
    database.run("INSERT INTO workflow_pricing (workflow, base_credits, credits_per_second, enabled, admins_only) "
                 "VALUES (?, 60, 0, 0, 0)", (SOUND,))
    priced(database)
    priced(database)   # twice: nothing more
    speech = database.one("SELECT * FROM workflow_pricing WHERE workflow = ?", (SPEECH,))
    sound = database.one("SELECT * FROM workflow_pricing WHERE workflow = ?", (SOUND,))
    assert (speech["base_credits"], speech["credits_per_1000_chars"], speech["min_credits"]) == (30, 95, 10)   # only the new columns
    assert (sound["base_credits"], sound["enabled"]) == (60, 0)
    assert database.one("SELECT COUNT(*) AS n FROM workflow_pricing")["n"] == 2


def test_not_enough_eleven_credits_is_refused_before_any_studio_credit_is_taken(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    fake.sub.update(character_count=1_999_950)   # 50 ElevenLabs credits left
    with_eleven(client, fake, tmp_path)
    register(client, **BOB)
    as_(client, ADMIN)
    before = balance(client)
    admin = post(client, speech_settings(client, "z" * 120))
    assert admin.status_code == 400
    assert admin.json()["detail"] == ("Not enough ElevenLabs credits: this needs about 120, the plan has 50 left until it "
                                      "resets on 01 Jan 2027.")
    assert balance(client) == before
    as_(client, BOB)
    bob_before = balance(client)
    member = post(client, speech_settings(client, "z" * 120))
    assert member.status_code == 400 and member.json()["detail"] == "Voiceovers are unavailable right now. Try again later."
    sound = post(client, sound_settings(client, seconds=3))   # 120 ElevenLabs credits
    assert sound.status_code == 400 and sound.json()["detail"] == "Sound effects are unavailable right now. Try again later."
    assert balance(client) == bob_before and fake.posts == []
    assert client.app.state.db.one("SELECT COUNT(*) AS n FROM jobs")["n"] == 0
    assert ended(client, queued(client, speech_settings(client, "Short.")))["status"] == "done"   # 6 fit


def test_less_than_a_tenth_left_is_an_alert_for_admins(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    fake.sub.update(character_count=1_900_000)
    with_eleven(client, fake, tmp_path)
    [k] = card(client)["keys"]
    assert any("Less than 10%" in a and "100,000 of 2,000,000" in a for a in k["alerts"])
    [found] = health.eleven_problems(client.app.state.db)
    assert found["key"] == "elevenlabs" and "100,000 of 2,000,000 ElevenLabs credits left, until 01 Jan 2027" in found["text"]


# ---------------------------------------------------------------- running

def test_a_voiceover_and_a_sound_effect_land_in_the_library_with_their_length(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    _, key_id = with_eleven(client, fake, tmp_path)
    voice = ended(client, queued(client, speech_settings(client, "Every morning the city wakes before the sun.")))
    sound = ended(client, queued(client, sound_settings(client, seconds=3, loop=True)))
    assert voice["status"] == "done" and sound["status"] == "done", (voice["error"], sound["error"])
    assert fake.posts[1]["body"] == {"text": "A heavy wooden door slams shut in a stone hall", "model_id": "eleven_text_to_sound_v2",
                                     "duration_seconds": 3.0, "loop": True}
    items = {i["workflow"]: i for i in client.get("/api/library").json()["items"]}
    assert items[SPEECH]["kind"] == "audio" and items[SOUND]["kind"] == "audio"
    rows = {r["workflow"]: r for r in client.app.state.db.all("SELECT workflow, filename, context FROM generations")}
    assert json.loads(rows[SPEECH]["context"])["duration"] == pytest.approx(2.0, abs=0.15)
    assert json.loads(rows[SOUND]["context"])["duration"] == pytest.approx(3.0, abs=0.15)
    for item in items.values():   # each plays: the canvas loads it as audio/mpeg
        got = client.get("/api/library/{}/file".format(item["id"]))
        assert got.status_code == 200 and got.headers["content-type"].startswith("audio/") and len(got.content) > 1000
    said = note(voice)
    assert said["once"] and said["character_cost"] == len("Every morning the city wakes before the sun.")
    assert note(sound)["character_cost"] == 120
    left = registry._json(registry.key(client.app.state.db, key_id)["info"])["eleven"]["left"]
    assert left == 1_800_000 - said["character_cost"] - 120   # taken off at once, not at the next check
    assert list((tmp_path / "eleven").glob("*")) == []   # nothing left behind in the temporary folder


def test_a_timeout_or_a_dropped_answer_fails_once_and_is_never_sent_again(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    for lost in ("timeout", "dropped"):
        fake.posts.clear()
        fake.script = [lost]
        before = balance(client)
        row = ended(client, queued(client, speech_settings(client, "This answer is lost on the way back.")))
        assert row["status"] == "failed" and elevenlabs.MAY_HAVE_MADE in row["error"], row["error"]
        assert len(fake.posts) == 1, lost   # one request only
        assert balance(client) == before   # the user's credits come back: nothing reached them


def test_studio_restarting_during_the_call_fails_the_job_and_never_sends_it_again(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    marks = []

    def look(request):   # the job's note as the database has it while ElevenLabs makes the audio
        with psycopg.connect(POSTGRES, autocommit=True) as conn:
            conn.execute("SELECT set_config('app.user_id', 'all', false)")
            marks.extend(r[0] for r in conn.execute("SELECT provider FROM jobs WHERE status = 'running'"))
    fake.on_post = look
    assert ended(client, queued(client, speech_settings(client, "Marked before it is sent.")))["status"] == "done"
    [mark] = marks
    mark = json.loads(mark) if isinstance(mark, str) else mark
    assert mark["once"] and mark["sent"] and mark["kind"] == "elevenlabs"
    # a restart while it was being made: the job is running with that mark
    db = client.app.state.db
    job_id = queued(client, speech_settings(client, "Interrupted by a restart."))
    ended(client, job_id)
    db.run("UPDATE jobs SET status = 'running', finished = NULL, provider = ?, credits_reserved = cost, credits_consumed = 0 "
           "WHERE id = ?", (json.dumps(mark), job_id))
    sent, before = len(fake.posts), balance(client)
    jobs = client.app.state.jobs
    JobManager(db, jobs.catalog, jobs.credits, jobs.outputs, jobs.notify, jobs.tmp_dir)
    row = job_row(client, job_id)
    assert row["status"] == "failed" and row["error"] == elevenlabs.MAY_HAVE_MADE
    time.sleep(0.3)
    assert len(fake.posts) == sent   # never sent again
    assert job_row(client, job_id)["status"] == "failed"


def test_a_failed_write_never_asks_for_the_audio_again(client, mp3s, tmp_path, monkeypatch):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    real = Path.open

    def broken(self, *a, **k):
        if self.name.endswith(".part") and "eleven" in str(self):
            raise OSError("disk full")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "open", broken)
    row = ended(client, queued(client, speech_settings(client, "The disk is full.")))
    assert row["status"] == "failed" and "could not write the file" in row["error"] and "not asked again" in row["error"]
    assert len(fake.posts) == 1


@pytest.mark.parametrize("answer, kind, status, words", [
    (httpx.Response(401, json={"detail": {"code": "invalid_api_key", "message": "Invalid API key."}}), KeyProblem, "invalid", "invalid"),
    (httpx.Response(402, json={"detail": {"code": "insufficient_credits", "message": "Not enough credits."}}), KeyProblem,
     "no_credit", "no ElevenLabs credits left"),
    (httpx.Response(429, json={"detail": {"code": "concurrent_limit_exceeded", "message": "Too many at once."}},
                    headers={"retry-after": "7"}), KeyProblem, "rate_limited", "rate limited"),
    (httpx.Response(403, json={"detail": {"code": "insufficient_permissions", "message": "Missing permission."}}), KeyProblem,
     "", "make voiceovers (Text to Speech)"),
    (httpx.Response(403, json={"detail": {"code": "voice_access_denied", "message": "No access."}}), RequestProblem, None,
     "This voice isn't available on our plan. Pick another."),
    (httpx.Response(422, json={"detail": [{"loc": ["body", "text"], "msg": "field required", "type": "missing"}]}),
     RequestProblem, None, "text: field required"),
    (httpx.Response(500, json={"detail": {"code": "internal_error", "message": "boom"}}), ProviderProblem, None, "500"),
])
def test_every_error_is_read_as_its_kind(mp3s, tmp_path, answer, kind, status, words):
    fake = FakeElevenLabs(mp3s)
    fake.script = [answer]
    adapter = adapter_for(fake, tmp_path)
    asyncio.run(adapter.listed(KEY))
    with pytest.raises(kind) as raised:
        asyncio.run(adapter.start(KEY, "speech", {"text": "Hello.", "voice_id": "VoiceMeera01"}, {}, "job-x"))
    assert words in str(raised.value)
    if status is not None:
        assert raised.value.status == status
    if answer.status_code == 429:
        assert raised.value.retry_after == 7
    assert len(fake.posts) == 1 and list((tmp_path / "eleven").glob("*")) == []


def test_out_of_credit_through_the_queue_rests_the_key_and_sends_once(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    _, key_id = with_eleven(client, fake, tmp_path)
    fake.script = [httpx.Response(402, json={"detail": {"code": "insufficient_credits", "message": "Not enough credits."}})]
    row = ended(client, queued(client, speech_settings(client, "No credits at ElevenLabs.")))
    assert row["status"] == "failed" and "no ElevenLabs credits left" in row["error"] and len(fake.posts) == 1
    key = registry.key(client.app.state.db, key_id)
    assert key["status"] == "no_credit" and key["cooldown_until"] > time.time() + 3000


def test_a_content_refusal_is_not_tried_again_or_on_another_model(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    fake.script = [httpx.Response(400, json={"detail": {"code": "content_policy_violation",
                                                        "message": "This prompt was flagged by moderation."}})]
    row = ended(client, queued(client, sound_settings(client)))
    assert row["status"] == "failed" and "flagged" in row["error"] and len(fake.posts) == 1


# ---------------------------------------------------------------- every user

def test_a_member_an_admin_and_a_collaborator_list_price_run_and_plan_with_them(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    register(client, **BOB)
    register(client, **CAT)
    as_(client, ADMIN)
    film = client.post("/api/projects", json={"name": "Film"}).json()["id"]
    from orgs_help import my_org, org_balance, put_in_org
    put_in_org(client, my_org(client)["ref"], CAT)   # since 0039 a collaborator outside the organization is a guest (viewer)
    ada_org = my_org(client)["ref"]
    client.post("/api/projects/{}/members".format(film), json={"people": [{"email": CAT["email"], "role": "creator"}]})
    db, credits, catalog = client.app.state.db, client.app.state.credits, client.app.state.catalog

    async def look():
        return {i["id"] for i in await catalog.listing()}
    assert {SPEECH, SOUND} <= (client.portal.call(look) if getattr(client, "portal", None) else asyncio.run(look()))
    for who, project in ((ADMIN, None), (BOB, None), (CAT, film)):
        as_(client, who)
        me = client.get("/api/auth/me").json()
        user = db.one("SELECT * FROM users WHERE id = ?", (me["id"],))
        assert {SPEECH, SOUND} <= credits.enabled_of([SPEECH, SOUND], user), who["name"]
        assert [v["id"] for v in client.get("/api/voices").json()["voices"]][:1] == ["VoiceMeera01"]
        assert estimate(client, speech_settings(client, "Hello there.", project_id=project)).json()["credits"] == 10
        payer = ada_org if project else None   # Task 5: the project decides who pays (Film: Ada's organization)
        before = org_balance(client, payer)
        row = ended(client, queued(client, speech_settings(client, "Made by " + who["name"], project_id=project)))
        assert row["status"] == "done" and row["user_id"] == me["id"] and org_balance(client, payer) == before - 10, who["name"]
    assert "A voiceover from text is offered" in agent.voiceovers_part({SPEECH, SOUND})
    assert "A sound effect from words is offered" in agent.voiceovers_part({SPEECH, SOUND})
    rows = db.all("SELECT workflow, enabled, admins_only FROM workflow_pricing WHERE workflow IN (?, ?)", (SPEECH, SOUND))
    assert all(r["enabled"] == 1 and r["admins_only"] == 0 for r in rows) and len(rows) == 2


def test_two_users_at_once_never_mix_files_or_charges(client, mp3s, tmp_path):
    fake = FakeElevenLabs(mp3s)
    with_eleven(client, fake, tmp_path)
    register(client, **BOB)
    as_(client, ADMIN)
    ada_before = balance(client)
    ada_job = queued(client, speech_settings(client, "a" * 300))   # 29 credits
    as_(client, BOB)
    bob_before = balance(client)
    bob_job = queued(client, speech_settings(client, "b" * 120))   # 12 credits
    ada, bob = ended(client, ada_job), ended(client, bob_job)
    assert ada["status"] == bob["status"] == "done"
    assert (ada["cost"], bob["cost"]) == (29, 12) and balance(client) == bob_before - 12
    as_(client, ADMIN)
    assert balance(client) == ada_before - 29
    made = {r["job_id"]: r for r in client.app.state.db.all("SELECT job_id, user_id, filename FROM generations")}
    assert made[ada_job]["user_id"] == ada["user_id"] and made[bob_job]["user_id"] == bob["user_id"]
    # each file is in its owner's own folder and library (a name is relative to that folder): never the other's
    outputs = client.app.state.outputs
    ada_file = outputs.folder(ada["user_id"]) / made[ada_job]["filename"]
    bob_file = outputs.folder(bob["user_id"]) / made[bob_job]["filename"]
    assert ada_file != bob_file and ada_file.exists() and bob_file.exists()
    assert [i["job_id"] for i in client.get("/api/library").json()["items"]] == [ada_job]
    as_(client, BOB)
    assert [i["job_id"] for i in client.get("/api/library").json()["items"]] == [bob_job]
    assert note(ada)["character_cost"] == 300 and note(bob)["character_cost"] == 120
    texts = sorted(p["body"]["text"][0] for p in fake.posts)
    assert texts == ["a", "b"]


def test_the_agent_says_what_is_offered_and_never_clones_a_voice():
    none = agent.voiceovers_part(set())
    assert "not available now" in none and "recorded voice track" in none
    every = agent.voiceovers_part({SPEECH, SOUND})
    assert "voices tool" in every and "ONE voice by its name" in every and "same voice" in every
    assert "text and its price before Approve" in every and "before the shots" in every
    assert "doesn't do that" in agent.voiceovers_part({SPEECH}) and "doesn't do that" in none
    from scene import prompters
    assert prompters.for_workflow(SPEECH)["id"] == "elevenlabs-v4" and prompters.for_workflow(SOUND)["id"] == "elevenlabs-sound"


# ---------------------------------------------------------------- the migration

def test_the_migration_goes_up_and_down(scratch):  # noqa: F811
    from scene import schema
    schema.upgrade(scratch, "0030")
    schema.upgrade(scratch, "0031")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT count(*) FROM providers WHERE kind = 'elevenlabs'").fetchone()[0] == 1
        rows = {r[0]: r[1:] for r in conn.execute("SELECT workflow, credits_per_1000_chars, min_credits, base_credits, admins_only "
                                                  "FROM workflow_pricing WHERE workflow IN (%s, %s)", (SPEECH, SOUND))}
        assert rows == {SPEECH: (95, 10, None, 0), SOUND: (None, None, 45, 0)}
    schema.downgrade(scratch, "0030")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SELECT set_config('app.user_id', 'all', false)")
        assert conn.execute("SELECT count(*) FROM providers WHERE kind = 'elevenlabs'").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM workflow_pricing WHERE workflow IN (%s, %s)", (SPEECH, SOUND)).fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM information_schema.columns WHERE table_name = 'workflow_pricing' "
                            "AND column_name = 'credits_per_1000_chars'").fetchone()[0] == 0
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO providers (kind, name, base_url, active, priority) VALUES ('elevenlabs', 'x', '', 1, 0)")
    schema.upgrade(scratch)
