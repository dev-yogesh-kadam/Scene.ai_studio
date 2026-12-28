"""Short-lived links to a job's file (provider_links.py, api/provider_links.py): signed, the same for a resend, open only
while the job runs and at most LIFE, refused without a public https address; and the OpenRouter models that need them
(Runway Aleph 2.0, FLUX Video Edit, HeyGen Avatar IV) send their video or voice track by link. All with the fake
OpenRouter: nothing paid."""

import asyncio
import time
from urllib.parse import urlparse

import pytest

from scene import media, provider_links
from scene.providers import openrouter
from scene.providers.base import RequestProblem
from scene.providers.openrouter import OpenRouter
from test_openrouter import balance, ended, png, post, quick  # noqa: F401 (quick: a fixture)
from test_openrouter_models import FullOpenRouter, avatar_job, schema_of, settings, voice, with_all, workflow_of

PUBLIC = "https://studio.example.com"
NAME = "scene_0123456789_clip.mp4"


# ---------------------------------------------------------------- the token

def test_a_link_is_signed_the_same_every_time_and_runs_out():
    made = 1_800_000_000
    one = provider_links.link(PUBLIC, 7, NAME, made)
    assert one == provider_links.link(PUBLIC + "/", 7, NAME, made)   # a resend gets the identical link
    assert one.startswith(PUBLIC + "/p/") and one.endswith("/clip.mp4")
    token = urlparse(one).path.split("/")[2]
    assert provider_links.read(token, now=made + 10) == ("7", NAME)
    assert provider_links.read(token, now=made + provider_links.LIFE + 1) is None   # run out
    payload, _, signature = token.partition(".")
    other = provider_links.token(8, NAME, made).partition(".")[0]
    assert provider_links.read(other + "." + signature, now=made) is None   # another job's payload, this signature
    assert provider_links.read(payload + "." + signature[:-2] + "AA", now=made) is None
    assert provider_links.read("nonsense", now=made) is None
    with pytest.raises(RequestProblem):
        provider_links.link(PUBLIC, 7, "../../secret.key", made)   # only a job's own input files


@pytest.mark.parametrize("address", ["", "http://studio.example.com", "https://localhost:8080", "https://127.0.0.1",
                                     "https://192.168.1.4", "https://100.64.0.7", "https://box.local"])
def test_no_link_without_a_public_https_address(address):
    assert provider_links.public_base(address) == ""
    with pytest.raises(RequestProblem) as refused:
        provider_links.link(address, 1, NAME, time.time(), "Runway Aleph 2.0")
    assert refused.value.code == "no_public_address" and "public_url" in str(refused.value)


def test_which_files_go_by_link():
    adapter = OpenRouter()
    assert adapter.needs_link("runway_aleph_2", "video") and adapter.needs_link("heygen_avatar_iv", "audio")
    assert not adapter.needs_link("heygen_avatar_6", "audio")   # OpenRouter takes its voice track as data
    assert not adapter.needs_link("gemini_omni_1_2_flash", "video") and not adapter.needs_link("seedance_2_6", "image")


# ---------------------------------------------------------------- a job

def mp4(seconds=2):
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "clip.mp4"
        asyncio.run(media._ffmpeg("-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x64:r=24:d={}".format(seconds),
                                  "-pix_fmt", "yuv420p", str(out)))
        return out.read_bytes()


def link_path(url):
    assert url.startswith(PUBLIC + "/p/")
    return url[len(PUBLIC):]


def test_a_video_edit_sends_its_video_by_link_open_only_while_the_job_runs(client, quick):
    fake = FullOpenRouter()
    with_all(client, fake)
    client.app.state.jobs.public_url = PUBLIC
    wid = workflow_of("runway_aleph_2")
    wf, schema = schema_of(client, wid)
    slot = next(r["id"] for r in schema["refs"] if r["kind"] == "video")
    video = mp4(2)
    fake.hold = True   # the job stays running at OpenRouter
    before = balance(client)
    said = post(client, settings(schema, wid), {"ref:" + slot: ("clip.mp4", video, "video/mp4")}).json()
    assert said.get("credits"), said   # billed by the source video's length

    def sent():
        return fake.posts[-1] if fake.posts else None
    for _ in range(200):
        if sent():
            break
        time.sleep(0.05)
    body = sent()
    assert body["model"] == "runway/aleph-2" and "task" not in body
    url = body["input_references"][0]["video_url"]["url"]
    opened = client.get(link_path(url))
    assert opened.status_code == 200 and opened.content == video and opened.headers["cache-control"] == "private, no-store"
    assert client.get(link_path(url)[:-6] + "XX/clip.mp4").status_code == 404   # a broken token
    note = client.app.state.db.one("SELECT provider FROM jobs WHERE id = ?", (said["id"],))["provider"]
    assert "links" in str(note)   # the console's Jobs shows which files went by link
    fake.hold = False
    assert ended(client, said["id"])["status"] == "done" and balance(client) == before - said["credits"]
    assert client.get(link_path(url)).status_code == 404   # the job ended: the link is closed


def test_flux_video_edit_asks_for_the_edit_task_and_avatar_iv_sends_its_voice_by_link(client, quick):
    fake = FullOpenRouter()
    with_all(client, fake)
    client.app.state.jobs.public_url = PUBLIC
    wid = workflow_of("flux_video_edit")
    wf, schema = schema_of(client, wid)
    slot = next(r["id"] for r in schema["refs"] if r["kind"] == "video")
    done = post(client, settings(schema, wid), {"ref:" + slot: ("clip.mp4", mp4(1), "video/mp4")}).json()
    row = ended(client, done["id"])
    assert row["status"] == "done", (row["error"], row["provider"])
    assert fake.posts[-1]["task"] == "edit" and fake.posts[-1]["input_references"][0]["type"] == "video_url"
    wid, schema, slots, job = avatar_job(client, "heygen_avatar_iv")
    talking = post(client, job, {"ref:" + slots["image"]: ("face.png", png(), "image/png"),
                                 "ref:" + slots["audio"]: ("voice.wav", voice(2.0), "audio/wav")}).json()
    assert ended(client, talking["id"])["status"] == "done"
    picture, sound = fake.posts[-1]["input_references"]
    assert picture["image_url"]["url"].startswith("data:image/") and sound["audio_url"]["url"].startswith(PUBLIC + "/p/")


def test_without_a_public_address_the_job_fails_before_it_is_sent_and_is_refunded(client, quick):
    fake = FullOpenRouter()
    with_all(client, fake)
    client.app.state.jobs.public_url = "http://localhost:8080"
    wid = workflow_of("runway_aleph_2")
    wf, schema = schema_of(client, wid)
    slot = next(r["id"] for r in schema["refs"] if r["kind"] == "video")
    before = balance(client)
    said = post(client, settings(schema, wid), {"ref:" + slot: ("clip.mp4", mp4(1), "video/mp4")}).json()
    row = ended(client, said["id"])
    assert row["status"] == "failed" and "public_url" in str(row.get("error") or row)
    assert fake.posts == [] and balance(client) == before


def test_a_resend_after_a_restart_has_the_identical_link():
    made = int(time.time())
    assert provider_links.link(PUBLIC, 3, NAME, made) == provider_links.link(PUBLIC, 3, NAME, made)
    assert openrouter.MODELS["flux_video_upscale"].get("off")   # its output size is not held to its price yet


# ---------------------------------------------------------------- pictures by link (OpenRouter: "Pass large media as URLs")

def test_with_a_public_address_fourteen_pictures_go_by_link_in_order_and_the_request_stays_small(client, quick):
    import io
    import json
    from PIL import Image
    from test_openrouter import FakeOpenRouter, FLASH, settings_for, with_openrouter
    from test_openrouter import noise_png
    fake = FakeOpenRouter()
    with_openrouter(client, fake)
    client.app.state.jobs.public_url = PUBLIC
    fake.hold = True
    job, schema = settings_for(client, seconds=30)
    pictures = {"ref:ref_{}".format(n): ("p{}.png".format(n), png(color=(n * 10, 5, 5)), "image/png") for n in range(1, 14)}
    pictures["ref:ref_14"] = ("big.png", noise_png(2600), "image/png")   # over 2048 px: linked as a smaller copy
    said = post(client, job, pictures).json()
    assert said["credits"] == 3600
    for _ in range(200):
        if fake.posts:
            break
        time.sleep(0.05)
    body = fake.posts[-1]
    urls = [r["image_url"]["url"] for r in body["input_references"]]
    assert len(urls) == 14 and all(u.startswith(PUBLIC + "/p/") for u in urls) and len(json.dumps(body)) < 20_000
    colors = [Image.open(io.BytesIO(client.get(link_path(u)).content)).convert("RGB").getpixel((0, 0))[0] for u in urls[:13]]
    assert colors == [n * 10 for n in range(1, 14)]   # @Image1 is the first sent
    big = client.get(link_path(urls[13]))
    assert big.status_code == 200 and big.headers["content-type"] == "image/jpeg"
    assert max(Image.open(io.BytesIO(big.content)).size) == openrouter.PICTURE_SIDE
    fake.hold = False
    assert ended(client, said["id"])["status"] == "done"


def test_without_a_public_address_pictures_still_go_inside_the_request(client, quick):
    from test_openrouter import FakeOpenRouter, settings_for, with_openrouter
    fake = FakeOpenRouter()
    with_openrouter(client, fake)
    client.app.state.jobs.public_url = ""
    job, schema = settings_for(client)
    said = post(client, job, {"ref:ref_1": ("a.png", png(), "image/png")}).json()
    assert ended(client, said["id"])["status"] == "done"
    assert fake.posts[-1]["input_references"][0]["image_url"]["url"].startswith("data:image/png;base64,")
