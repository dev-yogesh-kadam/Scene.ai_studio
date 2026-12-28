import io
import json
import zipfile
from xml.etree import ElementTree as ET

from test_api import after, register
from test_film_api import item, made


def video(client, me, rate=24):
    return item(client, me, "A & B", "video", "one.mp4",
                ["-f", "lavfi", "-i", f"color=c=blue:s=96x64:r={rate}:d=3", "-pix_fmt", "yuv420p"])


def prepared(client, key, mode="layers"):
    """An export queued (it runs as a job in the background) and how it ended: {"status", "url", "size", ...}."""
    r = client.post(f"/api/library/{key}/premiere", json={"mode": mode})
    assert r.status_code == 200, r.text
    job = after(client, r.json()["job"])
    return client.get("/api/premiere/job/" + job["id"]).json()


def package(client, key, mode="layers"):
    done = prepared(client, key, mode)
    assert done["status"] == "done", done.get("error")
    url = done["url"]
    file = client.get(url)
    assert file.status_code == 200, file.headers
    assert client.get(url).status_code == 404
    assert len(file.content) == done["size"]
    z = zipfile.ZipFile(io.BytesIO(file.content))
    assert z.testzip() is None
    xml = ET.fromstring(z.read("Sequence.xml"))
    assert xml.tag == "xmeml"
    for path in xml.findall(".//pathurl"):
        assert path.text.removeprefix("file://localhost/") in z.namelist()
    return z, xml


def test_trim_reuse_and_captions(client):
    me = register(client)
    clip = video(client, me)
    cut = made(client, client.post("/api/timeline/export", json={
        "name": "Salt & Snow", "clips": [{"id": clip, "start": 1, "end": 2}, {"id": clip, "end": 2}]}))[0]
    sub = made(client, client.post("/api/edit/film", json={"op": "subtitles", "video": cut["id"],
                "lines": [{"start": 0.5, "end": 1.5, "text": "Salt & snow"}]}))[0]
    z, xml = package(client, sub["id"])
    parts = xml.findall("./sequence/media/video/track/clipitem")
    assert [[int(x.findtext(k)) for k in ("start", "end", "in", "out")] for x in parts] == [[0, 24, 24, 48], [24, 72, 0, 48]]
    assert parts[0].find("file").get("id") == parts[1].find("file").get("id")
    assert parts[0].findtext("name") == "A & B"
    assert "00:00:00,500 --> 00:00:01,500" in z.read("Captions.srt").decode()
    assert "Media/Finished film.mp4" in z.namelist()
    assert json.loads(z.read("Edit-report.json"))["frames"] == 72


def test_dissolve_and_mix(client):
    me = register(client)
    clip = video(client, me, 30)
    sound = item(client, me, "Score", "audio", "score.wav", ["-f", "lavfi", "-i", "sine=frequency=300:duration=6"])
    result = made(client, client.post("/api/edit/assemble", json={"clips": [
        {"id": clip}, {"id": clip, "fade": True}], "music": sound}))[0]
    z, xml = package(client, result["id"])
    assert "Media/Final mix.wav" in z.namelist()
    assert "Media/Shot 01 - A & B (fitted).mp4" in z.namelist()   # a 30 fps shot fitted to the 24 fps cut
    assert [t.findtext("enabled") for t in xml.findall("./sequence/media/audio/track")] == ["TRUE","TRUE","FALSE","FALSE"]
    clips = xml.findall("./sequence/media/video/track/clipitem")
    assert [c.findtext("name") for c in clips] == ["A & B", "Dissolve", "A & B"]
    assert [c.findtext("start") for c in clips] == ["0", "60", "72"]


def test_export_is_private(client):
    me = register(client)
    key = video(client, me)
    url = prepared(client, key)["url"]
    client.cookies.clear()
    register(client, email="someone-else@example.com")
    assert client.get(url).status_code == 404
    assert client.post(f"/api/library/{key}/premiere").status_code == 404


def test_overlay_preserves_underlying_cuts(client):
    me = register(client)
    clip = video(client, me)
    logo = item(client, me, "Logo", "image", "label.png", ["-f", "lavfi", "-i", "color=c=red:s=32x32", "-frames:v", "1"])
    cut = made(client, client.post("/api/timeline/export", json={"clips": [{"id": clip}, {"id": clip}]}))[0]
    comp = made(client, client.post("/api/edit/film", json={"op": "composite", "video": cut["id"],
                "overlay": logo, "x": 0.1, "scale": 0.25, "at": 1}))[0]
    z, xml = package(client, comp["id"])
    assert "Media/originals/Overlay 1 - Logo.png" in z.namelist()
    video_tracks = xml.findall("./sequence/media/video/track")
    assert len(video_tracks[0].findall("clipitem")) == 2
    assert video_tracks[1].findtext("clipitem/start") == "24"
    assert video_tracks[1].findtext("clipitem/end") == "144"
    assert video_tracks[1].findtext("clipitem/stillframe") == "TRUE"


def test_deleted_source_is_reported(client):
    me = register(client)
    clip = video(client, me)
    cut = made(client, client.post("/api/timeline/export", json={"clips": [{"id": clip}]}))[0]
    (client.app.state.outputs.folder(me["id"]) / "one.mp4").unlink()
    done = prepared(client, cut["id"])
    assert done["status"] == "failed" and "missing" in done["error"]


def test_source_audio_follows_picture_trims(client):
    me = register(client)
    clip = item(client, me, "Sync", "video", "sync.mp4", ["-f", "lavfi", "-i", "color=c=red:s=64x64:r=24:d=3",
                "-f", "lavfi", "-i", "sine=frequency=250:duration=3"])
    cut = made(client, client.post("/api/timeline/export", json={"clips": [
        {"id": clip, "start": 1, "end": 2}, {"id": clip, "end": 1}]}))[0]
    z, xml = package(client, cut["id"])
    tracks = xml.findall("./sequence/media/audio/track")
    assert len(tracks) == 4 and tracks[2].findtext("enabled") == "FALSE"
    assert [p.findtext("in") for p in tracks[2].findall("clipitem")] == ["24", "0"]
    assert "Media/Shot 01 - Sync sound.wav" in z.namelist()
