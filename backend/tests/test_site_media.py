"""Site media (site_media.py, Task 28): the clips and pictures an admin uploads in the console for the landing page and
Home. The files are converted with the studio's own ffmpeg (small clips made here with its test patterns), the public
read works signed out and serves only the files in the list, and only an admin changes anything, in the audit log."""

import asyncio
import os
import subprocess
import time
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from scene import backup, media, site_media
from scene.api import site_media as site_media_api
from test_api import console, register
from test_staff_roles import staff_member

BASE = "/api/admin/site-media"


def ffmpeg(*args):
    subprocess.run([media.ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *[str(a) for a in args]],
                   check=True, stdin=subprocess.DEVNULL)


def picture(path, size, color=(200, 80, 40), **save):
    from PIL import Image
    Image.new("RGB", size, color).save(path, **save)
    return path


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """Small test files: a 2 s clip with sound, a wide 1 s clip in a .mov, a WebM, a 31 s clip, and pictures."""
    folder = tmp_path_factory.mktemp("site-media-files")
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=640x360:rate=24:duration=2", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", folder / "clip.mp4")
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=2560x1440:rate=24:duration=1", "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv420p", folder / "wide.mov")
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=320x180:rate=24:duration=1", "-c:v", "libvpx", "-b:v", "200k", folder / "clip.webm")
    ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=64x48:d=31:r=5", "-c:v", "libx264", "-pix_fmt", "yuv420p", folder / "long.mp4")
    picture(folder / "big.png", (3000, 1500), format="PNG")
    picture(folder / "small.webp", (300, 200), format="WEBP")
    from PIL import Image
    exif = Image.Exif()
    exif[0x0112] = 6   # Orientation: the camera was turned; the picture stands 200 x 400
    picture(folder / "turned.jpg", (400, 200), format="JPEG", exif=exif)
    for n in range(1, 4):
        picture(folder / "shot{}.png".format(n), (160, 90), (40 * n, 90, 120), format="PNG")
    return folder


def upload(desk, path, place, name=None, data=None, in_form=False, **fields):
    """As the console sends it: the place in the address (`in_form`: in the form only, as the contract allows too)."""
    body = data if data is not None else path.read_bytes()
    url, form = (BASE, dict(fields, place=place)) if in_form else (BASE + "?place=" + quote(place), fields)
    return desk.post(url, files={"file": (name or path.name, body, "application/octet-stream")}, data=form)


def aged(path, seconds=3600):
    then = time.time() - seconds
    os.utime(path, (then, then))
    return path


def put(path, data=b"x", age=3600):
    """A file of `age` seconds."""
    path.write_bytes(data)
    return aged(path, age)


def admin(client):
    register(client)
    return console(client)


def leftover(client):
    """What is in the folder and the work folder besides the files of the items in the list."""
    state = client.app.state
    listed = {n for items in site_media.load(state.db)["places"].values() for i in items for n in site_media.files_of(i)}
    there = {p.name for p in state.site_media_dir.glob("*")} if state.site_media_dir.is_dir() else set()
    work = [p.name for p in state.site_media_work.glob("*")] if state.site_media_work.is_dir() else []
    return sorted(there - listed) + work


def test_a_video_is_made_muted_and_web_ready_with_a_poster_and_shown_signed_out(client, files):
    desk = admin(client)
    answer = upload(desk, files / "clip.mp4", "landing-hero", title="Night market", sentence="A night market in the rain",
                    label="Shot 02 · Take 3", note="24MM · T2.8 · 3200K")
    assert answer.status_code == 200, answer.text
    data = answer.json()
    assert data["limits"] == {"landing-hero": 4, "landing-plan": 3, "landing-takes": 4, "landing-same-face": 3,
                              "landing-wall": 12, "signin": 1, "home-hero": 4, "welcome": 24, "first-steps": 4}
    item = data["places"]["landing-hero"][0]
    key = item["key"]
    assert site_media.KEY.fullmatch(key)
    assert item["kind"] == "video" and (item["width"], item["height"]) == (640, 360) and 1.9 <= item["duration"] <= 2.1
    assert item["src"] == "/api/site-media/file/{}.mp4".format(key)
    assert item["poster"] == "/api/site-media/file/{}-poster.webp".format(key)
    assert (item["title"], item["sentence"], item["label"], item["note"]) == (
        "Night market", "A night market in the rain", "Shot 02 · Take 3", "24MM · T2.8 · 3200K")
    assert item["name"] == "clip.mp4"

    folder = client.app.state.site_media_dir
    assert sorted(p.name for p in folder.iterdir()) == [key + "-poster.webp", key + ".mp4"]
    assert leftover(client) == []
    made = site_media.probe(folder / (key + ".mp4"))
    assert made["codec"] == "h264" and not made["audio"]                     # muted
    clip = (folder / (key + ".mp4")).read_bytes()
    assert clip.find(b"moov") < clip.find(b"mdat")                          # +faststart: the index comes first
    from PIL import Image
    with Image.open(folder / (key + "-poster.webp")) as poster:
        assert poster.format == "WEBP" and poster.size == (640, 360)

    # The landing asks signed out: the same item, without the console's own fields.
    client.post("/api/auth/logout")
    shown = client.get("/api/site-media").json()
    assert list(shown["places"]) == ["landing-hero"] and shown["version"]  # empty places are left out
    assert shown["places"]["landing-hero"][0] == {k: v for k, v in item.items() if k not in ("name", "added")}
    got = client.get(item["src"])
    assert got.status_code == 200 and got.content == clip and got.headers["content-type"] == "video/mp4"
    assert client.get(item["poster"]).headers["content-type"] == "image/webp"


def test_a_wide_mov_is_made_1920_wide_and_a_webm_is_taken(client, files):
    desk = admin(client)
    wide = upload(desk, files / "wide.mov", "home-hero").json()["places"]["home-hero"][0]
    assert (wide["width"], wide["height"]) == (1920, 1080) and wide["src"].endswith(".mp4")
    from PIL import Image
    with Image.open(client.app.state.site_media_dir / (wide["key"] + "-poster.webp")) as poster:
        assert poster.size == (1600, 900)                                    # the poster: 1600 px wide
    webm = upload(desk, files / "clip.webm", "home-hero").json()["places"]["home-hero"][1]
    assert webm["kind"] == "video" and (webm["width"], webm["height"]) == (320, 180)
    assert site_media.probe(client.app.state.site_media_dir / (webm["key"] + ".mp4"))["codec"] == "h264"


def test_a_picture_becomes_one_webp_no_wider_than_2400_standing_as_taken(client, files):
    desk = admin(client)
    big = upload(desk, files / "big.png", "welcome").json()["places"]["welcome"][0]
    assert big["kind"] == "image" and (big["width"], big["height"]) == (2400, 1200) and "duration" not in big
    assert big["src"] == big["poster"] == "/api/site-media/file/{}.webp".format(big["key"])
    stored = client.app.state.site_media_dir / (big["key"] + ".webp")
    head = stored.read_bytes()[:12]
    assert head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    turned = upload(desk, files / "turned.jpg", "welcome").json()["places"]["welcome"][1]
    assert (turned["width"], turned["height"]) == (200, 400)                 # its EXIF turn applied, the EXIF gone
    from PIL import Image
    with Image.open(client.app.state.site_media_dir / (turned["key"] + ".webp")) as kept:
        assert not kept.getexif()
    assert upload(desk, files / "small.webp", "welcome").status_code == 200
    assert sorted(p.name for p in client.app.state.site_media_dir.iterdir()) == sorted(
        i["key"] + ".webp" for i in desk.get(BASE).json()["places"]["welcome"])


def test_files_are_refused_with_a_clear_reason_and_leave_nothing_behind(client, files, monkeypatch):
    desk = admin(client)

    def refused(answer, status, *words):
        assert answer.status_code == status, answer.text
        for word in words:
            assert word in answer.json()["detail"], answer.json()["detail"]

    refused(upload(desk, files / "clip.mp4", "landing-hero", name="notes.txt", data=b"hello"), 400,
            "notes.txt", "mp4, mov, webm, jpg, png or webp")
    refused(upload(desk, files / "clip.mp4", "landing-hero", name="clip.gif", data=b"GIF89a...."), 400, "clip.gif")
    refused(upload(desk, files / "big.png", "welcome", name="page.png", data=b"<html><script>x</script></html>"), 400,
            "page.png is not the png picture")
    refused(upload(desk, files / "big.png", "welcome", name="photo.jpg"), 400, "photo.jpg is not the jpg picture")
    refused(upload(desk, files / "clip.mp4", "landing-hero", name="list.mp4",
                   data=b"#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:0\nfile:///C:/Windows/win.ini\n"), 400, "list.mp4 is not the mp4 video")
    refused(upload(desk, files / "clip.mp4", "landing-hero", name="broken.mp4",
                   data=b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 40), 400, "broken.mp4 can't be")
    refused(upload(desk, files / "long.mp4", "landing-hero"), 400, "long.mp4 is 31.0 s long", "30 s at most")
    refused(upload(desk, files / "clip.mp4", "landing-hero", name="empty.mp4", data=b""), 400, "empty.mp4 is empty")
    refused(desk.post(BASE, data={"place": "landing-hero"}), 400, "Choose a file")
    refused(upload(desk, files / "clip.mp4", "the-footer"), 400, "Pick where it shows")
    refused(upload(desk, files / "clip.mp4", ""), 400, "Pick where it shows")

    monkeypatch.setattr(site_media, "MAX_PICTURE_BYTES", 1000)
    refused(upload(desk, files / "big.png", "welcome"), 413, "big.png is larger than", "picture")
    monkeypatch.setattr(site_media, "MAX_VIDEO_BYTES", 1000)
    refused(upload(desk, files / "clip.mp4", "landing-hero"), 413, "clip.mp4 is larger than", "video")
    monkeypatch.undo()
    # the whole request over the most a video may be: refused by its length, before it is read
    monkeypatch.setattr(site_media, "MAX_VIDEO_BYTES", 10)
    refused(desk.post(BASE, content=b"x" * (1024 * 1024 + 100),
                      headers={"Content-Type": "multipart/form-data; boundary=x"}), 413, "larger than")
    monkeypatch.undo()

    # A conversion that fails half-way (no poster could be made) leaves no file, whole or half-written.
    real = site_media._ffmpeg
    monkeypatch.setattr(site_media, "_ffmpeg", lambda args, *a, **k: ("no frame", 1) if "-frames:v" in args else real(args, *a, **k))
    refused(upload(desk, files / "clip.mp4", "landing-hero"), 400, "has no frame to make its poster from")
    monkeypatch.undo()

    assert desk.get(BASE).json()["places"] == {}
    assert leftover(client) == []
    assert not client.app.state.site_media_dir.exists() or not list(client.app.state.site_media_dir.iterdir())


def test_each_place_holds_only_its_number(client, files):
    desk = admin(client)
    assert upload(desk, files / "shot1.png", "signin").status_code == 200
    full = upload(desk, files / "shot2.png", "signin")
    assert full.status_code == 400 and "signin holds 1 item at most" in full.json()["detail"]
    for n in range(1, 4):
        assert upload(desk, files / "shot{}.png".format(n), "landing-plan").status_code == 200
    full = upload(desk, files / "shot1.png", "landing-plan")
    assert full.status_code == 400 and "landing-plan holds 3 items at most" in full.json()["detail"]
    assert leftover(client) == []
    assert [len(desk.get(BASE).json()["places"][p]) for p in ("signin", "landing-plan")] == [1, 3]


def test_order_fields_and_moving_to_another_place(client, files):
    desk = admin(client)
    for n in range(1, 4):
        upload(desk, files / "shot{}.png".format(n), "landing-plan", title="Shot {}".format(n))
    keys = [i["key"] for i in desk.get(BASE).json()["places"]["landing-plan"]]
    one, two, three = keys

    reordered = desk.put(BASE + "/order", json={"place": "landing-plan", "keys": [three, two, one]}).json()
    assert [i["key"] for i in reordered["places"]["landing-plan"]] == [three, two, one]
    # keys left out keep their order after the listed ones; another place's and made-up keys are passed over
    partial = desk.put(BASE + "/order", json={"place": "landing-plan", "keys": [one, "k000000000", one]}).json()
    assert [i["key"] for i in partial["places"]["landing-plan"]] == [one, three, two]
    assert desk.put(BASE + "/order", json={"place": "landing-plan", "keys": "nope"}).status_code == 400
    assert desk.put(BASE + "/order", json={"place": "attic", "keys": []}).status_code == 400

    edited = desk.put(BASE + "/" + two, json={"title": "  Wide  ", "label": "MiniMax H3 · 12 s"}).json()
    shown = next(i for i in edited["places"]["landing-plan"] if i["key"] == two)
    assert (shown["title"], shown["label"]) == ("Wide", "MiniMax H3 · 12 s")
    assert desk.put(BASE + "/" + two, json={"title": 5}).status_code == 400
    assert desk.put(BASE + "/" + two, json={"sentence": "x" * 2000}).json()["places"]["landing-plan"][2]["sentence"] == "x" * 600
    assert desk.put(BASE + "/k000000000", json={"title": "x"}).status_code == 404
    assert desk.put(BASE + "/..%2Fsecret", json={"title": "x"}).status_code in (404, 405)

    upload(desk, files / "small.webp", "landing-wall")
    moved = desk.put(BASE + "/" + one, json={"place": "landing-wall"}).json()
    assert [i["key"] for i in moved["places"]["landing-plan"]] == [three, two]
    assert moved["places"]["landing-wall"][-1]["key"] == one and moved["places"]["landing-wall"][-1]["title"] == "Shot 1"
    upload(desk, files / "shot1.png", "signin")
    full = desk.put(BASE + "/" + three, json={"place": "signin"})
    assert full.status_code == 400 and "signin holds 1 item at most" in full.json()["detail"]
    assert desk.put(BASE + "/" + three, json={"place": "attic"}).status_code == 400
    assert desk.put(BASE + "/" + three, json={"place": ["signin"]}).status_code == 400
    assert desk.put(BASE + "/order", json={"place": {"x": 1}, "keys": []}).status_code == 400
    assert [i["key"] for i in desk.get(BASE).json()["places"]["landing-plan"]] == [three, two]   # nothing moved


def test_deleting_an_item_removes_its_files(client, files):
    desk = admin(client)
    item = upload(desk, files / "clip.mp4", "landing-takes").json()["places"]["landing-takes"][0]
    folder = client.app.state.site_media_dir
    assert (folder / (item["key"] + ".mp4")).is_file() and (folder / (item["key"] + "-poster.webp")).is_file()
    after = desk.delete(BASE + "/" + item["key"])
    assert after.status_code == 200 and after.json()["places"] == {}
    assert list(folder.iterdir()) == []
    assert client.get(item["src"]).status_code == 404 and client.get(item["poster"]).status_code == 404
    assert desk.delete(BASE + "/" + item["key"]).status_code == 404


def test_only_an_admin_changes_it_and_every_change_is_audited(client, files):
    desk = admin(client)
    key = upload(desk, files / "shot1.png", "first-steps", title="One").json()["places"]["first-steps"][0]["key"]
    desk.put(BASE + "/" + key, json={"note": "One line"})
    desk.put(BASE + "/" + key, json={"place": "landing-wall"})
    desk.put(BASE + "/order", json={"place": "landing-wall", "keys": [key]})
    desk.delete(BASE + "/" + key)
    actions = [r["action"] for r in client.app.state.db.all(
        "SELECT action FROM audit_log WHERE action LIKE '%site media%' ORDER BY id")]
    assert actions == ["Added site media", "Changed site media", "Moved site media", "Reordered site media", "Removed site media"]
    from scene import audit
    assert audit.verify(client.app.state.db)["ok"]

    # The studio's port has no admin routes, signed in or not.
    for method, path in (("get", BASE), ("post", BASE), ("put", BASE + "/order"), ("delete", BASE + "/k000000000")):
        assert getattr(client, method)(path).status_code in (404, 405), (method, path)
    # Signed out of the console: refused.
    outside = TestClient(client.app.state.console)
    assert outside.get(BASE).status_code == 401
    assert upload(outside, files / "shot1.png", "welcome").status_code == 401
    assert outside.put(BASE + "/order", json={"place": "welcome", "keys": []}).status_code == 401
    # A staff role other than admin can't even read it (it is never given to another role).
    support, _, _ = staff_member(client, "support")
    assert "sitemedia" not in support.get("/api/console/me").json()["sections"]
    assert support.get(BASE).status_code == 403
    assert upload(support, files / "shot1.png", "welcome").status_code == 403
    assert support.delete(BASE + "/k000000000").status_code == 403
    assert "sitemedia" in console(client).get("/api/console/me").json()["sections"]
    assert console(client).get(BASE).json()["places"] == {}                 # nothing was added by them


def test_the_public_read_serves_only_the_files_in_the_list(client, files):
    desk = admin(client)
    client.post("/api/auth/logout")
    assert client.get("/api/site-media").json() == {"version": "", "places": {}}
    item = upload(desk, files / "shot1.png", "welcome").json()["places"]["welcome"][0]
    key, folder = item["key"], client.app.state.site_media_dir
    assert client.get("/api/site-media/file/{}.webp".format(key)).status_code == 200
    (folder / "kdeadbeef0.mp4").write_bytes(b"not in the list")              # a file no item names
    (folder.parent / "secret.txt").write_bytes(b"secret")
    for name in ("{}.mp4".format(key), "{}-poster.webp".format(key),        # not files of this picture
                 "kdeadbeef0.mp4", "k000000000.webp", "K{}.webp".format(key[1:]),
                 "..%2Fsecret.txt", "..%5Csecret.txt", "%2E%2E%2Fsecret.txt", "{}.webp%00.txt".format(key),
                 "{}.webp%2F..%2F..%2Fsecret.txt".format(key), "secret.txt", "%2E%2E", "%2E%2E%5Csecret.txt"):
        answer = client.get("/api/site-media/file/" + name)
        assert answer.status_code == 404 and b"secret" not in answer.content, name
        assert "immutable" not in answer.headers.get("cache-control", ""), name
    assert client.get("/api/site-media/file/kdeadbeef0.mp4").headers["cache-control"] == "no-store"
    for path in ("/api/site-media/file/../../secret.txt", "/api/site-media/../showcase/x", "/api/site-media/file/",
                 "/api/site-media/file/.", "/api/site-media/file/.."):
        assert b"secret" not in client.get(path).content, path
    for name in ("../secret.txt", "..\\secret.txt", "x/../../secret.txt", key + ".webp/..", key + ".WEBP", ""):
        assert site_media.find_file(client.app.state.db, folder, name) is None, name
    # The console's own page reads the same files from its address.
    assert desk.get("/api/site-media/file/{}.webp".format(key)).status_code == 200
    assert desk.get("/api/site-media").json()["places"]["welcome"][0]["key"] == key


def test_the_cache_headers(client, files):
    desk = admin(client)
    item = upload(desk, files / "shot1.png", "welcome").json()["places"]["welcome"][0]
    listed = client.get("/api/site-media")
    assert listed.headers["cache-control"] == "no-cache" and listed.headers["etag"]
    tag = listed.headers["etag"]
    same = client.get("/api/site-media", headers={"If-None-Match": tag})
    assert same.status_code == 304 and same.headers["etag"] == tag and same.headers["cache-control"] == "no-cache"
    version = listed.json()["version"]
    desk.put(BASE + "/" + item["key"], json={"note": "changed"})
    changed = client.get("/api/site-media", headers={"If-None-Match": tag})
    assert changed.status_code == 200 and changed.headers["etag"] != tag and changed.json()["version"] != version
    got = client.get(item["src"])
    assert got.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert got.headers["content-type"] == "image/webp" and got.headers.get("etag")
    # Cloudflare keeps it 10 minutes at most, so a deleted file leaves its edge then (browsers keep theirs)
    assert got.headers["cdn-cache-control"] == "max-age=600"
    assert got.headers["cloudflare-cdn-cache-control"] == "max-age=600"


def test_a_backup_copies_the_folder(client, files, tmp_path):
    state = client.app.state
    assert state.backup_files["site_media"] == state.site_media_dir == state.storage_dir / "site_media"
    desk = admin(client)
    key = upload(desk, files / "clip.mp4", "landing-same-face").json()["places"]["landing-same-face"][0]["key"]
    backup.copy_files(state.db, tmp_path / "copies", state.backup_files)
    copied = tmp_path / "copies" / "files" / "site_media"
    assert sorted(p.name for p in copied.iterdir()) == [key + "-poster.webp", key + ".mp4"]


def test_the_list_as_saved_keeps_only_known_places_and_well_formed_items(database):
    database.set_setting(site_media.SETTING, '{"version": "v1", "places": {"landing-hero": [{"key": "../x", "kind": "video"}, '
                                             '{"key": "k0123456ab", "kind": "video", "width": 10, "height": 10}, '
                                             '{"key": "k0123456ac", "kind": "audio"}], "attic": [{"key": "k0123456ad", "kind": "image"}]}}')
    shown = site_media.public(site_media.load(database))
    assert [i["key"] for i in shown["places"]["landing-hero"]] == ["k0123456ab"] and list(shown["places"]) == ["landing-hero"]
    database.set_setting(site_media.SETTING, "not json")
    assert site_media.public(site_media.load(database)) == {"version": "", "places": {}}


# ---------------------------------------------------------------- the review's fixes (26 Dec)

def test_a_file_held_open_while_it_is_deleted_is_left_then_tidied_away(client, files, monkeypatch):
    desk = admin(client)
    item = upload(desk, files / "clip.mp4", "landing-takes").json()["places"]["landing-takes"][0]
    folder, key = client.app.state.site_media_dir, item["key"]
    real = media._gone

    def held(path, tries=20):   # Windows: a file still being downloaded can't be deleted
        if path.name.endswith(".mp4"):
            raise PermissionError("The process cannot access the file because it is being used by another process")
        return real(path, tries)
    monkeypatch.setattr(media, "_gone", held)
    answer = desk.delete(BASE + "/" + key)
    assert answer.status_code == 200 and answer.json()["places"] == {}
    assert [r["detail"] for r in client.app.state.db.all("SELECT detail FROM audit_log WHERE action = 'Removed site media'")] == [
        "clip.mp4 ({})".format(key)]                                        # in the log although a file stayed
    assert (folder / (key + ".mp4")).is_file() and not (folder / (key + "-poster.webp")).exists()
    assert client.get(item["src"]).status_code == 404                       # never served again
    monkeypatch.undo()
    asyncio.run(site_media_api.tidy(client.app.state))
    assert (folder / (key + ".mp4")).is_file()                              # too young: another process may list it
    aged(folder / (key + ".mp4"))
    asyncio.run(site_media_api.tidy(client.app.state))
    assert list(folder.iterdir()) == []


def test_the_tidy_up_removes_only_old_unlisted_files_of_its_own_naming(client, files):
    desk = admin(client)
    kept = upload(desk, files / "shot1.png", "welcome").json()["places"]["welcome"][0]["key"]
    state = client.app.state
    folder, work = state.site_media_dir, state.site_media_work
    aged(folder / (kept + ".webp"))
    for name in ("kaaaaaaaaa.mp4", "kaaaaaaaaa-poster.webp", "kbbbbbbbbb.webp", "kddddddddd.webp", "desktop.ini", "k1.webp"):
        put(folder / name)
    (folder / "kccccccccc.webp").write_bytes(b"young")
    work.mkdir(parents=True, exist_ok=True)
    put(work / "old.upload.mp4")
    put(work / "older.upload.mp4", age=3 * 3600)
    site_media.MAKING.add("kddddddddd")                                     # being made right now
    try:
        removed = site_media.sweep(folder, work, lambda: site_media.listed_keys(state.db))
    finally:
        site_media.made_listed("kddddddddd")
    assert sorted(removed) == ["kaaaaaaaaa-poster.webp", "kaaaaaaaaa.mp4", "kbbbbbbbbb.webp"]
    assert sorted(p.name for p in folder.iterdir()) == sorted(
        [kept + ".webp", "kccccccccc.webp", "kddddddddd.webp", "desktop.ini", "k1.webp"])
    assert [p.name for p in work.iterdir()] == ["old.upload.mp4"]           # only work files over 2 h old go


def test_the_studio_tidies_the_folder_when_it_starts(tmp_path):
    from conftest import LOOP_GUARD, POSTGRES, built, empty_postgres
    from scene.config import Settings
    from scene.main import create_app
    empty_postgres()
    folder = tmp_path / "site_media"
    folder.mkdir()
    orphan = put(folder / "kaaaaaaaaa.mp4", b"made, never listed")
    (folder / "readme.txt").write_bytes(b"not the studio's")
    settings = Settings(database_url=POSTGRES, database_loop_guard=LOOP_GUARD, claude_models="off",
                        claude_connection="api_key", storage_dir=str(tmp_path), allow_signup=True,
                        first_account_local=False, web_dist_dir=str(built(tmp_path / "web")))
    with TestClient(create_app(settings)) as started:
        assert started.get("/api/site-media").status_code == 200
        assert not orphan.exists() and (folder / "readme.txt").is_file()


def test_the_type_is_read_from_the_whole_name_and_only_the_shown_name_is_cut(client, files, monkeypatch):
    desk = admin(client)
    video_name = "A" * 116 + ".png.mp4"   # 124 characters: cut to 120 it would read as a picture
    monkeypatch.setattr(site_media, "MAX_PICTURE_BYTES", 100)               # the clip is over a picture's limit
    answer = upload(desk, files / "clip.mp4", "landing-hero", name=video_name)
    assert answer.status_code == 200, answer.text
    item = answer.json()["places"]["landing-hero"][0]
    assert item["kind"] == "video" and item["src"].endswith(".mp4") and item["name"] == "A" * 116 + ".png"
    monkeypatch.undo()
    picture_name = "B" * 116 + ".mp4.png"
    monkeypatch.setattr(site_media, "MAX_VIDEO_BYTES", 10)                  # a picture's limit is a picture's
    answer = upload(desk, files / "shot1.png", "welcome", name=picture_name)
    assert answer.status_code == 200, answer.text
    assert answer.json()["places"]["welcome"][0]["kind"] == "image"


def test_video_frames_are_limited_boxed_and_at_most_60_a_second(client, files, monkeypatch, tmp_path):
    desk = admin(client)
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=4200x240:rate=10:duration=0.2", "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv420p", tmp_path / "wide.mp4")
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=3000x3000:rate=10:duration=0.2", "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv420p", tmp_path / "square.mp4")
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=1081x2401:rate=120:duration=1", "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv444p", tmp_path / "tall.mp4")   # an odd size, 120 frames a second
    for name, size in (("wide.mp4", "4200 × 240"), ("square.mp4", "3000 × 3000")):
        answer = upload(desk, tmp_path / name, "welcome")
        assert answer.status_code == 400 and "{} is {} pixels: a video may be 4K at most".format(name, size) in answer.json()["detail"]
    calls = []
    real = site_media._ffmpeg
    monkeypatch.setattr(site_media, "_ffmpeg", lambda args, *a, **k: calls.append(list(map(str, args))) or real(args, *a, **k))
    item = upload(desk, tmp_path / "tall.mp4", "welcome").json()["places"]["welcome"][0]
    assert (item["width"], item["height"]) == (864, 1920)                  # inside 1920 x 1920, standing
    made = site_media.probe(client.app.state.site_media_dir / (item["key"] + ".mp4"))
    assert made["fps"] == 60 and (made["width"], made["height"]) == (864, 1920)
    converting = next(c for c in calls if "libx264" in c)
    assert converting[converting.index("-fpsmax") + 1] == "60" and converting.count("-threads") == 2
    assert converting[converting.index("-threads") + 1] == "4" and converting[converting.index("-t") + 1] == "31"


def test_the_length_is_the_containers_own_line_never_a_tag():
    said = ("Input #0, matroska,webm, from 'x.webm':\n  Metadata:\n    title           : Duration: 00:00:01.00\n"
            "    COMMENT         : x\n  Duration: N/A, start: 0.000000, bitrate: N/A\n"
            "  Stream #0:0: Video: vp8, yuv420p(progressive), 320x180, SAR 1:1 DAR 16:9, 24 fps, 24 tbr, 1k tbn\n"
            "      DURATION        : 00:00:02.000000000\n")
    assert site_media.seconds_of(said) == 0.0                               # unknown: -t and the check after decide
    assert site_media.seconds_of(said.replace("Duration: N/A", "Duration: 00:01:05.50")) == 65.5


def test_a_full_place_named_in_the_address_is_refused_before_the_body_is_read(client, files, monkeypatch):
    desk = admin(client)
    assert upload(desk, files / "shot1.png", "signin").status_code == 200
    from starlette.requests import Request

    def read(self, *args, **kwargs):
        raise AssertionError("the body was read")
    with monkeypatch.context() as patched:
        patched.setattr(Request, "form", read)
        answer = upload(desk, files / "shot2.png", "signin")
        assert answer.status_code == 400 and "signin holds 1 item at most" in answer.json()["detail"]
        assert upload(desk, files / "shot2.png", "attic").status_code == 400
    # the place in the form only (as the contract allows) still works, and two different places are refused
    assert upload(desk, files / "shot2.png", "welcome", in_form=True).status_code == 200
    twice = desk.post(BASE + "?place=welcome", files={"file": ("shot3.png", (files / "shot3.png").read_bytes())},
                      data={"place": "landing-wall"})
    assert twice.status_code == 400 and "given twice" in twice.json()["detail"]


def test_the_upload_gate_is_let_go_before_the_conversion(client, files, monkeypatch):
    desk = admin(client)
    seen = []
    real = site_media.make

    def watching(*args):
        seen.extend(gate._value for gate in list(site_media_api._receiving.values()))
        return real(*args)
    monkeypatch.setattr(site_media, "make", watching)
    assert upload(desk, files / "shot1.png", "welcome").status_code == 200
    assert seen and all(free == site_media_api.RECEIVING_AT_ONCE for free in seen)
    assert not site_media.MAKING                                            # listed now: the sweep may judge it
