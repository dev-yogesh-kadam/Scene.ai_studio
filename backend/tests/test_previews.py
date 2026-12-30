"""Task 48B: small preview videos (previews.py). A filed video gets a copy at most 640 px on its long side, H.264, at most
30 frames a second, with its sound, ready to stream from the start; it is made once when asked twice at the same
moment, never beside an edit's render, never as a job; a broken video leaves no half file; a video already that small
gets none. It goes with its video, moves with it to another project (its poster too), is served with ranges to whoever
may open the item and to nobody else, and the original stays the one downloaded, byte for byte. Clips are tiny,
made here with ffmpeg's own test sources (no provider)."""

import asyncio
import re
import subprocess
import time

import pytest

from scene import media, previews
from test_api import register
from test_sharing import BOB


def clip(tmp_path, name, size="1280x720", seconds=0.5, rate=60, sound=True, rotate=None):
    """A made-up clip: test picture `size` at `rate` frames a second, with or without a sound track; `rotate`: its
    display rotation (a phone's clip, turned as it plays)."""
    target = tmp_path / name
    args = [media.ffmpeg_path(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc=d={}:s={}:r={}".format(seconds, size, rate)]
    if sound:
        args += ["-f", "lavfi", "-i", "sine=d={}".format(seconds), "-c:a", "aac", "-shortest"]
    subprocess.run(args + ["-c:v", "mpeg4", "-q:v", "8", "-pix_fmt", "yuv420p", str(target)], check=True)
    if rotate is not None:
        turned = tmp_path / ("turned-" + name)
        subprocess.run([media.ffmpeg_path(), "-y", "-loglevel", "error", "-display_rotation:v:0", str(rotate), "-i",
                        str(target), "-c", "copy", str(turned)], check=True)
        target = turned
    return target.read_bytes()


def upload(client, data, name, project=""):
    answer = client.post("/api/library/upload", files={"file": (name, data, "video/mp4")}, data={"project_id": str(project)})
    assert answer.status_code == 200, answer.text
    return answer.json()["id"]


def row(client, item_id):
    return client.app.state.db.one("SELECT * FROM generations WHERE id = ?", (item_id,))


def settled(client, item_id, wait=60):
    """The item's preview facts once its preview was looked at (made, or found not needed)."""
    for _ in range(wait * 10):
        found = row(client, item_id)
        if found is None or found["preview_bytes"] is not None:
            return found
        time.sleep(0.1)
    raise AssertionError("No preview was made for item {} in {} s".format(item_id, wait))


def video_path(client, item_id):
    found = row(client, item_id)
    return client.app.state.outputs.folder(found["user_id"]) / found["filename"]


def described(path):
    """What ffmpeg says of a file: probe_now's facts, its video codec, and whether its index comes before its data."""
    facts = media.probe_now(path)
    said = subprocess.run([media.ffmpeg_path(), "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    codec = re.search(r"Video: (\w+)", said).group(1)
    data = path.read_bytes()
    return dict(facts, codec=codec, faststart=data.find(b"moov") < data.find(b"mdat"))


def test_a_filed_video_gets_its_small_preview_once_served_with_ranges(client, tmp_path):
    register(client)
    original = clip(tmp_path, "wide.mp4")
    item_id = upload(client, original, "wide.mp4")
    made = settled(client, item_id)
    assert made["preview_bytes"] > 0 and made["preview_seconds"] >= 0
    preview = previews.preview_path(video_path(client, item_id))
    assert preview.is_file() and preview.stat().st_size == made["preview_bytes"]
    assert not previews.partial_path(video_path(client, item_id)).exists()   # no half file left
    facts = described(preview)
    assert (facts["width"], facts["height"]) == (640, 360)
    assert facts["codec"] == "h264" and facts["fps"] <= 30 and facts["audio"] and facts["faststart"]
    # the page knows from the item: the list, the canvas's light list, one item and the live fetch
    listed = next(i for i in client.get("/api/library?all=1").json()["items"] if i["id"] == item_id)
    assert listed["has_preview"] is True and "preview_bytes" not in listed and "preview_seconds" not in listed
    assert client.get("/api/library/{}".format(item_id)).json()["has_preview"] is True
    assert client.get("/api/library/items?ids={}".format(item_id)).json()["items"][0]["has_preview"] is True
    # served whole and in parts
    whole = client.get("/api/library/{}/preview".format(item_id))
    assert whole.status_code == 200 and whole.headers["content-type"] == "video/mp4" and whole.content == preview.read_bytes()
    part = client.get("/api/library/{}/preview".format(item_id), headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and part.content == whole.content[:100]
    # the original is what is downloaded, byte for byte (and what /file and the public link give)
    assert client.get("/api/library/{}/file?download=true".format(item_id)).content == original
    assert client.get("/api/library/{}/file".format(item_id)).content == original
    # not a job, and nothing charged
    assert client.get("/api/jobs").json()["jobs"] == []


@pytest.mark.parametrize("name, options, wanted", [
    ("tall.mp4", {"size": "720x1280"}, (360, 640)),                       # vertical
    ("silent.mp4", {"sound": False}, (640, 360)),                         # no sound track: none in the preview either
    ("turned.mp4", {"rotate": 90}, (360, 640)),                           # a phone's clip, turned as it plays
    ("short.mp4", {"seconds": 0.1, "rate": 30}, (640, 360)),              # three frames
])
def test_vertical_silent_rotated_and_very_short_clips(client, tmp_path, name, options, wanted):
    register(client)
    item_id = upload(client, clip(tmp_path, name, **options), name)
    assert settled(client, item_id)["preview_bytes"] > 0
    facts = described(previews.preview_path(video_path(client, item_id)))
    assert (facts["display_width"], facts["display_height"]) == wanted
    assert facts["rotation"] == 0   # turned in the picture itself
    assert facts["audio"] is options.get("sound", True)


def test_a_video_already_that_small_gets_none(client, tmp_path):
    register(client)
    item_id = upload(client, clip(tmp_path, "small.mp4", size="640x360"), "small.mp4")
    assert settled(client, item_id)["preview_bytes"] == 0
    assert not previews.preview_path(video_path(client, item_id)).exists()
    assert client.get("/api/library/{}".format(item_id)).json()["has_preview"] is False
    assert client.get("/api/library/{}/preview".format(item_id)).status_code == 404
    assert client.post("/api/library/{}/preview".format(item_id)).json() == {"has_preview": False, "asked": False}


def test_asked_twice_at_the_same_moment_it_is_made_once(client, tmp_path, monkeypatch):
    register(client)
    item_id = upload(client, clip(tmp_path, "twice.mp4"), "twice.mp4")
    settled(client, item_id)
    # an older video: no preview yet
    previews.preview_path(video_path(client, item_id)).unlink()
    client.app.state.db.run("UPDATE generations SET preview_bytes = NULL, preview_seconds = NULL WHERE id = ?", (item_id,))
    runs = []
    real = previews.Previews._ffmpeg

    async def counted(self, video, partial):
        runs.append(video)
        await asyncio.sleep(0.3)   # both asks arrive while it is being made
        return await real(self, video, partial)

    monkeypatch.setattr(previews.Previews, "_ffmpeg", counted)
    first = client.post("/api/library/{}/preview".format(item_id)).json()
    second = client.post("/api/library/{}/preview".format(item_id)).json()
    assert first == {"has_preview": False, "asked": True} and second["has_preview"] is False
    assert settled(client, item_id)["preview_bytes"] > 0
    time.sleep(0.5)
    assert len(runs) == 1
    assert client.post("/api/library/{}/preview".format(item_id)).json() == {"has_preview": True, "asked": False}
    assert len(runs) == 1


def test_a_broken_video_leaves_no_half_file(client, tmp_path):
    register(client)
    item_id = upload(client, clip(tmp_path, "broken.mp4"), "broken.mp4")
    settled(client, item_id)
    video = video_path(client, item_id)
    previews.preview_path(video).unlink()
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x07" * 5000)   # the start of an MP4, then nothing it can read
    client.app.state.db.run("UPDATE generations SET preview_bytes = NULL WHERE id = ?", (item_id,))
    client.post("/api/library/{}/preview".format(item_id))
    assert settled(client, item_id)["preview_bytes"] == 0
    assert not previews.preview_path(video).exists() and not previews.partial_path(video).exists()
    assert client.get("/api/library/{}/preview".format(item_id)).status_code == 404


def test_never_beside_an_edit_and_stopped_when_one_starts(client, tmp_path, monkeypatch):
    register(client)
    jobs = client.app.state.jobs
    monkeypatch.setattr(previews, "EDIT_LOOK", 0.05)
    jobs.edit_slots["here"] = "an-edit"   # an edit is rendering on this PC
    try:
        item_id = upload(client, clip(tmp_path, "waits.mp4"), "waits.mp4")
        time.sleep(1.5)
        assert row(client, item_id)["preview_bytes"] is None   # waits
    finally:
        jobs.edit_slots["here"] = None
    assert settled(client, item_id)["preview_bytes"] > 0      # made once the edit is done

    # one being made when an edit starts: stopped, its half file gone, made again after the edit
    previews.preview_path(video_path(client, item_id)).unlink()
    client.app.state.db.run("UPDATE generations SET preview_bytes = NULL WHERE id = ?", (item_id,))
    stops = []
    real = previews.Previews._ffmpeg

    async def edit_starts(self, video, partial):
        if not stops:
            jobs.edit_slots["here"] = "another-edit"
            stops.append(1)
            try:
                return await real(self, video, partial)
            finally:
                stops.append(partial.exists())   # the half file is gone
                asyncio.get_running_loop().call_later(0.5, lambda: jobs.edit_slots.__setitem__("here", None))
        return await real(self, video, partial)

    monkeypatch.setattr(previews.Previews, "_ffmpeg", edit_starts)
    client.post("/api/library/{}/preview".format(item_id))
    assert settled(client, item_id)["preview_bytes"] > 0
    assert stops == [1, False] and jobs.edit_slots["here"] is None


def test_it_goes_with_its_video_and_moves_with_it_with_the_poster(client, tmp_path):
    register(client)
    first = client.post("/api/projects", json={"name": "First"}).json()["id"]
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    item_id = upload(client, clip(tmp_path, "moves.mp4"), "moves.mp4", first)
    settled(client, item_id)
    before = video_path(client, item_id)
    assert client.get("/api/library/{}/poster".format(item_id)).status_code == 200   # its poster is made
    old_poster, old_preview = media.poster_path(before), previews.preview_path(before)
    assert old_poster.is_file() and old_preview.is_file()
    preview_bytes = old_preview.read_bytes()

    assert client.put("/api/library/{}".format(item_id), json={"project_id": other}).status_code == 200
    after = video_path(client, item_id)
    assert after.parent != before.parent and after.is_file()
    assert previews.preview_path(after).read_bytes() == preview_bytes and media.poster_path(after).is_file()
    assert not old_preview.exists() and not old_poster.exists()   # nothing left behind in the old folder
    assert client.get("/api/library/{}/preview".format(item_id)).content == preview_bytes

    media.remove_result(after)   # its file goes (a purge from Recently deleted, a console delete): all of it
    assert not after.exists() and not previews.preview_path(after).exists() and not media.poster_path(after).exists()


def test_not_offered_to_someone_who_may_not_see_the_item(client, tmp_path):
    register(client)
    item_id = upload(client, clip(tmp_path, "mine.mp4"), "mine.mp4")
    assert settled(client, item_id)["preview_bytes"] > 0
    client.post("/api/auth/logout")
    register(client, **BOB)
    me = client.get("/api/auth/me").json()
    assert me["email"] == BOB["email"]
    assert client.get("/api/library/{}/preview".format(item_id)).status_code == 404
    assert client.get("/api/library/{}/preview".format(item_id), headers={"Range": "bytes=0-9"}).status_code == 404
    assert client.post("/api/library/{}/preview".format(item_id)).status_code == 404


def test_the_console_counts_what_previews_take(client, tmp_path):
    from test_api import console
    register(client)
    item_id = upload(client, clip(tmp_path, "counted.mp4"), "counted.mp4")
    made = settled(client, item_id)
    found = console(client).get("/api/admin/storage").json()["previews"]
    assert found["files"] == 1 and found["bytes"] == made["preview_bytes"] and found["seconds"] >= 0


def test_deleted_and_restored_its_preview_goes_and_comes_back_with_it(client, tmp_path):
    """Recently deleted (trash.bin_item) moves the preview into the bin with the file and poster: nothing is left in the
    old folder (it was left there, never purged, and missing after a restore under another name), and a restore brings
    it back beside the file."""
    register(client)
    item_id = upload(client, clip(tmp_path, "bin.mp4"), "bin.mp4")
    made = settled(client, item_id)["preview_bytes"]
    before = video_path(client, item_id)
    old_preview = previews.preview_path(before)
    preview_bytes = old_preview.read_bytes()
    assert client.delete("/api/library/{}".format(item_id)).status_code == 200
    assert not before.exists() and not old_preview.exists()   # nothing left behind for a later file of this name
    assert client.post("/api/trash/items/{}/restore".format(item_id)).status_code == 200
    after = video_path(client, item_id)
    assert row(client, item_id)["preview_bytes"] == made
    assert previews.preview_path(after).read_bytes() == preview_bytes
    assert client.get("/api/library/{}/preview".format(item_id)).content == preview_bytes


def test_a_preview_missing_from_disk_plays_the_original_and_is_made_again(client, tmp_path):
    """has_preview says yes but its file is gone (deleted by hand): /preview gives the original (same rights as /file),
    the item says no preview until a new one is made, and one is made."""
    register(client)
    original = clip(tmp_path, "lost.mp4")
    item_id = upload(client, original, "lost.mp4")
    assert settled(client, item_id)["preview_bytes"] > 0
    previews.preview_path(video_path(client, item_id)).unlink()
    answer = client.get("/api/library/{}/preview".format(item_id))
    assert answer.status_code == 200 and answer.content == original
    assert settled(client, item_id)["preview_bytes"] > 0 and previews.preview_path(video_path(client, item_id)).is_file()
    assert client.get("/api/library/{}".format(item_id)).json()["has_preview"] is True
