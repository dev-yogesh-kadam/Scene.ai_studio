"""Provider keys in the console (docs/servers.md, "Providers and keys"): several keys pasted at once, what each key
unlocks, and a provider's voices (for Create and the agent's voices tool), with the tests' fake model provider
(fake_models.py). Each test with a provider adds its own (no_models): the test studio's is studio_models.py's.
(What makes what with keys: test_providers.py.)"""

import json

import pytest

from fake_models import KIND, SEEDANCE, SPEECH, TRANSCRIBE, FakeModels
from scene import agent_tools
from scene.providers import registry, router as router_module
from test_api import console, register


def through(monkeypatch, fake):
    """The router's adapter for the fake's kind is the fake."""
    real = router_module.Router.adapter
    monkeypatch.setattr(router_module.Router, "adapter", lambda self, provider: fake if provider["kind"] == KIND else real(self, provider))


def add_key(desk, secret, **more):
    body = dict({"kind": KIND, "name": "Generation server", "secret": secret}, **more)
    return desk.post("/api/admin/providers/keys", json=body).json()


# ---------------------------------------------------------------- several keys at once

def test_a_paste_is_read_one_key_a_line():
    found = registry.parse_keys("# made on the generation server\nScene.ai · Video · Seedance 2.5\tsa_live_aaaaaaaa1111\n\n"
                                "sa_test_bbbbbbbb2222\r\nVoiceover: sa_live_cccccccc3333\nstudio B sa_live_dddddddd4444\n")
    assert [(k["line"], k["label"], k["secret"]) for k in found] == [
        (2, "Scene.ai · Video · Seedance 2.5", "sa_live_aaaaaaaa1111"), (4, "", "sa_test_bbbbbbbb2222"),
        (5, "Voiceover", "sa_live_cccccccc3333"), (6, "studio B", "sa_live_dddddddd4444")]
    for text, words in (("", "at least one"), ("label\tshort", "Line 1 holds no key"),
                        ("sa_live_aaaaaaaa1111\nsa_live_aaaaaaaa1111", "twice"),
                        ("\n".join("sa_live_{:012d}".format(n) for n in range(51)), "At most 50")):
        with pytest.raises(ValueError, match=words):
            registry.parse_keys(text)

@pytest.mark.no_models
def test_several_keys_are_checked_saved_and_labelled_and_never_given_back(client, monkeypatch):
    fake = FakeModels(models=(SEEDANCE, SPEECH, TRANSCRIBE), live=("fk_live_alpha1234", "fk_live_gamma9999"))
    fake.labels["fk_live_gamma9999"] = "Scene.ai prod · Voiceover"
    through(monkeypatch, fake)
    register(client)
    desk = console(client)
    text = "Video key\tfk_live_alpha1234\nfk_live_gamma9999\nfk_live_wrong0000\n"
    bad = desk.post("/api/admin/providers/keys/many", json={"kind": KIND, "text": text, "max_concurrent": "lots"})
    assert bad.status_code == 400 and "not a whole number" in bad.json()["detail"]
    got = desk.post("/api/admin/providers/keys/many", json={"kind": KIND, "name": "Generation server", "text": text,
                                                            "max_concurrent": 3}).json()
    assert got["saved"] == 2
    lines = {r["line"]: r for r in got["results"]}
    assert (lines[1]["label"], lines[1]["saved"]) == ("Video key", True)
    assert (lines[2]["label"], lines[2]["saved"]) == ("Scene.ai prod · Voiceover", True)   # the provider's label
    assert lines[3]["saved"] is False and "not known" in lines[3]["check"]["error"]
    provider = next(p for p in got["providers"] if p["kind"] == KIND)
    assert provider["name"] == "Generation server" and [k["max_concurrent"] for k in provider["keys"]] == [3, 3]
    unlocks = provider["keys"][0]["unlocks"]
    assert [(u["capability"], u["words"], [m["name"] for m in u["models"]]) for u in unlocks] == [
        ("text_to_video", "Video", ["Seedance 2.5"]), ("speech", "Voiceover", ["Speech"]),
        ("transcribe", "Transcription", ["Transcribe audio"])]
    again = desk.post("/api/admin/providers/keys/many", json={"provider_id": provider["id"], "text": "fk_live_alpha1234"}).json()
    assert again["saved"] == 0 and again["results"][0]["words"] == "Already here as Video key"
    for answer in (got, again, desk.get("/api/admin/providers").json()):
        assert "alpha1234" not in json.dumps(answer) and "gamma9999" not in json.dumps(answer)
    assert desk.get("/api/admin/audit").json()["entries"][0]["action"] == "Added provider keys"


def test_claude_on_this_pc_keys_are_not_pasted_in_bulk(client):
    register(client)
    desk = console(client)
    kinds = {p["kind"]: p for p in desk.get("/api/admin/providers").json()["providers"]}
    answer = desk.post("/api/admin/providers/keys/many", json={"provider_id": kinds["claude_local"]["id"], "text": "fk_live_alpha1234"})
    assert answer.status_code == 400 and "has no key" in answer.json()["detail"]


# ---------------------------------------------------------------- voices

@pytest.mark.no_models
def test_the_providers_voices_are_listed_for_anyone_signed_in(client, monkeypatch):
    fake = FakeModels()
    through(monkeypatch, fake)
    register(client)
    none = client.get("/api/voices").json()
    assert none["voices"] == [] and "No provider key has the voiceover model" in none["words"]
    desk = console(client)
    add_key(desk, "fk_live_alpha1234")
    old = client.get("/api/voices").json()   # the provider has no list yet
    assert old["voices"] == [] and "has no voice list yet" in old["words"]
    client.app.state.router._voices.clear()
    fake.voice_list = [{"id": "v_warm", "name": "Warm narrator", "language": "en-US", "gender": "female", "extra": "x"},
                       {"id": "v_bright", "name": "Bright", "language": "hi-IN"}, {"name": "no id"}]
    found = client.get("/api/voices", params={"q": "warm"}).json()
    assert found["voices"] == [{"id": "v_warm", "name": "Warm narrator", "language": "en-US", "gender": "female", "engine": "",
                                "preview_url": ""}]
    assert [c for c in fake.calls if c["op"] == "voices"][-1]["last4"] == "1234"
    fake.voice_list.append({"id": "v_late", "name": "Warm late"})
    assert len(client.get("/api/voices", params={"q": "warm"}).json()["voices"]) == 1   # kept 10 minutes


def test_the_agent_has_a_voices_tool():
    from scene import agent
    assert "voices" in agent.TOOLS and "voices" in agent_tools.TOOLS
    assert agent_tools.check() == []


def test_a_voice_engine_is_read_from_the_voice_list():
    import asyncio
    from scene.providers.router import Router
    router = Router.__new__(Router)
    router._voices = {("", ""): (0, [{"id": "v_11", "engine": "elevenlabs"}, {"id": "v_g", "engine": "gemini"}], "")}
    assert asyncio.run(router.voice_engine("v_11")) == "elevenlabs"
    assert asyncio.run(router.voice_engine("v_g")) == "gemini"
    assert asyncio.run(router.voice_engine("")) == ""
