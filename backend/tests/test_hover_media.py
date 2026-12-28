"""What the canvas's hover play needs from the library (Task 13): whether a video has a sound track, kept in its context
when it is made or brought in (never probed again for a whole canvas), and its file served in parts (Range), so a video
played on hover and left after a second fetches a part of it, not the whole file."""

import subprocess

from scene import media
from test_api import register


def clip(tmp_path, sound):
    """A half-second made-up video, with or without a sound track."""
    target = tmp_path / ("with.mp4" if sound else "without.mp4")
    args = [media.ffmpeg_path(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=0.5:s=64x48:r=10"]
    if sound:
        args += ["-f", "lavfi", "-i", "sine=d=0.5", "-c:a", "aac", "-shortest"]
    subprocess.run(args + ["-c:v", "mpeg4", "-pix_fmt", "yuv420p", str(target)], check=True)
    return target.read_bytes()


def upload(client, data, name):
    answer = client.post("/api/library/upload", files={"file": (name, data, "video/mp4")}, data={"project_id": ""})
    assert answer.status_code == 200, answer.text
    return answer.json()["id"]


def item(client, item_id):
    return next(i for i in client.get("/api/library?all=1").json()["items"] if i["id"] == item_id)


def test_an_upload_keeps_whether_the_video_has_sound(client, tmp_path):
    register(client)
    loud = upload(client, clip(tmp_path, True), "loud.mp4")
    quiet = upload(client, clip(tmp_path, False), "quiet.mp4")
    assert item(client, loud)["context"]["audio"] is True
    assert item(client, quiet)["context"]["audio"] is False


def test_the_library_file_answers_ranges_with_206(client, tmp_path):
    register(client)
    data = clip(tmp_path, True)
    one = upload(client, data, "loud.mp4")
    part = client.get("/api/library/%d/file" % one, headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == data[:10]
    assert part.headers["content-range"] == "bytes 0-9/%d" % len(data)
    whole = client.get("/api/library/%d/file" % one)
    assert whole.status_code == 200 and len(whole.content) == len(data) and whole.headers["accept-ranges"] == "bytes"
